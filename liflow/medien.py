"""Zusätzliche Medien im Projekt: Bilder, bewegte Bilder, Videos, Musik. Alles wird in den Projektordner übernommen."""
import json
import re
import shutil
import subprocess
import tempfile
import threading
import time

import cairo

from .i18n import tr
from . import umgebung
from .leser import Gdk, GLib, Leser, Ruecklauf


class MedienFehler(Exception):
    pass


def pruefe(datei):
    return _pruefe(datei)[:4]


def hdr_filter(kennlinie):
    """HDR (PQ und HLG, etwa von Handys und UHD-Filmen) auf normale Helligkeit umrechnen; ohne das wirkt es flau und dunkel."""
    if kennlinie not in ("smpte2084", "arib-std-b67"):
        return ""
    return (f"setparams=color_primaries=bt2020:color_trc={kennlinie}:colorspace=bt2020nc,zscale=t=linear:npl=203,format=gbrpf32le,zscale=p=bt709,tonemap=mobius:desat=0,"
            "zscale=t=bt709:m=bt709:r=tv,format=yuv420p,")


def _pruefe(datei):
    """(Art, Dauer, Ton?, Maße, Helligkeitskennlinie)"""
    aus = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name,width,height,nb_frames,color_transfer:stream_disposition="
                          "attached_pic:format=duration,format_name", "-of", "json", str(datei)], capture_output=True, text=True)
    d = json.loads(aus.stdout or "{}")
    spuren = d.get("streams", [])
    bild = next((s for s in spuren if s["codec_type"] == "video" and not s.get("disposition", {}).get("attached_pic")), None)
    ton = any(s["codec_type"] == "audio" for s in spuren)
    form = d.get("format", {}).get("format_name", "")
    dauer = float(d.get("format", {}).get("duration") or 0)
    if bild and (form == "gif" or bild["codec_name"] == "apng"):
        typ = "folge"
    elif bild and ("image" in form or form.endswith("_pipe") or (not ton and dauer < 0.1)):
        typ = "bild"
    elif bild:
        typ = "video"
    elif ton:
        typ = "musik"
    else:
        raise MedienFehler(tr("Diese Datei enthält weder Bild noch Audio."))
    return typ, dauer, ton, (bild["width"], bild["height"]) if bild else None, bild.get("color_transfer") if bild else None


class Teil:
    """Datei auf einem Medienserver, davon vielleicht nur ein Ausschnitt. groesse: geschätzte Bytes des Ausschnitts."""

    def __init__(self, bruecke, ab=None, laenge=None, groesse=0, fortschritt=None):
        self.bruecke, self.ab, self.laenge, self.groesse, self.fortschritt = bruecke, ab, laenge, groesse, fortschritt


def uebernehmen(projekt, datei, fortschritt=lambda p: None):
    """Datei ins Projekt holen (läuft im Hintergrund) → Angaben für den Clip. fortschritt(0–1) bricht ab, indem es eine Ausnahme wirft;
    dann und bei jedem Fehler bleibt nichts zurück."""
    name, ordner = f"m{time.time_ns() // 1000}", projekt.ordner / "medien"
    teil = datei if isinstance(datei, Teil) else None
    try:
        if not teil:
            return _uebernehmen(ordner, name, datei, fortschritt)
        with teil.bruecke as b:
            try:
                aus = _uebernehmen(ordner, name, b.url, lambda p: teil.fortschritt(p, teil.groesse), teil)
            except BaseException as e:
                if b.fehler and b.fehler is not e:
                    raise b.fehler from e
                raise
            if b.fehler:
                raise b.fehler
            return aus
    except BaseException:
        for p in ordner.glob(name + "*"):
            shutil.rmtree(p) if p.is_dir() else p.unlink(missing_ok=True)
        raise


def _lies(befehl, zeile, env=None):
    """Programm laufen lassen und jede Zeile weitergeben. Wirft zeile() eine Ausnahme, endet das Programm sofort."""
    with tempfile.TemporaryFile("w+") as f:
        e = subprocess.Popen(befehl, stdout=subprocess.PIPE, stderr=f, text=True, env=env)
        try:
            for z in e.stdout:
                zeile(z)
            rc = e.wait()
        finally:
            if e.poll() is None:
                e.kill()
                e.wait()
            e.stdout.close()
        f.seek(0)
        return rc, f.read()


