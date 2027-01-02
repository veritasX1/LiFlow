"""Ton mischen und Film ausgeben (ffmpeg)."""
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from .i18n import tr
from . import bewegung, umgebung, untertitel
from .medien import Bildquellen
from .projekt import WEIT
from .zeiger import Zeiger


def tonquelle(projekt, c):
    """(Datei, Nummer der Tonspur) eines Clips oder None, wenn er nicht klingt."""
    if c["art"] in ("ton", "mikrofon"):
        a = projekt.aufnahme_von(c)
        return a.film, int(c["art"] == "mikrofon" and bool(a.info.get("ton")))
    if c["art"] == "musik" or (c["art"] == "video" and c.get("hat_ton")):
        return projekt.ordner / "medien" / c["datei"], 0
    return None


def _tempo(tempo):
    """atempo kann je Stufe nur 0,5 bis 2."""
    stufen = []
    while tempo > 2 or tempo < 0.5:
        f = 2.0 if tempo > 2 else 0.5
        stufen.append(f)
        tempo /= f
    return "".join(f",atempo={x:.5f}" for x in (*stufen, tempo) if abs(x - 1) > 1e-6)


def _lautstaerke(c):
    """volume-Filter für einen Clip; mit Keyframes folgt er der Kurve in Schritten von 5 ms."""
    liste = c.get("kf", {}).get("laut")
    if not liste or all(k["w"] == liste[0]["w"] for k in liste):       # auch, wenn sich nur das Bild bewegt
        return f"volume={liste[0]['w'] if liste else c['laut']:.3f}"
    p = [((t - c["von"]) / c["tempo"], w) for t, w in bewegung.strecken(liste, "laut")]
    teile = [f"lt(t,{p[0][0]:.4f})*{p[0][1]:.4f}", f"gte(t,{p[-1][0]:.4f})*{p[-1][1]:.4f}"]
    for (a, v), (b, w) in zip(p, p[1:]):
        if b > max(a, 0) and b - a > 1e-6:
            teile.append(f"gte(t,{a:.4f})*lt(t,{b:.4f})*({v:.4f}+(t-{a:.4f})*{(w - v) / (b - a):.5f})".replace("--", "+").replace("+-", "-"))
    return f"asetnsamples=n=240:p=0,volume='{'+'.join(teile)}':eval=frame"


def _tonblende(projekt, c, n):
    """afade-Filter für Anfang und Ende. Überlappen sich zwei Clips, bleibt die Lautstärke dazwischen gleich."""
    aus = []
    for links in (True, False):
        seite = "ein" if links else "aus"
        d, nachbar = min(0.005, n / 4), None                # 5 ms, gegen Knacken an Schnitten
        if c["art"] == "musik" and not c.get("sprache") and not links:
            d = min(1.0, n / 2)
        _art, dauer, nb = projekt.uebergang(c, links)
        if nb or seite + "_art" in c:
            d, nachbar = max(min(0.005, n / 4), min(dauer, n)), nb
        aus.append(f"afade=t={'in' if links else 'out'}:st={0 if links else n - d:.5f}:d={d:.5f}" + (":curve=qsin" if nachbar else ""))
    return ",".join(aus)


def _sprache(c):
    return c["art"] == "mikrofon" or bool(c.get("sprache"))


