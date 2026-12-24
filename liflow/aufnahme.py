"""Aufnahmeprozess. Eigener Prozess, damit der LD_PRELOAD-Zusatz und der Videotreiber nur hier wirken.

  python3 -m liflow.aufnahme <ordner.liflow> [--mikrofon] [--ton] [--kamera /dev/video0] [--bereich x,y,b,h | --fenster]

Mit --fenster fragt GNOME selbst, welches Fenster freigegeben wird. Danach kommt die Meldung „gewaehlt“ und die Aufnahme
beginnt mit der Zeile „los“ auf stdin.

Alles landet in einer Datei aufnahme.mp4 mit gemeinsamer Zeitbasis: video 0 = Bildschirm ohne Zeiger, danach je nach Wahl
Kamera, Computerton, Mikrofon. Der Zeiger steht in zeiger.txt, Klicks in klicks.txt. Meldungen als JSON-Zeilen auf stdout.
Die Zeile „marke“ setzt eine Marke. Die Zeile „pause“ hält an und setzt fort: Was dazwischen kommt, wird verworfen, die Zeiten danach rücken auf. Nach
--hoechstens Sekunden Aufnahme endet sie von selbst. Beenden: Zeile „stopp“ auf stdin, SIGINT/SIGTERM oder das orange Freigabe-Symbol von GNOME.
"""
import argparse
import array
import ctypes
import fcntl
import glob
import json
import math
import os
import signal
import struct
import sys
import threading
import time
from pathlib import Path

import gi
gi.require_version("Gst", "1.0")
gi.require_version("GstVideo", "1.0")
from gi.repository import Gio, GLib, Gst, GstVideo  # noqa: E402

from .i18n import tr
from . import umgebung  # noqa: E402

SC = "org.gnome.Mutter.ScreenCast"
PORTAL = "org.freedesktop.portal.Desktop"
SC_PORTAL = "org.freedesktop.portal.ScreenCast"
P_PFAD = "/org/freedesktop/portal/desktop"

# Ohne das verbindet PipeWire einen verwaisten Bildstrom von selbst mit der nächsten Videoquelle – das wäre die Kamera
FEST = 'stream-properties="props,node.dont-reconnect=true,node.dont-fallback=true,node.dont-move=true"'


def melde(art, **werte):
    try:
        print(json.dumps({"art": art, **werte}, ensure_ascii=False), flush=True)
    except OSError:                         # die App ist weg: trotzdem ordentlich zu Ende bringen
        sys.stdout = open(os.devnull, "w")


