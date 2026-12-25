"""Keine Aufnahme geht verloren.

Aufgenommen wird in aufnahme.mkv: Matroska bleibt bis zum letzten geschriebenen Stück lesbar, auch nach Absturz, Stromausfall oder bei vollem
Speicher. aufnahme.json entsteht schon beim Start, mit „offen“ (Pausen, Fensteraufnahme). fertigstellen() macht daraus verlustfrei aufnahme.mp4,
gleich nach der Aufnahme oder beim nächsten Öffnen. Es darf jederzeit abbrechen: Gelöscht wird erst, wenn das Neue geprüft ist und sicher liegt.
Auch die MP4-Dateien aus LiFlow 1.0 bis 1.2, deren Abschluss abgebrochen wurde, repariert es."""
import bisect
import collections
import fcntl
import json
import mmap
import os
import re
import struct
import subprocess
from pathlib import Path

from . import umgebung
from .i18n import tr

ROH, FILM, NEU, ALT, SPERRE = "aufnahme.mkv", "aufnahme.mp4", "aufnahme.neu.mp4", "aufnahme.original.mp4", "aufnahme.sperre"
ZEITEN = "setts=pts=PTS:dts=PTS"         # Matroska kennt keine Dekodierzeiten, und geraten werden sie falsch; B-Bilder nimmt LiFlow nicht auf
WARTET = "aufnahme.wartet"              # liegt in einer weiteren Aufnahme, bis sie im Film ist
SPUREN = ("zeiger.txt", "klicks.txt", "marken.txt")


class Verloren(Exception):
    """Hier ist nichts, woraus sich ein Film machen lässt."""


def _env():
    return {k: v for k, v in os.environ.items() if k not in ("LD_LIBRARY_PATH", "LD_PRELOAD")}


def schreibe(datei, text):
    """Ganz oder gar nicht, und wirklich auf der Platte."""
    neu = Path(f"{datei}.neu")
    with open(neu, "w") as d:
        d.write(text)
        d.flush()
        os.fsync(d.fileno())
    neu.replace(datei)


def _sichere(datei):
    with open(datei, "rb") as d:
        os.fsync(d.fileno())