def mische_ton(projekt, ziel, code=("-c:a", "pcm_s16le"), bereich=None):
    """Schreibt den fertigen Ton der Zeitachse (oder von bereich = von, bis) nach ziel. Gibt den Prozess zurück oder None ohne Ton."""
    filt, dateien, spuren = [], [], {}
    for c in projekt.clips:
        quelle = tonquelle(projekt, c)
        n = min(projekt.ende(c), projekt.gesamt) - c["ab"]
        if quelle and not projekt.stumm(c) and bewegung.hoechster(c, "laut", c["laut"]) > 0 and n > 0.02 and quelle[0].exists():
            spuren.setdefault((quelle, _sprache(c)), []).append((c, n))
    nr = 0
    for ((datei, spur), mikro), stuecke in spuren.items():
        if datei not in dateien:
            dateien.append(datei)
        ende = max(c["von"] % WEIT + c["bis"] - c["von"] for c, _n in stuecke)
        kette = (f"[{dateien.index(datei)}:a:{spur}]aresample=48000:async=1:first_pts=0,aformat=channel_layouts=stereo,"
                 f"apad=whole_dur={ende:.4f}")
        if mikro and projekt.werte["rauschen"]:
            kette += ",highpass=f=80,afftdn=nr=18:nf=-40:tn=1"
        filt.append(kette + (f",asplit={len(stuecke)}" if len(stuecke) > 1 else "") + "".join(f"[q{nr + i}]" for i in range(len(stuecke))))
        for c, n in stuecke:
            von = c["von"] % WEIT                           # ab dem Anfang der Datei
            filt.append(f"[q{nr}]atrim={von:.5f}:{von + c['bis'] - c['von']:.5f},asetpts=PTS-STARTPTS{',areverse' if c.get('rueck') else ''}{_tempo(c['tempo'])},apad=whole_dur={n:.5f},"
                        f"atrim=0:{n:.5f},{_tonblende(projekt, c, n)},{_lautstaerke(c)},"
                        f"adelay={round(c['ab'] * 48000)}S:all=1[z{nr}]")
            nr += 1
    if not nr:
        return None
    def summe(namen, ziel):
        """Mischt in voller Länge; Stille als Grundlage, denn „apad“ am Ende füllte in seltenen Durchläufen nicht auf."""
        filt.append(f"anullsrc=r=48000:cl=stereo,atrim=0:{projekt.gesamt:.4f}[{ziel}0]")
        filt.append(f"[{ziel}0]" + "".join(f"[{n}]" for n in namen) + f"amix=inputs={len(namen) + 1}:normalize=0:duration=first[{ziel}]")
    alle = [c for stuecke in spuren.values() for c, _n in stuecke]
    musik = [f"z{i}" for i, c in enumerate(alle) if c["art"] == "musik" and not _sprache(c) and not c.get("aus_video")]
    sprache = [f"z{i}" for i, c in enumerate(alle) if _sprache(c)]
    namen = [f"z{i}" for i in range(nr)]
    if projekt.werte["leiser"] and musik and sprache:       # solange gesprochen wird, geht die Musik zurück
        namen = [n for n in namen if n not in musik + sprache] + ["sprache", "leise"]
        summe(sprache, "worte")
        summe(musik, "musik")
        filt.append("[worte]asplit=2[sprache][maß]")
        filt.append(f"[musik][maß]sidechaincompress=threshold=0.025:ratio=20:attack=80:release=700:mix={projekt.werte['leiser_um']:.3f}[leise]")
    summe(namen, "alles")
    filt.append("[alles]"
                "alimiter=limit=0.97:level=0,atrim={:.5f}:{:.5f},asetpts=PTS-STARTPTS[aus]".format(*(bereich or (0, projekt.gesamt))))
    ein = [x for d in dateien for x in ("-i", str(d))]
    return subprocess.Popen(["ffmpeg", "-v", "error", "-nostdin", "-y", *ein, "-filter_complex", ";".join(filt),
                             "-map", "[aus]", "-ac", "2", "-ar", "48000", *code, str(ziel)], stderr=subprocess.PIPE)


def wellenform(datei, spur, je_sek=50):
    """Spitzenwerte 0–127 der Tonspur, je_sek pro Sekunde."""
    rate = je_sek * 80
    roh = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", str(datei), "-map", f"0:a:{spur}", "-af",
                          "aresample=async=1:first_pts=0", "-ac", "1", "-ar", str(rate), "-f", "u8", "-"], capture_output=True).stdout
    aus = bytearray()
    for i in range(0, len(roh), 80):
        s = roh[i:i + 80]
        aus.append(min(127, max(max(s) - 128, 128 - min(s))))
    return bytes(aus)


GROESSEN = {"original": None, "1080": 1080, "720": 720, "480": 480, "360": 360}
TONARTEN = {".m4a": ("-c:a", "aac", "-b:a", "256k"), ".mp3": ("-c:a", "libmp3lame", "-b:a", "256k"), ".wav": ("-c:a", "pcm_s16le")}


def masse(projekt, groesse):
    kurz = min(projekt.breite, projekt.hoehe)           # 1080p meint die kurze Seite, auch im Hochformat
    m = (GROESSEN[groesse] or kurz) / kurz
    b, h = projekt.breite * m, projekt.hoehe * m
    return int(b / 2 + 0.5) * 2, int(h / 2 + 0.5) * 2


def _encoder(hardware, qp):
    if hardware:
        return ["-vaapi_device", "/dev/dri/renderD128"], "scale=out_color_matrix=bt709:out_range=tv,format=nv12,hwupload", \
            ["-c:v", "h264_vaapi", "-rc_mode", "CQP", "-qp", str(qp), "-bf", "0"]
    return [], "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p", \
        ["-c:v", "libx264", "-preset", "veryfast", "-crf", str(qp)]


def hardware_da(env):
    vor, filt, code = _encoder(True, 20)
    return subprocess.run(["ffmpeg", "-v", "quiet", "-nostdin", *vor, "-f", "lavfi", "-i", "color=s=320x240:d=0.1", "-vf", filt, *code,
                           "-f", "null", "-"], env=env).returncode == 0


class Abbruch(Exception):
    pass