class Klicks(threading.Thread):
    """Mausklicks und Tippen auf dem Trackpad aus /dev/input (nur Zeitpunkte). Tasten hält schon der Kernel zurück."""
    EVIOCSCLOCKID = 0x400445A0
    EVIOCSMASK = 0x40104593
    BTN = {0x110: 1, 0x111: 3, 0x112: 2}
    NUR = {1: (*BTN, 0x14A, 0x14D, 0x14E, 0x14F), 3: (0, 1)}        # Maustasten und Berührungen, dazu der Ort der Finger
    UMFANG = {0: 0x20, 1: 0x300, 3: 0x40}                           # wie viele Codes es je Ereignisart gibt; 0 = die Arten selbst

    def __init__(self, pfad):
        super().__init__(daemon=True)
        self.pfad = pfad
        self.tippen = False
        try:
            self.tippen = Gio.Settings.new("org.gnome.desktop.peripherals.touchpad").get_boolean("tap-to-click")
        except Exception:
            pass

    @staticmethod
    def maeuse(liste=None):
        """Mäuse und Trackpads. Tastaturen aus Software (etwa von Programmen zum Umbelegen) bleiben ganz außen vor; Funkmäuse, die
        sich auch als Tastatur ausgeben, schränkt der Filter ein."""
        for block in (liste or Path("/proc/bus/input/devices").read_text()).split("\n\n"):
            if "Sysfs=/devices/virtual/input/" in block and " kbd" in block.replace("=kbd", " kbd"):
                continue
            for zeile in block.splitlines():
                if zeile.startswith("H: Handlers=") and "mouse" in zeile:
                    for wort in zeile.split("=", 1)[1].split():
                        if wort.startswith("event"):
                            yield "/dev/input/" + wort

    @classmethod
    def filtere(cls, fd, nur):
        """Dem Kernel sagen, welche Ereignisse {Art: Codes} dieses Programm bekommt. OSError, wenn das nicht geht."""
        for art, codes in {0: nur, **nur}.items():
            maske = bytearray(math.ceil(cls.UMFANG[art] / 64) * 8)          # der Kernel nimmt nur Vielfache von 8 Bytes
            for c in codes:
                maske[c // 8] |= 1 << c % 8
            puffer = ctypes.create_string_buffer(bytes(maske), len(maske))
            fcntl.ioctl(fd, cls.EVIOCSMASK, struct.pack("IIQ", art, len(maske), ctypes.addressof(puffer)))

    @classmethod
    def zugang(cls):
        """Darf LiFlow wenigstens eine Maus oder ein Trackpad lesen?"""
        return any(os.access(p, os.R_OK) for p in cls.maeuse())

    def run(self):
        import select
        offen = {}
        for pfad in self.maeuse():
            try:
                fd = os.open(pfad, os.O_RDONLY | os.O_NONBLOCK)
            except OSError:
                continue
            try:
                self.filtere(fd, self.NUR)                  # zuerst: der Wechsel der Uhr verwirft, was bis dahin ankam
                fcntl.ioctl(fd, self.EVIOCSCLOCKID, struct.pack("i", time.CLOCK_MONOTONIC))
                offen[fd] = {"ab": None, "weg": 0, "x": None, "y": None, "finger": 1}
            except OSError:                                 # ohne Filter wird nichts gelesen
                os.close(fd)
        if not offen:                                       # ohne klicks.txt weiß das Schnittfenster, woran es liegt
            return
        self.datei = open(self.pfad, "w", buffering=1)
        groesse = struct.calcsize("llHHi")
        while offen:
            for fd in select.select(list(offen), [], [])[0]:
                try:
                    daten = os.read(fd, groesse * 64)
                except OSError:
                    offen.pop(fd)
                    continue
                z = offen[fd]
                for sek, mik, typ, code, wert in struct.iter_unpack("llHHi", daten):
                    t = sek * 1000000 + mik
                    if typ == 1 and code in self.BTN:
                        z["ab"] = None
                        self.datei.write(f"{t} {self.BTN[code]} {'ab' if wert else 'auf'}\n")
                    elif typ == 1 and code in (0x14D, 0x14E, 0x14F) and wert:    # zwei und mehr Finger
                        z["finger"] = code - 0x14D + 2
                    elif typ == 1 and code == 0x14A and self.tippen:             # BTN_TOUCH
                        if wert:
                            z.update(ab=t, weg=0, x=None, y=None, finger=1)
                        elif z["ab"] and t - z["ab"] < 180000 and z["weg"] < 150 and z["finger"] < 3:
                            k = 1 if z["finger"] == 1 else 3
                            self.datei.write(f"{z['ab']} {k} ab\n{t} {k} auf\n")
                    elif typ == 3 and code in (0, 1) and z["ab"]:
                        a = "xy"[code]
                        if z[a] is not None:
                            z["weg"] += abs(wert - z[a])
                        z[a] = wert


BLENDFORM = "audio/x-raw,format=F32LE,layout=interleaved,rate=48000,channels=2"         # so rechnet geblendet()


class Aufnahme:
    VORLAUF = 100 * Gst.MSECOND             # so weit im Voraus steht der Zeitpunkt einer Pause fest
    BLENDE = 20 * Gst.MSECOND               # so weich gehen Ton und Mikrofon in die Pause und wieder heraus

    def __init__(self, ordner, ton, mikrofon, kamera, bereich=None, fenster=False, hoechstens=0):
        self.bereich, self.fenster, self.fd = bereich, fenster, None
        self.hoechstens, self.pausen = hoechstens, []       # Pausen: [Anfang, Ende oder None] in Laufzeit (ns)
        self.ordner, self.ton, self.mikrofon, self.kamera = Path(ordner), ton, mikrofon, kamera
        self.schleife = GLib.MainLoop()
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        self.laeuft = False
        self.fehler = None
        self.pipeline = None

    def ruf(self, pfad, schnittstelle, methode, werte=None):
        return self.bus.call_sync(SC, pfad, schnittstelle, methode, werte, None, 0, 10000, None)

    def start(self):
        self.ordner.mkdir(parents=True, exist_ok=True)
        if self.fenster:
            return self.frage_fenster()
        info = self.bus.call_sync("org.gnome.Mutter.DisplayConfig", "/org/gnome/Mutter/DisplayConfig",
                                  "org.gnome.Mutter.DisplayConfig", "GetCurrentState", None, None, 0, 5000, None).unpack()
        haupt = next((m for m in info[2] if m[4]), info[2][0])          # Hauptbildschirm
        anschluss = haupt[5][0][0]
        modus = next(m for mon in info[1] if mon[0][0] == anschluss for m in mon[1] if m[6].get("is-current"))
        dreh = haupt[3] % 2
        b, h = (modus[2], modus[1]) if dreh else (modus[1], modus[2])
        layout = info[3].get("layout-mode", 2)                           # 1 = logisch (skaliert), 2 = physisch
        s = haupt[2] if layout == 1 else 1
        self.groesse = (b, h)
        flaeche = self.bereich or (haupt[0], haupt[1], round(b / s), round(h / s))
        self.sitzung = self.ruf("/org/gnome/Mutter/ScreenCast", SC, "CreateSession", GLib.Variant("(a{sv})", ({},))).unpack()[0]
        self.bus.signal_subscribe(SC, SC + ".Session", "Closed", self.sitzung, None, 0, lambda *_: self.stopp())
        strom = self.ruf(self.sitzung, SC + ".Session", "RecordArea", GLib.Variant("(iiiia{sv})", (
            *flaeche, {"cursor-mode": GLib.Variant("u", 2)}))).unpack()[0]         # 2 = Zeiger nur als Metadaten
        self.bus.signal_subscribe(SC, SC + ".Stream", "PipeWireStreamAdded", strom, None, 0,
                                  lambda *a: self.los(a[5].unpack()[0]))
        self.ruf(self.sitzung, SC + ".Session", "Start")

    # ---- Fenster: Auswahl und Freigabe über das Portal ----
    def portal(self, methode, form, werte, dann, **wahl):
        """Portal-Aufruf, dessen Antwort als Signal kommt; dann(ergebnis) nur bei Zustimmung."""
        self.nr = getattr(self, "nr", 0) + 1
        zeichen = f"liflow{os.getpid()}_{self.nr}"
        pfad = f"{P_PFAD}/request/{self.bus.get_unique_name()[1:].replace('.', '_')}/{zeichen}"

        def antwort(*a):
            self.bus.signal_unsubscribe(abo)
            code, ergebnis = a[5].unpack()
            if code:
                melde("abbruch" if code == 1 else "fehler", fehler=tr("Die Fensterauswahl ist nicht verfügbar."))
                self.fertig = True
                self.schleife.quit()
            else:
                dann(ergebnis)
        abo = self.bus.signal_subscribe(PORTAL, "org.freedesktop.portal.Request", "Response", pfad, None, 0, antwort)
        wahl["handle_token"] = GLib.Variant("s", zeichen)
        self.bus.call_sync(PORTAL, P_PFAD, SC_PORTAL, methode, GLib.Variant(form, (*werte, wahl)), None, 0, 20000, None)

    def frage_fenster(self):
        def sitzung(e):
            self.sitzung = e["session_handle"]
            self.bus.signal_subscribe(PORTAL, "org.freedesktop.portal.Session", "Closed", self.sitzung, None, 0, lambda *_: self.stopp())
            self.portal("SelectSources", "(oa{sv})", (self.sitzung,), quelle, types=GLib.Variant("u", 2),
                        cursor_mode=GLib.Variant("u", 4))
        def quelle(_e):
            self.portal("Start", "(osa{sv})", (self.sitzung, ""), gewaehlt)
        def gewaehlt(e):
            self.knoten = e["streams"][0][0]
            _w, liste = self.bus.call_with_unix_fd_list_sync(PORTAL, P_PFAD, SC_PORTAL, "OpenPipeWireRemote",
                                                             GLib.Variant("(oa{sv})", (self.sitzung, {})), None, 0, 10000, None, None)
            self.fd = liste.get(0)
            melde("gewaehlt")
        self.portal("CreateSession", "(a{sv})", (), sitzung, session_handle_token=GLib.Variant("s", f"liflow{os.getpid()}"))

    def befehl(self, zeile):
        if zeile.strip() == "los" and self.fd is not None and not self.pipeline:
            self.los(self.knoten)
            return True
        if zeile.strip() == "marke":
            if self.laeuft:
                with open(self.ordner / "marken.txt", "a") as d:
                    d.write(f"{self.pipeline.get_clock().get_time() // 1000}\n")
            return True
        if zeile.strip() == "pause":
            self.pause()
            return True
        self.stopp()
        return bool(zeile)

    @staticmethod
    def schatten(film, t, b, h, weit=48):
        """Breite des schwarzen Rands (unsichtbarer Fensterschatten) links, oben, rechts, unten; im Zweifel 0."""
        import subprocess
        for zeit in (max(0, t), 0):
            grau = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{zeit:.3f}", "-i", film, "-frames:v", "1", "-vf",
                                   f"crop={b}:{h}:0:0:exact=1,format=gray", "-f", "rawvideo", "-"], capture_output=True,
                                  env={k: v for k, v in os.environ.items() if k != "LD_LIBRARY_PATH"}, stdin=subprocess.DEVNULL).stdout
            if len(grau) == b * h:
                break
        else:
            return 0, 0, 0, 0
        zeile = lambda y: max(grau[y * b:(y + 1) * b])
        spalte = lambda x: max(grau[x::b])
        rand = [next((i for i in range(min(weit, n // 4)) if hell(ende(i)) > 24), None) for hell, ende, n in (
            (spalte, lambda i: i, b), (zeile, lambda i: i, h), (spalte, lambda i: b - 1 - i, b), (zeile, lambda i: h - 1 - i, h))]
        if None in rand or abs(rand[0] - rand[2]) > 2:          # kein klarer Schatten, sondern dunkler Inhalt
            return 0, 0, 0, 0
        return tuple(rand)

    def schneide_zu(self):
        """Der Fensterstrom ist so groß wie der Bildschirm: auf das (größte) Fenster zuschneiden, ohne neu zu kodieren."""
        import subprocess
        spurdatei, film, neu = self.ordner / "zeiger.txt", self.ordner / "aufnahme.mp4", self.ordner / "neu.mp4"
        zeilen = spurdatei.read_text().splitlines()
        spur = [tuple(map(int, z.split()[1:])) for z in zeilen if z.startswith("G ") and len(z.split()) == 6]
        if not spur or umgebung.frei(self.ordner) < film.stat().st_size + umgebung.MIN_FREI // 5:
            return
        t, x, y, b, h = max(spur, key=lambda s: s[3] * s[4])
        b, h = min(self.groesse[0], max(s[1] + s[3] for s in spur)), min(self.groesse[1], max(s[2] + s[4] for s in spur))
        links, oben, rechts, unten = self.schatten(film, (t - self.basis) / 1e6 + 0.3, b, h)
        links, oben = links & ~1, oben & ~1                     # H.264 schneidet in Zweierschritten
        b, h = (b - links - rechts) + 1 & ~1, (h - oben - unten) + 1 & ~1
        gb, gh = (v + 15 & ~15 for v in self.groesse)           # der Rand zählt ab der auf 16 aufgerundeten Größe
        if (b, h) == self.groesse:
            return
        rand = f"h264_metadata=crop_left={links}:crop_top={oben}:crop_right={gb - b - links}:crop_bottom={gh - h - oben}"
        env = {k: v for k, v in os.environ.items() if k != "LD_LIBRARY_PATH"}
        if subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", film, "-map", "0", "-c", "copy", "-copyts", "-bsf:v:0", rand, neu],
                          env=env, stdin=subprocess.DEVNULL).returncode == 0:
            neu.replace(film)
            self.groesse = (b, h)
            for i, z in enumerate(zeilen):                      # der Zeiger zählt jetzt ab der neuen Ecke
                w = z.split()
                if w and w[0] == "P" and len(w) == 4:
                    zeilen[i] = f"P {w[1]} {int(w[2]) - links} {int(w[3]) - oben}"
            spurdatei.write_text("\n".join(zeilen) + "\n")
        else:
            neu.unlink(missing_ok=True)

    def beschreibung(self, knoten, hardware):
        puffer = "queue max-size-time=4000000000 max-size-buffers=0 max-size-bytes=0"
        if hardware:
            enc = "vah264enc rate-control=cqp qpi=18 qpp=20 b-frames=0 key-int-max=30 name=enc"
            bild = ("capsfilter caps=video/x-raw(memory:DMABuf),format=DMA_DRM ! vapostproc ! "
                    f"video/x-raw(memory:VAMemory),format=NV12,colorimetry=bt709 ! {enc}")
            kam = f"vapostproc ! video/x-raw(memory:VAMemory),format=NV12 ! {enc}kamera"
        else:
            enc = "openh264enc complexity=low qp-max=24 qp-min=18 multi-thread=4 slice-mode=auto gop-size=30 name=enc"
            bild = f"capsfilter caps=video/x-raw ! videoconvert n-threads=4 ! queue ! {enc}"
            kam = f"videoconvert ! {enc}kamera"
        teile = [f"pipewiresrc name=bildschirm {f'fd={os.dup(self.fd)} ' if self.fd is not None else ''}path={knoten} {FEST} do-timestamp=true keepalive-time=500 resend-last=true ! {bild} ! "
                 f"{puffer} ! h264parse ! mux.video_0"]
        if self.kamera:
            teile.append(f"v4l2src name=kamera device={self.kamera} do-timestamp=true ! queue leaky=downstream ! videoconvert ! {kam} ! "
                         f"{puffer} ! h264parse ! mux.video_1")
        ton = (f"provide-clock=false ! {puffer} ! audioconvert ! FILTERaudioresample ! "
               f"{BLENDFORM} ! identity name=blendeNR ! audioconvert ! avenc_aac bitrate=256000 ! aacparse ! {puffer} ! mux.audio_")
        n = 0
        for an, geraet in ((self.ton, "@DEFAULT_MONITOR@"), (self.mikrofon, "@DEFAULT_SOURCE@")):
            if an:
                teile.append(f"pulsesrc device={geraet} client-name=LiFlow {ton}{n}".replace("NR", str(n)).replace(
                    "FILTER", "audiocheblimit mode=high-pass cutoff=80 poles=4 ! " if geraet == "@DEFAULT_SOURCE@" else ""))
                n += 1
        teile.append("mp4mux name=mux fragment-duration=1000 fragment-mode=first-moov-then-finalise ! "
                     f"filesink location=\"{self.ordner}/aufnahme.mp4\"")
        return "  ".join(teile)

    def los(self, knoten, hardware=True):
        self.hardware = hardware
        try:
            self.pipeline = Gst.parse_launch(self.beschreibung(knoten, hardware))
        except GLib.Error as e:
            return self.los(knoten, False) if hardware else self.ende(str(e.message))
        self.knoten = knoten
        self.tore()
        self.pipeline.use_clock(Gst.SystemClock.obtain())       # CLOCK_MONOTONIC, wie Zeiger und Klicks
        bus = self.pipeline.get_bus()
        bus.add_signal_watch()
        bus.connect("message", self.nachricht)
        self.pipeline.set_state(Gst.State.PLAYING)

    def nachricht(self, _bus, m):
        if m.type == Gst.MessageType.STATE_CHANGED and m.src == self.pipeline and not self.laeuft:
            if m.parse_state_changed()[1] == Gst.State.PLAYING:
                self.laeuft = True
                self.beginn = time.time()
                Klicks(self.ordner / "klicks.txt").start()
                GLib.timeout_add_seconds(2, self.platz)
                GLib.timeout_add(1000, self.schluesselbild)
                if self.hoechstens:
                    GLib.timeout_add(100, self.genug)
                melde("laeuft", hardware=self.hardware)
        elif m.type == Gst.MessageType.EOS:
            self.ende()
        elif m.type == Gst.MessageType.ERROR:
            fehler, einzelheiten = m.parse_error()
            print(einzelheiten, file=sys.stderr)
            if not self.laeuft and self.hardware:
                bus = self.pipeline.get_bus()
                bus.remove_signal_watch()
                self.pipeline.set_state(Gst.State.NULL)
                return self.los(self.knoten, False)
            if self.laeuft and m.src.get_name().startswith("bildschirm"):
                self.fehler = self.fehler or None       # über das orange Symbol beendet: der Bildstrom ist einfach weg
            else:
                self.fehler = fehler.message
            if self.laeuft:                 # was da ist, retten
                self.stopp()
                GLib.timeout_add(1500, self.ende, self.fehler)
            else:
                self.ende(self.fehler)

    # ---- Pause ----
    def laufzeit(self):
        return self.pipeline.get_clock().get_time() - self.pipeline.get_base_time()

    def tore(self):
        """Alle Quellen laufen in der Pause weiter (ein Mikrofon knackt beim Einschalten); hier kommt nichts durch."""
        for name in ("bildschirm", "kamera", "blende0", "blende1"):
            if q := self.pipeline.get_by_name(name):
                q.get_static_pad("src").add_probe(Gst.PadProbeType.BUFFER, self.tor, {"ton": name.startswith("blende"), "ab": None, "selbst": False})

    def tor(self, pad, info, stand):
        """stand: ob es Ton ist, wo er nach der letzten Pause wieder begann, und ob das Stück gerade selbst weitergegeben wird."""
        if stand["selbst"]:
            return Gst.PadProbeReturn.OK
        puffer = info.get_buffer()
        t, weg, zu = puffer.pts, 0, None
        for ab, bis in list(self.pausen):
            if t < ab:
                zu = ab
                break
            if bis is None or t < bis:
                stand["ab"] = None
                return Gst.PadProbeReturn.DROP
            weg += bis - ab
        if stand["ton"]:
            if weg and stand["ab"] is None:
                stand["ab"] = t
            auf = stand["ab"] if weg else None
            if auf is not None and t < auf + self.BLENDE or zu is not None and t + puffer.duration > zu - self.BLENDE:
                neu = puffer.copy_deep()                    # das Original gehört auch anderen und lässt sich nicht ändern
                neu.fill(0, self.geblendet(puffer.extract_dup(0, puffer.get_size()), t, auf, zu))
                neu.pts = t - weg
                stand["selbst"] = True
                pad.push(neu)
                stand["selbst"] = False
                return Gst.PadProbeReturn.DROP
        if weg:
            puffer.pts = t - weg
        return Gst.PadProbeReturn.OK

    def geblendet(self, daten, t, auf, zu):
        """Ton in BLENDFORM ab der Zeit t: ab auf weich herein, bis zu weich hinaus."""
        werte = array.array("f", daten)
        for i in range(0, len(werte), 2):
            z, g = t + i // 2 * Gst.SECOND // 48000, 1.0
            if auf is not None:
                g = min(g, (z - auf) / self.BLENDE)
            if zu is not None:
                g = max(0.0, min(g, (zu - z) / self.BLENDE))
            werte[i] *= g
            werte[i + 1] *= g
        return werte.tobytes()

    def pause(self):
        """Anhalten oder fortsetzen. Der Zeitpunkt liegt etwas voraus: Ton kommt in Stücken an, die schon unterwegs sind."""
        if not self.laeuft or getattr(self, "stoppt", False):
            return
        weiter = bool(self.pausen) and self.pausen[-1][1] is None
        while True:
            t = self.laufzeit() + self.VORLAUF
            if self.pausen:                                 # zweimal schnell hintereinander gedrückt: nie vor dem letzten Zeitpunkt
                t = max(t, (self.pausen[-1][1] or self.pausen[-1][0]) + self.BLENDE)
            if weiter:
                self.pausen[-1][1] = t
            else:
                self.pausen.append([t + self.BLENDE, None])
            if self.laufzeit() < t:
                break
            if weiter:                                      # der Rechner war so beschäftigt, dass der Ton schon weiter ist: noch einmal
                self.pausen[-1][1] = None
            else:
                self.pausen.pop()
        melde("weiter" if weiter else "pause")

    def genug(self):
        """Nach der gewünschten Zeit beenden; Pausen zählen nicht mit."""
        jetzt = self.laufzeit()
        if jetzt - sum((bis or jetzt) - ab for ab, bis in self.pausen) >= self.hoechstens * Gst.SECOND:
            self.stopp()
        return not getattr(self, "stoppt", False)

    def ohne_pausen(self, basis):
        """Zeiger und Klicks auf die Zeit der Aufnahme bringen: Pausen fallen weg, vom Zeiger zählt der Stand an ihrem Ende."""
        def neu(t):
            """(Zeit ohne Pausen, war gerade Pause)"""
            weg = 0
            for ab, bis in self.pausen:
                ab, bis = ab // 1000 + basis, bis // 1000 + basis if bis else float("inf")
                if t < ab:
                    break
                if t < bis:
                    return ab - weg, True
                weg += bis - ab
            return t - weg, False
        for name, stelle in (("zeiger.txt", 1), ("klicks.txt", 0), ("marken.txt", 0)):
            datei, aus = self.ordner / name, []
            if not datei.exists():
                continue
            for z in datei.read_text().splitlines():
                w = z.split()
                try:
                    t, still = neu(int(w[stelle]))
                except (IndexError, ValueError):
                    continue
                if not (still and name == "klicks.txt"):             # in der Pause geklickt
                    w[stelle] = str(t)
                    aus.append(" ".join(w))
            datei.write_text("".join(z + "\n" for z in aus))

    def schluesselbild(self):
        """Jede Sekunde eines verlangen: der Abstand der Encoder zählt Bilder, und bei ruhigem Bildschirm kommen nur zwei je Sekunde."""
        for name in ("enc", "enckamera"):
            if not getattr(self, "stoppt", False) and (enc := self.pipeline.get_by_name(name)):
                enc.send_event(GstVideo.video_event_new_upstream_force_key_unit(Gst.CLOCK_TIME_NONE, False, 0))
        return not getattr(self, "stoppt", False)

    def platz(self):
        if umgebung.frei(self.ordner) < umgebung.MIN_FREI:
            self.fehler = tr("Der Speicherplatz ist fast voll. Die Aufnahme wurde beendet und gesichert.")
            self.stopp()
            return False
        return True

    def stopp(self):
        if self.pipeline and self.laeuft and not getattr(self, "stoppt", False):
            self.stoppt = True
            self.pipeline.send_event(Gst.Event.new_eos())
            GLib.timeout_add_seconds(8, self.ende, self.fehler)
        elif not self.laeuft:
            self.ende(self.fehler or tr("Es kam noch kein Bild an."))
        return False

    def ende(self, fehler=None):
        if getattr(self, "fertig", False):
            return False
        self.fertig = True
        try:
            self.abschliessen(fehler)
        finally:                            # was auch schiefgeht, der Prozess bleibt nicht übrig
            self.schleife.quit()
        return False

    def abschliessen(self, fehler):
        basis = 0
        if self.pipeline:
            basis = self.basis = self.pipeline.get_base_time() // 1000
            caps = self.pipeline.get_by_name("bildschirm").get_static_pad("src").get_current_caps()
            if caps:
                self.groesse = (caps.get_structure(0).get_value("width"), caps.get_structure(0).get_value("height"))
            self.pipeline.set_state(Gst.State.NULL)
        try:
            if self.fenster:
                self.bus.call_sync(PORTAL, self.sitzung, "org.freedesktop.portal.Session", "Close", None, None, 0, 5000, None)
            else:
                self.ruf(self.sitzung, SC + ".Session", "Stop")
        except (GLib.Error, AttributeError):
            pass                            # über das Freigabe-Symbol beendet
        if self.laeuft:
            if self.pausen:
                self.ohne_pausen(basis)
            if self.fenster:
                self.schneide_zu()
            (self.ordner / "aufnahme.json").write_text(json.dumps({
                "basis": basis, "breite": self.groesse[0], "hoehe": self.groesse[1], "kamera": bool(self.kamera),
                "ton": self.ton, "mikrofon": self.mikrofon, "beginn": self.beginn}))
        melde("fertig" if self.laeuft else "fehler", fehler=fehler or self.fehler)


def waerme_mikrofon():
    """Das Mikrofon knackt beim Einschalten rund eine Sekunde lang laut. Darum läuft es schon beim Countdown (nichts wird behalten)."""
    p = Gst.parse_launch("pulsesrc device=@DEFAULT_SOURCE@ client-name=LiFlow ! fakesink sync=false")
    p.set_state(Gst.State.PLAYING)
    return p


def standbild(flaeche, dann):
    """Ein einzelnes Bild des Bildschirms als Hintergrund der Bereichsauswahl: dann(breite, hoehe, zeile, bgrx) oder dann(None)."""
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    ruf = lambda pfad, teil, methode, werte=None: bus.call_sync(SC, pfad, SC + teil, methode, werte, None, 0, 5000, None)
    stand = {"fertig": False, "pipeline": None}

    def ende(*werte):
        if stand["fertig"]:
            return False
        stand["fertig"] = True
        if stand["pipeline"]:
            stand["pipeline"].set_state(Gst.State.NULL)
        try:
            ruf(sitzung, ".Session", "Stop")
        except GLib.Error:
            pass
        dann(*(werte or (None,)))
        return False

    def los(*a):
        p = stand["pipeline"] = Gst.parse_launch(f"pipewiresrc path={a[5].unpack()[0]} {FEST} num-buffers=1 ! videoconvert ! "
                                                 "video/x-raw,format=BGRx ! appsink name=s sync=false emit-signals=true")

        def bild(senke):
            probe = senke.emit("pull-sample")
            s, puffer = probe.get_caps().get_structure(0), probe.get_buffer()
            h = s.get_value("height")
            GLib.idle_add(ende, s.get_value("width"), h, puffer.get_size() // h, puffer.extract_dup(0, puffer.get_size()))
            return Gst.FlowReturn.OK
        p.get_by_name("s").connect("new-sample", bild)
        p.set_state(Gst.State.PLAYING)
    try:
        sitzung = ruf("/org/gnome/Mutter/ScreenCast", "", "CreateSession", GLib.Variant("(a{sv})", ({},))).unpack()[0]
        strom = ruf(sitzung, ".Session", "RecordArea", GLib.Variant("(iiiia{sv})", (*flaeche, {}))).unpack()[0]
        bus.signal_subscribe(SC, SC + ".Stream", "PipeWireStreamAdded", strom, None, 0, los)
        ruf(sitzung, ".Session", "Start")
        GLib.timeout_add(2500, ende)
    except GLib.Error:
        dann(None)


def starte_prozess(ordner, ton, mikrofon, kamera, bereich=None, fenster=False, hoechstens=0):
    """Von der App aus: Aufnahmeprozess mit passender Umgebung starten."""
    import subprocess
    Path(ordner).mkdir(parents=True, exist_ok=True)
    env = umgebung.mit_treiber()
    env["LD_PRELOAD"] = str(umgebung.ZUSATZ)
    env["LIFLOW_ZEIGER"] = str(Path(ordner) / "zeiger.txt")
    env["PYTHONPATH"] = str(umgebung.HIER.parent)
    arg = [sys.executable, "-P", "-m", "liflow.aufnahme", str(ordner)]
    arg += ["--ton"] * bool(ton) + ["--mikrofon"] * bool(mikrofon) + (["--kamera", kamera] if kamera else [])
    arg += ["--bereich=" + ",".join(map(str, bereich))] if bereich else ["--fenster"] * bool(fenster)
    arg += ["--hoechstens", str(hoechstens)] if hoechstens else []
    return subprocess.Popen(arg, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)


def kameras():
    gefunden = []
    for pfad in sorted(glob.glob("/dev/video*")):
        name = Path("/sys/class/video4linux", os.path.basename(pfad), "name")
        gefunden.append((pfad, name.read_text().strip() if name.exists() else pfad))
    return gefunden


def main():
    p = argparse.ArgumentParser()
    p.add_argument("ordner")
    p.add_argument("--ton", action="store_true")
    p.add_argument("--mikrofon", action="store_true")
    p.add_argument("--kamera")
    p.add_argument("--bereich", type=lambda s: tuple(map(int, s.split(","))))
    p.add_argument("--fenster", action="store_true")
    p.add_argument("--hoechstens", type=float, default=0)
    a = p.parse_args()
    Gst.init(None)
    os.environ.pop("LD_PRELOAD", None)
    auf = Aufnahme(a.ordner, a.ton, a.mikrofon, a.kamera, a.bereich, a.fenster, a.hoechstens)
    for s in (signal.SIGINT, signal.SIGTERM):
        GLib.unix_signal_add(GLib.PRIORITY_HIGH, s, auf.stopp)

    def befehle(*_):                                        # alle Zeilen auf einmal: readline ließe die zweite unbemerkt im Puffer liegen
        zeilen = os.read(sys.stdin.fileno(), 4096).decode().splitlines(True) or [""]
        return all([auf.befehl(z) for z in zeilen])
    GLib.io_add_watch(sys.stdin.fileno(), GLib.PRIORITY_DEFAULT, GLib.IOCondition.IN | GLib.IOCondition.HUP, befehle)
    try:
        auf.start()
    except GLib.Error as e:
        melde("fehler", fehler=e.message)
        return 1
    auf.schleife.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