# ---- Zustand ----
def sperre(ordner):
    """Solange die Rückgabe offen ist, gehört der Ordner diesem Prozess; endet er wie auch immer, gibt der Kernel ihn frei. None: gehört schon jemandem."""
    d = open(Path(ordner) / SPERRE, "w")
    try:
        fcntl.flock(d, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        d.close()
        return None
    except OSError:                         # manche Netzlaufwerke können das nicht
        pass
    return d


def laeuft(ordner):
    """Wird hier gerade aufgenommen oder fertiggestellt?"""
    try:
        with open(Path(ordner) / SPERRE) as d:
            fcntl.flock(d, fcntl.LOCK_SH | fcntl.LOCK_NB)
        return False
    except BlockingIOError:
        return True
    except OSError:
        return False


def film(ordner):
    """Die Filmdatei einer Aufnahme. Fehlte zum Umwandeln der Platz, ist es die aufgenommene Datei selbst."""
    mp4, roh = Path(ordner) / FILM, Path(ordner) / ROH
    return roh if not mp4.exists() and roh.exists() else mp4


def _info(ordner):
    try:
        info = json.loads((Path(ordner) / "aufnahme.json").read_text())
        return info if isinstance(info, dict) else None
    except (OSError, ValueError):
        return None


def noetig(ordner):
    """Ist hier eine Aufnahme liegen geblieben, die erst fertiggestellt werden muss?"""
    ordner = Path(ordner)
    mp4, roh, info = ordner / FILM, ordner / ROH, _info(ordner)
    if info and info.get("leer") or not (mp4.exists() or roh.exists()) or laeuft(ordner):
        return False
    if not info or "offen" in info or mp4.exists() and (roh.exists() or not heil(mp4)):
        return True
    return roh.exists() and _platz(ordner, roh)


def offene(projekt):
    """Alle liegen gebliebenen Aufnahmen eines Projekts, auch die weiteren darin."""
    weitere = sorted((o for o in (Path(projekt) / "weitere").glob("*") if o.name.isdigit()), key=lambda o: int(o.name))
    return [o for o in (Path(projekt), *weitere) if noetig(o)]


def _platz(ordner, datei):
    return umgebung.frei(ordner) > datei.stat().st_size * 1.02 + umgebung.MIN_FREI // 5


def _ffprobe(datei, was, *mehr):
    e = subprocess.run(["ffprobe", "-v", "error", *mehr, "-show_entries", was, "-of", "json", str(datei)], capture_output=True, text=True, env=_env(), stdin=subprocess.DEVNULL)
    try:
        return json.loads(e.stdout or "{}")
    except ValueError:
        return {}


def hat_bild(ordner):
    """Kam überhaupt etwas an? Sonst ist nichts zu retten."""
    datei = film(ordner)
    if not datei.exists():
        return False
    if datei.name == FILM and not heil(datei):
        return True                         # das klärt erst die Reparatur
    return bool(_ffprobe(datei, "packet=size", "-select_streams", "v:0", "-read_intervals", "%+#1").get("packets"))


def laenge(datei):
    """Dauer des Bilds in Sekunden, wenn sie nicht in der Datei steht."""
    e = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts_time", "-of", "csv=p=0", str(datei)], capture_output=True, text=True, env=_env())
    zeiten = [float(z.strip(",")) for z in e.stdout.split() if re.fullmatch(r"[\d.]+,?", z)]
    if not zeiten:
        raise ValueError(tr("Der Film lässt sich nicht lesen."))
    return max(zeiten) + 0.02


# ---- Fertigstellen ----
def fertigstellen(ordner, meine=None):
    """Aus dem Aufgenommenen ein ordentliches Projekt machen. meine: eigene Sperre des Aufnahmeprozesses.
    OSError oder Verloren, wenn es nicht geht; die aufgenommene Datei bleibt dann, wie sie ist."""
    ordner = Path(ordner)
    schloss = meine or sperre(ordner)
    if not schloss:
        raise OSError(tr("Diese Aufnahme läuft noch."))
    try:
        _fertigstellen(ordner, abgebrochen=not meine)
    finally:
        if not meine:
            schloss.close()
    (ordner / SPERRE).unlink(missing_ok=True)


def _fertigstellen(ordner, abgebrochen=False):
    mp4, roh, neu = ordner / FILM, ordner / ROH, ordner / NEU
    neu.unlink(missing_ok=True)
    if roh.exists() and "offen" in (_info(ordner) or {}):
        mp4.unlink(missing_ok=True)         # beim letzten Versuch entstanden, aber nicht zu Ende gebracht: von vorn
    if not roh.exists() and mp4.exists() and not heil(mp4):
        if not _platz(ordner, mp4):
            raise OSError(tr("Zum Wiederherstellen ist zu wenig Speicherplatz frei."))
        alles = repariere(mp4, neu)
        _sichere(neu)
        if not alles:                       # etwas ließ sich nicht zuordnen: das Original bleibt daneben liegen
            os.link(mp4, ordner / ALT) if not (ordner / ALT).exists() else None
        neu.replace(mp4)
    info = _info(ordner) or _leite_ab(ordner)
    offen, texte, schnitt = info.pop("offen", None), {}, None
    if offen is not None:
        texte = {n: _original(ordner / n).splitlines() for n in SPUREN if (ordner / n).exists() or (ordner / f"{n}.roh").exists()}
        if offen.get("pausen"):
            texte = {n: ohne_pausen(n, z, offen["pausen"], info["basis"]) for n, z in texte.items()}
        b, h = _masse(film(ordner))
        info["breite"], info["hoehe"] = b, h
        if offen.get("fenster") and roh.exists():
            schnitt = zuschnitt(roh, texte.get("zeiger.txt", []), info["basis"], b, h)
    if roh.exists() and not mp4.exists() and _platz(ordner, roh):
        stehen = _halte_letztes(roh) if abgebrochen else None
        fertig = schnitt and _wandle(roh, neu, ",".join(filter(None, (schnitt["filter"], stehen or ZEITEN))))
        if fertig:
            info["breite"], info["hoehe"] = schnitt["b"], schnitt["h"]
            texte["zeiger.txt"] = schnitt["zeiger"]
        if fertig or stehen and _wandle(roh, neu, stehen) or _wandle(roh, neu):
            _sichere(neu)
            neu.replace(mp4)
        else:
            neu.unlink(missing_ok=True)     # dann bleibt es bei der aufgenommenen Datei; die ist lesbar
    for n, zeilen in texte.items():
        schreibe(ordner / n, "".join(z + "\n" for z in zeilen))
    schreibe(ordner / "aufnahme.json", json.dumps(info))
    if mp4.exists():
        roh.unlink(missing_ok=True)
    for n in SPUREN:
        (ordner / f"{n}.roh").unlink(missing_ok=True)


def _original(datei):
    """Der Text, wie er aufgenommen wurde. Bis zum Schluss liegt er daneben: So darf das Umrechnen abbrechen und von vorn beginnen."""
    roh = Path(f"{datei}.roh")
    if not roh.exists():
        schreibe(roh, datei.read_text(errors="replace"))
    return roh.read_text()


def _masse(datei):
    s = _ffprobe(datei, "stream=width,height", "-select_streams", "v:0").get("streams")
    if not s or not s[0].get("width"):
        raise Verloren(tr("In dieser Aufnahme ist kein Bild."))
    return s[0]["width"], s[0]["height"]


def _leite_ab(ordner):
    """Angaben zur Aufnahme, wenn aufnahme.json fehlt (Absturz in LiFlow 1.0 bis 1.2): aus dem Film und der Zeigerspur, die mit dem ersten Bild beginnt."""
    datei = film(ordner)
    b, h = _masse(datei)
    spuren = _ffprobe(datei, "stream=codec_type,start_time").get("streams", [])
    bild, ton = ([s for s in spuren if s.get("codec_type") == t] for t in ("video", "audio"))
    zeiten = [int(w[1]) for z in (_lies(ordner / "zeiger.txt")) if len(w := z.split()) > 1 and w[1].isdigit()]
    basis = zeiten[0] - round(float(bild[0].get("start_time") or 0) * 1e6) if zeiten else 0
    return {"basis": basis, "breite": b, "hoehe": h, "kamera": len(bild) > 1, "ton": bool(ton), "mikrofon": len(ton) > 1, "beginn": datei.stat().st_mtime}


def _lies(datei):
    try:
        return datei.read_text(errors="replace").splitlines()
    except OSError:
        return []


def _wandle(roh, neu, bildfilter=None):
    """Ohne Neukodieren nach MP4. True nur, wenn jedes gelesene Stück auch angekommen ist."""
    e = subprocess.run(["ffmpeg", "-v", "verbose", "-nostdin", "-y", "-i", str(roh), "-map", "0", "-c", "copy", "-copyts", "-movie_timescale", "100000", "-bsf:v", ZEITEN, *(["-bsf:v:0", bildfilter] if bildfilter else []), str(neu)],
                       capture_output=True, text=True, errors="replace", env=_env())
    zahl = lambda wort: [int(n) for n in re.findall(rf"put stream #0:\d+.*?: (\d+) packets {wort}", e.stderr)]
    gelesen, geschrieben = zahl("read"), zahl("muxed")
    im_film = [int(s.get("nb_frames") or 0) for s in _ffprobe(neu, "stream=nb_frames").get("streams", [])] if e.returncode == 0 else []
    return bool(gelesen) and gelesen[0] > 0 and gelesen == geschrieben == im_film


def _halte_letztes(roh):
    """Der Encoder gibt Bilder verspätet heraus, bei ruhigem Bildschirm sind das Sekunden; nach einem Absturz endet das Bild daher vor dem Ton.
    Bildfilter, der das letzte Bild bis zum Ende des Tons stehen lässt, oder None."""
    e = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "packet=stream_index,pts_time", "-of", "csv=p=0", str(roh)], capture_output=True, text=True, env=_env(), stdin=subprocess.DEVNULL)
    zeiten = collections.defaultdict(list)
    for nr, t in re.findall(r"^(\d+),([\d.]+)", e.stdout, re.M):
        zeiten[nr].append(float(t))
    bild = zeiten.pop("0", None)
    fehlt = max((max(z) for z in zeiten.values()), default=0) - max(bild) if bild else 0
    return f"{ZEITEN}:duration=if(eq(N\\,{len(bild) - 1})\\,{round(fehlt * 1000)}\\,DURATION)" if fehlt > 0.6 else None         # Matroska zählt in ms