def ausgeben(projekt, ziel, groesse="original", fps=60, qp=20, fortschritt=lambda p: True, wahl=None):
    """wahl: {"untertitel": "bild" (fest im Bild), "spur" (im Player ein- und ausschaltbar) oder "ohne", "bereich": [von, bis], "zeit": Stelle für PNG}.
    Die Endung von ziel sagt, was entsteht: .mp4, .gif, .png (ein Bild) oder eine aus TONARTEN.
    Schreibt den fertigen Film. fortschritt(0–1) gibt False zurück, um abzubrechen. Die Zieldatei entsteht erst am Ende."""
    from .szene import Zeichner
    ziel = Path(ziel)
    B, H = masse(projekt, groesse)
    art = ziel.suffix.lower()
    if art in TONARTEN:
        return _nur_ton(projekt, ziel, (wahl or {}).get("bereich"), fortschritt)
    teil = ziel.with_name("." + ziel.name + (".teil.png" if art == ".png" else ".teil.mp4"))
    tondatei = umgebung.cache() / f"export-{os.getpid()}.m4a"
    env = umgebung.mit_treiber()
    wahl, worte = wahl or {}, None
    if wahl.get("untertitel", "bild") != "bild":
        von, bis = wahl.get("bereich") or (0, projekt.gesamt)
        liste = [(max(a, von) - von, min(b, bis) - von, t) for a, b, t in projekt.untertitel() if a < bis and b > von]
        if wahl["untertitel"] == "spur" and liste and art == ".mp4":
            worte = umgebung.cache() / f"export-{os.getpid()}.srt"
            worte.write_text(untertitel.schreibe(liste))
        projekt.clips = [c for c in projekt.clips if not c.get("untertitel")]
    ab, bis = wahl.get("bereich") or (0.0, projekt.gesamt)
    if art == ".png":
        ab = bis = min(wahl.get("zeit", 0.0), max(0.0, projekt.gesamt - 0.001))
    mischer = mische_ton(projekt, tondatei, TONARTEN[".m4a"], (ab, bis)) if art == ".mp4" else None
    zeiger = Zeiger.fuer(projekt)
    bilder = Bildquellen(projekt)
    bilder.export = True
    enc = zeichner = None
    namen = umgebung.cache() / f"export-{os.getpid()}.kapitel"
    try:
        if mischer and mischer.wait():
            raise RuntimeError(tr("Das Audio konnte nicht gemischt werden: ") + mischer.stderr.read().decode()[-300:])
        vor, filt, code = _encoder(hardware_da(env), qp)
        ton = ["-i", str(tondatei), "-map", "0:v", "-map", "1:a", "-c:a", "copy"] if mischer else []
        if worte:
            ton = ["-i", str(tondatei)] * bool(mischer) + ["-i", str(worte), "-map", "0:v"] + ["-map", "1:a", "-c:a", "copy"] * bool(mischer) + \
                ["-map", f"{1 + bool(mischer)}:s", "-c:s", "mov_text"]
        if kapitel := projekt.kapitel(ab, bis) if art == ".mp4" else None:
            namen.write_text(";FFMETADATA1\n" + "".join(
                f"[CHAPTER]\nTIMEBASE=1/1000\nSTART={round(a * 1000)}\nEND={round(b * 1000)}\ntitle=" +
                "".join("\\" + z if z in "=;#\\" else z for z in name.replace("\n", " ")) + "\n" for a, b, name in kapitel))
            ton = [*ton[:2 * ton.count("-i")], "-i", str(namen), *ton[2 * ton.count("-i"):], "-map_chapters", str(1 + ton.count("-i"))] + \
                ([] if ton else ["-map", "0:v"])
        zeichner = Zeichner(B, H)
        farben = ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv", "-movflags", "+faststart"]
        if art == ".png":
            vor, filt, code, farben = [], "format=rgb24", ["-frames:v", "1"], []
        elif art == ".gif":                                 # erst verlustfrei zwischenlagern: die Farbtafel braucht den ganzen Film
            vor, filt, code, farben = [], "format=bgr0", ["-c:v", "libx264rgb", "-preset", "ultrafast", "-qp", "0"], []
        enc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", *vor, "-f", "rawvideo", "-pix_fmt", "bgr0", "-s", f"{B}x{H}",
                                "-r", str(fps), "-i", "-", *ton, "-vf", filt, *code, *farben, str(teil)],
                               stdin=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
        n = max(1, round((bis - ab) * fps))
        ganz = 0.8 if art == ".gif" else 1.0
        for i in range(n):
            enc.stdin.write(zeichner.bild(projekt, zeiger, ab + i / fps, bilder))
            if i % 15 == 0 and fortschritt(i / n * ganz) is False:
                raise Abbruch
        enc.stdin.close()
        fehler = enc.stderr.read().decode()
        if enc.wait():
            raise RuntimeError(fehler[-400:])
        if art == ".gif":
            teil = _gif(teil, fortschritt)
        teil.replace(ziel)
        fortschritt(1.0)
    except BrokenPipeError:
        raise RuntimeError(enc.stderr.read().decode()[-400:] or tr("Die Verarbeitung ist abgebrochen. Versuch es noch einmal.")) from None
    finally:
        if enc and enc.poll() is None:
            enc.kill()
            enc.wait()
        bilder.zu()
        if zeichner:
            zeichner.zu()
        teil.unlink(missing_ok=True)
        tondatei.unlink(missing_ok=True)
        namen.unlink(missing_ok=True)
        if worte:
            worte.unlink(missing_ok=True)