def _ffmpeg(datei, *arg, vor=(), env=None, dauer=0, fortschritt=lambda p: None, leise=False):
    def zeile(z):
        if m := re.match(r"out_time_us=(\d+)", z):
            fortschritt(min(1, int(m[1]) / 1e6 / dauer) if dauer else 0)
        elif z.startswith("progress="):                     # kommt auch, solange es noch keine Zeit gibt
            fortschritt(0) if not dauer else None
    fortschritt(0)
    rc, meldung = _lies([*(("nice", "-n", "15") if leise else ()), "ffmpeg", "-progress", "pipe:1", "-nostats", "-stats_period", "0.2", "-v", "error", "-nostdin", "-y", *vor,
                         "-i", str(datei), "-map_metadata", "-1", *arg], zeile, env)      # Ort, Gerät und Titel gehen niemanden etwas an
    if rc:
        raise MedienFehler(tr("Die Datei ließ sich nicht umwandeln: ") + meldung.replace(str(datei), "").strip()[-200:])


# So viele Bildpunkte dürfen zwischen zwei Schlüsselbildern liegen, damit das Springen flüssig bleibt (gemessen: 720p mit 3 s Abstand im Mittel 0,17 s)
SPRUNGWEITE = 100_000_000


def _abstand(datei, fortschritt):
    """Bildpunkte zwischen zwei Schlüsselbildern, wenn sich das Bild ohne Neukodieren verwenden lässt, sonst None."""
    aus = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_streams", "-show_entries", "format=format_name", "-of", "json", str(datei)], capture_output=True, text=True)
    d = json.loads(aus.stdout or "{}")
    v = next(iter(d.get("streams", [])), {})
    if not (v.get("codec_name") == "h264" and v.get("pix_fmt") == "yuv420p" and v["width"] <= 1920 and v["width"] % 2 == v["height"] % 2 == 0
            and v.get("sample_aspect_ratio", "1:1") in ("1:1", "0:1") and v.get("field_order", "unknown") in ("progressive", "unknown")
            and v.get("color_range", "tv") in ("tv", "unknown") and v.get("color_space", "unknown") in ("unknown", "bt709", "smpte170m", "bt470bg")
            and v.get("color_transfer", "unknown") in ("unknown", "bt709", "smpte170m", "iec61966-2-1")
            and not any(x.get("rotation") for x in v.get("side_data_list", []))
            and {"mp4", "matroska"} & set(d.get("format", {}).get("format_name", "").split(","))):
        return None
    n = weit = 0
    beginn, gut = None, True

    def zeile(z):
        nonlocal n, weit, beginn, gut
        zeit, _, art = z.strip().partition(",")
        if not art or zeit == "N/A":
            gut = gut and not z.strip()
            return
        if "K" in art:
            n, beginn = 0, float(zeit)
        elif beginn is None or float(zeit) < beginn:        # Bilder vor dem Schlüsselbild wären nach einem Sprung kaputt
            gut = False
        n += 1
        weit = max(weit, n)
        if n % 30 == 0:
            fortschritt(0)
    rc, _m = _lies(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts_time,flags", "-of", "csv=p=0", str(datei)], zeile)
    return weit * v["width"] * v["height"] if gut and weit and not rc else None


def _ton_passt(datei):
    """AAC-LC mit 48 kHz in Stereo aus MP4 oder Matroska bleibt, wie es ist: Bei langen Filmen kostete sonst fast nur noch der Ton Zeit."""
    aus = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=codec_name,profile,sample_rate,channels:format=format_name", "-of", "json", str(datei)],
                         capture_output=True, text=True)
    d = json.loads(aus.stdout or "{}")
    a = next(iter(d.get("streams", [])), {})
    return (a.get("codec_name"), a.get("profile"), a.get("sample_rate"), a.get("channels")) == ("aac", "LC", "48000", 2) and \
        bool({"mp4", "matroska"} & set(d.get("format", {}).get("format_name", "").split(",")))


def _lesbar(datei, masse):
    """Zeigt der eigene Leser das Bild in voller Größe? Ein Zuschnitt am linken Rand etwa bliebe sonst stehen."""
    leser = Leser(datei)
    try:
        leser.ruecke(0)
        s = leser.jetzt and leser.jetzt[1].get_caps().get_structure(0)
        return bool(s) and (s.get_value("width"), s.get_value("height")) == tuple(masse)
    finally:
        leser.zu()