def ohne_pausen(name, zeilen, pausen, basis):
    """Zeiger, Klicks und Marken auf die Zeit der Aufnahme bringen: Pausen [Anfang, Ende oder None] in ns fallen weg, vom Zeiger zählt der Stand an ihrem Ende."""
    def neu(t):
        """(Zeit ohne Pausen, war gerade Pause)"""
        weg = 0
        for ab, bis in pausen:
            ab, bis = ab // 1000 + basis, bis // 1000 + basis if bis else float("inf")
            if t < ab:
                break
            if t < bis:
                return ab - weg, True
            weg += bis - ab
        return t - weg, False
    stelle, aus = 1 if name == "zeiger.txt" else 0, []
    for z in zeilen:
        w = z.split()
        try:
            t, still = neu(int(w[stelle]))
        except (IndexError, ValueError):
            continue
        if not (still and name == "klicks.txt"):                    # in der Pause geklickt
            w[stelle] = str(t)
            aus.append(" ".join(w))
    return aus


# ---- Fenster ----
def schatten(datei, t, b, h, weit=48):
    """Breite des schwarzen Rands (unsichtbarer Fensterschatten) links, oben, rechts, unten; im Zweifel 0."""
    for zeit in (max(0, t), 0):
        grau = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{zeit:.3f}", "-i", datei, "-frames:v", "1", "-vf", f"crop={b}:{h}:0:0:exact=1,format=gray", "-f", "rawvideo", "-"],
                              capture_output=True, env=_env(), stdin=subprocess.DEVNULL).stdout
        if len(grau) == b * h:
            break
    else:
        return 0, 0, 0, 0
    zeile = lambda y: max(grau[y * b:(y + 1) * b])
    spalte = lambda x: max(grau[x::b])
    rand = [next((i for i in range(min(weit, n // 4)) if hell(ende(i)) > 24), None) for hell, ende, n in (
        (spalte, lambda i: i, b), (zeile, lambda i: i, h), (spalte, lambda i: b - 1 - i, b), (zeile, lambda i: h - 1 - i, h))]
    if None in rand or abs(rand[0] - rand[2]) > 2:                  # kein klarer Schatten, sondern dunkler Inhalt
        return 0, 0, 0, 0
    return tuple(rand)


def zuschnitt(datei, zeilen, basis, breite, hoehe):
    """Der Fensterstrom ist so groß wie der Bildschirm: wie er sich ohne Neukodieren auf das (größte) Fenster zuschneiden lässt, oder None."""
    spur = [tuple(map(int, z.split()[1:])) for z in zeilen if re.fullmatch(r"G( -?\d+){5}", z.strip())]
    if not spur:
        return None
    t, x, y, b, h = max(spur, key=lambda s: s[3] * s[4])
    b, h = min(breite, max(s[1] + s[3] for s in spur)), min(hoehe, max(s[2] + s[4] for s in spur))
    links, oben, rechts, unten = schatten(datei, (t - basis) / 1e6 + 0.3, b, h)
    links, oben = links & ~1, oben & ~1                             # H.264 schneidet in Zweierschritten
    b, h = (b - links - rechts) + 1 & ~1, (h - oben - unten) + 1 & ~1
    gb, gh = (v + 15 & ~15 for v in (breite, hoehe))                # der Rand zählt ab der auf 16 aufgerundeten Größe
    if (b, h) == (breite, hoehe):
        return None
    zeiger = []
    for z in zeilen:                                                # der Zeiger zählt jetzt ab der neuen Ecke
        w = z.split()
        zeiger.append(f"P {w[1]} {int(w[2]) - links} {int(w[3]) - oben}" if w and w[0] == "P" and len(w) == 4 else z)
    return {"b": b, "h": h, "zeiger": zeiger, "filter": f"h264_metadata=crop_left={links}:crop_top={oben}:crop_right={gb - b - links}:crop_bottom={gh - h - oben}"}


# ---- MP4 ohne Abschluss (LiFlow 1.0 bis 1.2) ----
def _kaesten(d, ab, bis):
    """(Anfang, Art, Größe, Kopflänge) der Kästen; der letzte darf abgeschnitten oder bis zum Dateiende offen sein."""
    while ab + 8 <= bis:
        g, art, kopf = struct.unpack(">I4s", d[ab:ab + 8]) + (8,)
        if g == 1:
            if ab + 16 > bis:
                return
            g, kopf = struct.unpack(">Q", d[ab + 8:ab + 16])[0], 16
        if g == 0 or art == b"mdat" and ab + g > bis:
            g = bis - ab
        if g < kopf or ab + g > bis:
            return
        yield ab, art, g, kopf
        ab += g


def heil(datei):
    """Hat die MP4 ihr endgültiges Verzeichnis? Liest nur die Köpfe."""
    try:
        gesamt, ab, verzeichnis = Path(datei).stat().st_size, 0, False
        with open(datei, "rb") as d:
            while ab + 8 <= gesamt:
                d.seek(ab)
                g, art, lang = struct.unpack(">I4sQ", d.read(16).ljust(16, b"\0"))
                g = lang if g == 1 else g or gesamt - ab
                if art == b"moof" or g < 8 or ab + g > gesamt:
                    return False
                if art == b"moov":
                    d.seek(ab)
                    verzeichnis = b"mvex" not in d.read(g)
                ab += g
        return verzeichnis
    except (OSError, struct.error):
        return False


def repariere(kaputt, neu):
    """Die Stücke aus dem ersten Verzeichnis und allen Teilverzeichnissen lesen und mit unveränderten Daten eine normale MP4 schreiben (nach Michelles Rettung
    vom 25.12.2026). True, wenn jedes Byte zugeordnet ist."""
    with open(kaputt, "rb") as datei, mmap.mmap(datei.fileno(), 0, access=mmap.ACCESS_READ) as d:
        try:
            return _repariere(d, neu)
        except (struct.error, IndexError, KeyError, TypeError, ValueError) as e:
            Path(neu).unlink(missing_ok=True)
            raise Verloren(tr("Die Aufnahme lässt sich nicht von selbst wiederherstellen.")) from e


def _repariere(d, neu):
    U = lambda p: struct.unpack(">I", d[p:p + 4])[0]
    Q = lambda p: struct.unpack(">Q", d[p:p + 8])[0]

    def finde(ort, *weg):
        a, g = ort
        for art in weg:
            a, g = next((x, gg) for x, k, gg, _h in _kaesten(d, a + 8, a + g) if k == art)
        return a, g

    def finde_oder(ort, *weg):
        try:
            return finde(ort, *weg)
        except StopIteration:
            return None

    oben = list(_kaesten(d, 0, len(d)))
    mdats = [(a + h, a + g) for a, k, g, h in oben if k == b"mdat"]
    moov = next(((a, g) for a, k, g, _h in oben if k == b"moov"), None)
    if not moov or not mdats:
        raise ValueError("ohne Verzeichnis")
    mvhd = finde(moov, b"mvhd")
    takt = U(mvhd[0] + (28 if d[mvhd[0] + 8] else 20))
    spuren, proben = {}, collections.defaultdict(list)              # Probe: (Zeit, Dauer, Ort, Größe, Schlüsselbild)
    for a, k, g, _h in _kaesten(d, moov[0] + 8, sum(moov)):
        if k != b"trak":
            continue
        trak = (a, g)
        tkhd, mdhd, hdlr, stbl = finde(trak, b"tkhd"), finde(trak, b"mdia", b"mdhd"), finde(trak, b"mdia", b"hdlr"), finde(trak, b"mdia", b"minf", b"stbl")
        if d[tkhd[0] + 8] or d[mdhd[0] + 8]:
            raise ValueError("lange Zeiten")
        nr = U(tkhd[0] + 20)
        spuren[nr] = {"trak": trak, "tkhd": tkhd, "mdhd": mdhd, "hdlr": hdlr, "stbl": stbl, "takt": U(mdhd[0] + 20), "ton": d[hdlr[0] + 16:hdlr[0] + 20] == b"soun"}
        stsz, stts, stsc = (finde(stbl, k)[0] for k in (b"stsz", b"stts", b"stsc"))
        fest, zahl = U(stsz + 12), U(stsz + 16)
        if not zahl:
            continue
        dauern = [U(stts + 20 + 8 * i) for i in range(U(stts + 12)) for _ in range(U(stts + 16 + 8 * i))]
        kurz = finde_oder(stbl, b"stco")
        orte = [U(kurz[0] + 16 + 4 * i) for i in range(U(kurz[0] + 12))] if kurz else (lambda o: [Q(o + 16 + 8 * i) for i in range(U(o + 12))])(finde(stbl, b"co64")[0])
        je = [(U(stsc + 16 + 12 * i), U(stsc + 20 + 12 * i)) for i in range(U(stsc + 12))]
        stss = finde_oder(stbl, b"stss")
        schluessel = {U(stss[0] + 16 + 4 * i) for i in range(U(stss[0] + 12))} if stss else None
        i = zeit = 0
        for block, ort in enumerate(orte, 1):
            for _ in range([m for erster, m in je if erster <= block][-1]):
                if i < zahl:
                    groesse = fest or U(stsz + 20 + 4 * i)
                    i += 1
                    proben[nr].append((zeit, dauern[i - 1], ort, groesse, schluessel is None or i in schluessel))
                    ort, zeit = ort + groesse, zeit + dauern[i - 1]
    vorgabe = {U(a + 12): (U(a + 20), U(a + 24), U(a + 28)) for a, k, _g, _h in _kaesten(d, finde(moov, b"mvex")[0] + 8, sum(finde(moov, b"mvex"))) if k == b"trex"}

    # Teilverzeichnisse: laeufe je Spur = [Anfangszeit, [[Dauer, Ort, Größe, Schlüsselbild, wie viele sich den Platz teilen, das wievielte davon], …]]
    laeufe = collections.defaultdict(list)
    for a, k, g, h in oben:
        if k != b"moof":
            continue
        for x, kk, gg, _h in _kaesten(d, a + h, a + g):
            if kk != b"traf":
                continue
            nr, zeit, stuecke, weiter, basis, dd, ds, df = 0, 0, [], None, a, 0, 0, 0
            for c, art, _s, _h in _kaesten(d, x + 8, x + gg):
                wahl = U(c + 8) & 0xffffff
                p = c + 16
                if art == b"tfhd":
                    nr = U(c + 12)
                    dd, ds, df = vorgabe[nr]
                    if wahl & 1:
                        basis, p = Q(p), p + 8
                    p += 4 * bool(wahl & 2)
                    if wahl & 8:
                        dd, p = U(p), p + 4
                    if wahl & 16:
                        ds, p = U(p), p + 4
                    if wahl & 32:
                        df = U(p)
                elif art == b"tfdt":
                    zeit = Q(c + 12) if d[c + 8] else U(c + 12)
                elif art == b"trun":
                    zahl, ort, erstes = U(c + 12), weiter, None
                    if wahl & 1:
                        ort, p = basis + struct.unpack(">i", d[p:p + 4])[0], p + 4
                    if wahl & 4:
                        erstes, p = U(p), p + 4
                    for i in range(zahl):
                        dauer, groesse, flagge = dd, ds, df if erstes is None or i else erstes
                        if wahl & 0x100:
                            dauer, p = U(p), p + 4
                        if wahl & 0x200:
                            groesse, p = U(p), p + 4
                        if wahl & 0x400:
                            flagge, p = U(p), p + 4
                        p += 4 * bool(wahl & 0x800)
                        stuecke.append([dauer, ort, groesse, not flagge & 0x10000, zahl, i])
                        ort += groesse
                    weiter = ort
            if stuecke:
                laeufe[nr].append((zeit, stuecke))

    # mp4mux lässt in manchen trun Größe und Dauer weg, ohne einen Vorgabewert zu nennen: Größe = bis zum nächsten Stück, Dauer = Rest bis zum nächsten Lauf
    punkte = sorted({s[1] for l in laeufe.values() for _z, st in l for s in st} | {p[2] for l in proben.values() for p in l} | {x for m in mdats for x in m})
    for nr, liste in laeufe.items():
        for (zeit, stuecke), danach in zip(liste, [*liste[1:], None]):
            for s in stuecke:
                if not s[2]:
                    platz = punkte[bisect.bisect_right(punkte, s[1])] - s[1]
                    s[2] = platz // s[4]
                    s[1] += s[2] * s[5]
            if fehlt := [s for s in stuecke if not s[0]]:
                rest = danach[0] - zeit - sum(s[0] for s in stuecke) if danach else 0
                for s in fehlt:
                    s[0] = 1024 if spuren[nr]["ton"] else max(1, rest // len(fehlt)) if rest > 0 else spuren[nr]["takt"] // 60
            for dauer, ort, groesse, schluessel, _n, _i in stuecke:
                proben[nr].append((zeit, dauer, ort, groesse, schluessel))
                zeit += dauer
    anfaenge = [m[0] for m in mdats]

    def drin(ort, groesse):
        i = bisect.bisect(anfaenge, ort) - 1
        return groesse and i >= 0 and ort + groesse <= mdats[i][1]
    for nr in list(spuren):
        proben[nr] = sorted(p for p in proben[nr] if drin(p[2], p[3]))
        if not proben[nr]:
            del spuren[nr], proben[nr]
    if not any(not s["ton"] for s in spuren.values()):
        raise ValueError("ohne Bild")
    folge = sorted({(p[2], p[3]) for nr in spuren for p in proben[nr]})
    belegt = sum(g for _o, g in folge)

    kasten = lambda art, *t: struct.pack(">I4s", 8 + sum(map(len, t)), art) + b"".join(t)
    voll = lambda art, *t: kasten(art, bytes(4), *t)
    I = lambda *w: struct.pack(f">{len(w)}I", *w)
    wo, traks, gesamt = {}, b"", 0
    with open(neu, "wb") as z:
        z.write(d[:oben[0][2]] if oben[0][1] == b"ftyp" else kasten(b"ftyp", b"isom", I(0), b"isomiso2avc1mp41"))
        z.write(struct.pack(">I4sQ", 1, b"mdat", 16 + belegt))
        for ort, groesse in folge:
            wo[ort] = z.tell()
            z.write(d[ort:ort + groesse])
        for nr, s in spuren.items():
            liste = proben[nr]
            dauern = [max(0, b[0] - a[0]) for a, b in zip(liste, liste[1:])] + [liste[-1][1]]
            gruppen = []
            for x in dauern:
                if gruppen and gruppen[-1][1] == x:
                    gruppen[-1][0] += 1
                else:
                    gruppen.append([1, x])
            stsd, minf = finde(s["stbl"], b"stsd"), finde(s["trak"], b"mdia", b"minf")
            schluessel = [i for i, p in enumerate(liste, 1) if p[4]]
            stbl = kasten(b"stbl", d[stsd[0]:sum(stsd)], voll(b"stts", I(len(gruppen)), *(I(*x) for x in gruppen)),
                          *([voll(b"stss", I(len(schluessel), *schluessel))] if len(schluessel) < len(liste) else []), voll(b"stsc", I(1, 1, 1, 1)),
                          voll(b"stsz", I(0, len(liste), *(p[3] for p in liste))), voll(b"co64", I(len(liste)), struct.pack(f">{len(liste)}Q", *(wo[p[2]] for p in liste))))
            leer = round(liste[0][0] * takt / s["takt"])             # die Spur beginnt später: leerer Anfang aus der ersten Zeit und der alten Schnittliste
            if elst := finde_oder(s["trak"], b"edts", b"elst"):
                leer += sum(U(elst[0] + 16 + 12 * i) for i in range(U(elst[0] + 12)) if not d[elst[0] + 8] and U(elst[0] + 20 + 12 * i) == 0xffffffff)
            lang = sum(dauern) * takt // s["takt"]
            tkhd, mdhd = bytearray(d[s["tkhd"][0]:sum(s["tkhd"])]), bytearray(d[s["mdhd"][0]:sum(s["mdhd"])])
            tkhd[28:32], mdhd[24:28], gesamt = I(lang + leer), I(sum(dauern)), max(gesamt, lang + leer)
            schnitte = ([I(leer, 0xffffffff, 0x10000)] if leer else []) + [I(lang, 0, 0x10000)]
            rest = b"".join(d[a:a + g] for a, k, g, _h in _kaesten(d, minf[0] + 8, sum(minf)) if k != b"stbl")
            traks += kasten(b"trak", bytes(tkhd), kasten(b"edts", voll(b"elst", I(len(schnitte)), *schnitte)),
                            kasten(b"mdia", bytes(mdhd), d[s["hdlr"][0]:sum(s["hdlr"])], kasten(b"minf", rest, stbl)))
        kopf = bytearray(d[mvhd[0]:sum(mvhd)])
        if kopf[8]:
            kopf[32:40] = struct.pack(">Q", gesamt)
        else:
            kopf[24:28] = I(gesamt)
        z.write(kasten(b"moov", bytes(kopf), traks))
    return belegt == sum(b - a for a, b in mdats)