def _gif(film, fortschritt):
    """Macht aus dem Zwischenfilm ein GIF mit eigener Farbtafel → Datei; der Zwischenfilm ist danach weg."""
    tafel, gif = film.with_suffix(".png"), film.with_suffix(".gif")
    try:
        for n, arg in enumerate((["-vf", "palettegen=stats_mode=diff", "-update", "1", "-frames:v", "1", tafel],
                                 ["-i", tafel, "-lavfi", "paletteuse=dither=bayer:bayer_scale=3:diff_mode=rectangle", "-loop", "0", gif])):
            p = subprocess.Popen(["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(film), *map(str, arg)], stderr=subprocess.PIPE)
            _warte(p, lambda: fortschritt(0.8 + 0.1 * n))
        return gif
    except BaseException:
        gif.unlink(missing_ok=True)
        raise
    finally:
        tafel.unlink(missing_ok=True)
        film.unlink(missing_ok=True)


def _warte(p, weiter):
    """Auf ffmpeg warten; weiter() gibt False zurück, um abzubrechen."""
    while True:
        try:
            _aus, fehler = p.communicate(timeout=0.2)
            break
        except subprocess.TimeoutExpired:
            if weiter() is False:
                p.kill()
                p.communicate()
                raise Abbruch from None
    if p.returncode:
        raise RuntimeError(fehler.decode()[-400:] or tr("Die Verarbeitung ist abgebrochen. Versuch es noch einmal."))


def _nur_ton(projekt, ziel, bereich, fortschritt):
    teil = ziel.with_name("." + ziel.name + ".teil" + ziel.suffix.lower())
    p = mische_ton(projekt, teil, TONARTEN[ziel.suffix.lower()], bereich)
    if not p:
        raise RuntimeError(tr("Der Film hat kein Audio."))
    try:
        _warte(p, lambda: fortschritt(0.5))
        teil.replace(ziel)
        fortschritt(1.0)
    finally:
        teil.unlink(missing_ok=True)


def im_eigenen_prozess(projekt, ziel, groesse, fps, qp, fortschritt, wahl=None):
    """Wie ausgeben(), aber außerhalb der App: Die Oberfläche bleibt flüssig, und jeder Prozess hat seine eigene Grafik.
    Der Stand von jetzt gilt; Weiterschneiden stört den Export nicht."""
    stand = umgebung.cache() / f"stand-{time.time_ns()}.json"
    stand.write_text(json.dumps(projekt.daten()))
    p = subprocess.Popen([sys.executable, "-P", "-m", "liflow.ausgabe", str(projekt.ordner), str(stand), str(ziel), groesse, str(fps), str(qp), json.dumps(wahl or {})],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env={**os.environ, "PYTHONPATH": str(umgebung.HIER.parent)})
    letzte = {"fehler": tr("Der Export wurde unerwartet beendet.")}
    try:
        for zeile in p.stdout:
            letzte = json.loads(zeile)
            if "p" in letzte and fortschritt(letzte["p"]) is False:
                p.send_signal(signal.SIGTERM)
                raise Abbruch
        if p.wait() or "fertig" not in letzte:
            raise RuntimeError(letzte.get("fehler") or p.stderr.read()[-400:] or tr("Der Export wurde unerwartet beendet."))
    finally:
        p.wait()
        p.stdout.close()
        p.stderr.close()
        stand.unlink(missing_ok=True)


def main():
    from .projekt import Projekt
    ordner, stand, ziel, groesse, fps, qp, wahl = sys.argv[1:]
    ab = []
    signal.signal(signal.SIGTERM, lambda *_: ab.append(1))

    def melde(**w):
        print(json.dumps(w), flush=True)
        return not ab
    try:
        ausgeben(Projekt(ordner, json.loads(Path(stand).read_text())), ziel, groesse, int(fps), int(qp), lambda p: melde(p=p), json.loads(wahl))
        melde(fertig=True)
    except Abbruch:
        sys.exit(3)
    except Exception as e:
        melde(fehler=str(e) or type(e).__name__)
        sys.exit(1)


if __name__ == "__main__":
    main()