def _bild_neu(kennlinie=None):
    """(vor, Einstellungen, Umgebung), um ein Bild schnittfreundlich neu zu kodieren: H.264, höchstens 1920 breit, jede Sekunde ein Schlüsselbild."""
    from .ausgabe import _encoder, hardware_da
    env = umgebung.mit_treiber()
    vor, filt, code = _encoder(hardware_da(env), 20)
    return vor, ["-map", "0:v:0", "-map", "0:a:0?", "-vf", "scale='trunc(min(1920,iw*sar)/2)*2':-2,setsar=1," + hdr_filter(kennlinie) + filt, *code, "-g", "30", "-bf", "0",
                 "-colorspace", "bt709"], env


def _uebernehmen(ordner, name, datei, fortschritt, teil=None):
    typ, dauer, ton, masse, kennlinie = _pruefe(datei)
    ordner.mkdir(exist_ok=True)
    schnitt = ()
    if teil and teil.ab is not None:
        schnitt, dauer = ("-ss", f"{teil.ab:.3f}", "-t", f"{teil.laenge:.3f}"), teil.laenge

    def ff(*arg, vor=(), env=None, dauer=dauer):
        _ffmpeg(datei, *arg, vor=(*vor, *schnitt), env=env, dauer=dauer, fortschritt=fortschritt)
    if typ == "musik":
        ziel = name + ".m4a"
        ff("-vn", "-c:a", "aac", "-b:a", "256k", "-ar", "48000", "-ac", "2", str(ordner / ziel))
        return {"typ": typ, "datei": ziel, "dauer": pruefe(ordner / ziel)[1]}
    if typ == "bild":
        ziel = name + ".png"
        ff("-frames:v", "1", "-vf", "scale='min(2560,iw)':-1", "-pix_fmt", "rgba", str(ordner / ziel))
        b, h = pruefe(ordner / ziel)[3]
        return {"typ": typ, "datei": ziel, "seite": b / h}
    if typ == "folge":
        (ordner / name).mkdir()
        ff("-t", "8", "-vf", "fps=15,scale='min(640,iw)':-1", "-pix_fmt", "rgba", str(ordner / name / "%04d.png"), dauer=min(dauer, 8))
        n = len(list((ordner / name).iterdir()))
        return {"typ": typ, "datei": name, "bilder": n, "seite": masse[0] / masse[1]}
    ziel = name + ".mp4"
    tonart = ["-c:a", "copy"] if not teil and _ton_passt(datei) else ["-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"]
    weit = None if teil else _abstand(datei, fortschritt)
    if weit:
        try:
            # filter_units: Auch im Bildstrom selbst können Angaben zu Gerät, Ort oder Programm stehen (SEI); fürs Bild werden sie nicht gebraucht
            ff("-map", "0:v:0", "-map", "0:a:0?", "-map_chapters", "-1", "-c:v", "copy", "-bsf:v", "filter_units=remove_types=6", *tonart, str(ordner / ziel))
            if not _lesbar(ordner / ziel, masse):
                weit = None
        except MedienFehler:
            weit = None
    if not weit:
        vor, code, env = _bild_neu(kennlinie)
        ff(*code, *tonart, str(ordner / ziel), vor=vor, env=env)
    _t, dauer, ton, masse = pruefe(ordner / ziel)
    return {"typ": typ, "datei": ziel, "dauer": dauer, "hat_ton": ton, "seite": masse[0] / masse[1], "masse": masse, "traege": bool(weit) and weit > SPRUNGWEITE}


def reiche_nach(datei, fortschritt):
    """Zu einem unverändert übernommenen Video die schnittfreundliche Fassung daneben anlegen → „….neu“, bereit zum Tauschen. Ton und Länge bleiben."""
    neu = datei.with_name(datei.name + ".neu")              # „.neu“ kommt nicht mit in Kopien des Projekts
    try:
        _t, dauer, ton, masse = pruefe(datei)
        vor, code, env = _bild_neu()
        _ffmpeg(datei, *code, "-c:a", "copy", "-f", "mp4", str(neu), vor=vor, env=env, dauer=dauer, fortschritt=fortschritt, leise=True)
        _t, dauer2, ton2, masse2 = pruefe(neu)
        if abs(dauer2 - dauer) > 0.1 or (ton2, masse2) != (ton, masse):
            raise MedienFehler(f"{dauer} {masse} → {dauer2} {masse2}")
        return neu
    except BaseException:
        neu.unlink(missing_ok=True)
        raise


class Bildquellen:
    """Liefert zu jedem Clip das Bild zur Zeit t der Zeitachse. Öffnet jede Datei nur so oft, wie gleichzeitig nötig:
    Clips, die gerade nicht im Bild sind, geben ihren Leser an den nächsten Clip derselben Datei weiter."""

    def __init__(self, projekt):
        self.p, self.bilder, self.texturen = projekt, {}, {}
        self.leser = []                     # [Leser, Schlüssel, Clipnummer]
        self.tempo = 0                      # der laufenden Wiedergabe, rückwärts negativ; 0 = steht
        self.export = False                 # jedes Bild genau, auch wenn es dauert
        self.ruecklauf = {}                 # Clipnummer → Ruecklauf
        self.faeden = {}                    # Clipnummer → Vorbereitung im Hintergrund

    def _schluessel(self, c):
        if c["art"] == "film":
            a = self.p.aufnahme_von(c)
            return a.film, 0, a.b
        if c["art"] == "kamera":
            return self.p.aufnahme_von(c).film, 1, None
        return self.p.ordner / "medien" / c["datei"], 0, None

    def _leser(self, c, benutzt):
        """benutzt: Nummern der Clips, die ihren Leser behalten müssen."""
        if faden := self.faeden.pop(c["nr"], None):
            faden.join(3)
        k = self._schluessel(c)
        if x := self._freier(c, k, benutzt):
            x[2] = c["nr"]
            return x[0]
        if not k[0].exists():
            return None
        neu = Leser(*k)
        self.leser.append([neu, k, c["nr"]])
        return neu

    def _freier(self, c, k, benutzt):
        passend = [x for x in self.leser if x[1] == k]
        return next((x for x in passend if x[2] == c["nr"]), None) or next((x for x in passend if x[2] not in benutzt), None)

    def beginne(self, clips):
        """Zu Beginn jedes Bilds: diese Clips sind jetzt zu sehen."""
        jetzt = time.monotonic()
        for nr, r in list(self.ruecklauf.items()):
            if not self.tempo or jetzt - r.gebraucht > 1:
                r.aus = True
                del self.ruecklauf[nr]
        self.sichtbar = {c["nr"] for c in clips}

    def _faellt(self, c):
        """Läuft die Quelle dieses Clips gerade rückwärts? Rückwärts gespult und umgedreht hebt sich auf."""
        return "still" not in c and self.tempo * (-1 if c.get("rueck") else 1) < 0

    def _zurueck(self, c, t):
        """Vorbereiteter Rücklauf des Clips, beim ersten Mal gestartet; None, solange er noch kein Bild hat."""
        r, q, k = self.ruecklauf.get(c["nr"]), self.p.dateizeit(c, min(t, self.p.ende(c))), self._schluessel(c)
        if not r:
            if not k[0].exists():
                return None
            r = self.ruecklauf[c["nr"]] = Ruecklauf(*k, q, 1.0)
        r.t, r.tempo, r.gebraucht = q, abs(self.tempo) * c["tempo"], time.monotonic()
        return r if r.bilder else None

    def _wo(self, c, t):
        wo = self.p.ordner / "medien" / c["datei"]
        return wo / f"{int(max(0, t - c['ab']) * 15) % c['bilder'] + 1:04d}.png" if c["art"] == "folge" else wo

    roh = None                                              # Nummer des Clips, dessen Hintergrundfarbe gerade ausgesucht wird

    def farben(self, c, t):
        """(Breite, Höhe, lies(Orte) → mittlere Farbe) des unbearbeiteten Bilds, sonst None. Orte in Anteilen des Bilds."""
        f = self.bild(c, t)
        if not f:
            return None
        f.flush()
        daten, b, h, zeile = f.get_data(), f.get_width(), f.get_height(), f.get_stride()

        def lies(orte):
            proben = []
            for x, y in orte:                               # je 5 × 5 Bildpunkte, das glättet Rauschen
                x, y = max(2, min(b - 3, int(x * b))), max(2, min(h - 3, int(y * h)))
                p = [bytes(daten[(y + j) * zeile + (x + i) * 4:][:3]) for j in range(-2, 3) for i in range(-2, 3)]
                proben.append([sum(q[k] for q in p) / 25 for k in (2, 1, 0)])
            return "#" + "".join(f"{round(sorted(q[k] for q in proben)[len(proben) // 2]):02x}" for k in range(3))
        return b, h, lies

    def hintergrund(self, c, t):
        """Farbe, die am oberen und seitlichen Rand vorherrscht, sonst Grün."""
        f = self.farben(c, t)
        return f[2]([(i / 10, 0.03) for i in range(1, 10)] + [(x, i / 10) for x in (0.03, 0.97) for i in range(1, 8)]) if f else "#00b140"

    def bild(self, c, t):
        """cairo-Fläche für den Export."""
        if c["art"] not in ("bild", "folge"):
            if self._faellt(c):
                r = self._zurueck(c, t)
                b = r and r.bild(self.p.dateizeit(c, t))
                return b and r.leser._flaeche(b[1])
            leser = self._leser(c, self.sichtbar | set(self.faeden))
            return leser and leser.bild(self.p.dateizeit(c, t), self.export and c.get("rueck", False))
        wo = self._wo(c, t)
        if wo not in self.bilder:
            try:
                self.bilder[wo] = cairo.ImageSurface.create_from_png(str(wo))
            except (OSError, cairo.Error):
                self.bilder[wo] = None
        return self.bilder[wo]

    def textur(self, c, t):
        """Dasselbe für die Grafikkarte."""
        if c["art"] not in ("bild", "folge"):
            if self._faellt(c):
                r = self._zurueck(c, t)
                if r:
                    return r.textur(self.p.dateizeit(c, t))
                x = next((x for x in self.leser if x[2] == c["nr"] and x[0]._textur), None)
                return x and x[0]._textur                   # bis das erste Bild da ist, bleibt das letzte stehen
            leser = self._leser(c, self.sichtbar | set(self.faeden))
            return leser and leser.textur(self.p.dateizeit(c, t), self.export and c.get("rueck", False))
        faden = self.faeden.get(c["nr"])
        if faden and faden is not threading.current_thread():
            faden.join(3)
            self.faeden.pop(c["nr"], None)
        wo = self._wo(c, t)
        if wo not in self.texturen:
            try:
                self.texturen[wo] = Gdk.Texture.new_from_filename(str(wo))
            except GLib.Error:
                self.texturen[wo] = None
        return self.texturen[wo]

    def vorab(self, t, voraus=0.8):
        """Während der Wiedergabe: was gleich ins Bild kommt, schon öffnen, damit Schnitte nicht haken."""
        for c in self.p.clips:                              # alles, dessen Quelle gleich rückwärts läuft
            rand = self.p.ende(c) if self.tempo < 0 else c["ab"]
            if 0 < (rand - t) * self.tempo <= voraus * self.tempo ** 2 and c["art"] in ("film", "kamera", "video") and c.get("zeigen", True) and \
                    self._faellt(c):
                self._zurueck(c, max(c["ab"], min(t, self.p.ende(c))))
        if self.tempo < 0:
            return
        for c in self.p.clips:
            if t < c["ab"] <= t + voraus and c["art"] == "bild" and self._wo(c, t) not in self.texturen and c["nr"] not in self.faeden:
                faden = self.faeden[c["nr"]] = threading.Thread(target=self.textur, args=(c, t), daemon=True)
                faden.start()
            elif t < c["ab"] <= t + voraus and c["art"] in ("film", "kamera", "video") and c.get("zeigen", True) and \
                    not self._faellt(c) and c["nr"] not in self.faeden and not any(x[2] == c["nr"] for x in self.leser):
                k = self._schluessel(c)
                x = self._freier(c, k, self.sichtbar | set(self.faeden))
                if x:
                    x[2] = c["nr"]

                def arbeit(x=x, k=k, c=c):                  # auch das Öffnen selbst dauert, also nicht im Hauptablauf
                    if not x:
                        if not k[0].exists():
                            return
                        x = [Leser(*k), k, c["nr"]]
                        self.leser.append(x)
                    x[0].ruecke(self.p.dateizeit(c, c["ab"]))
                faden = self.faeden[c["nr"]] = threading.Thread(target=arbeit, daemon=True)
                faden.start()

    def warte(self):
        for f in self.faeden.values():
            f.join(3)
        self.faeden = {}

    def zu(self):
        self.warte()
        for r in self.ruecklauf.values():
            r.aus = True
        for r in self.ruecklauf.values():
            r.join(2)
        self.ruecklauf = {}
        for x in self.leser:
            x[0].zu()
        self.leser, self.bilder, self.texturen = [], {}, {}
