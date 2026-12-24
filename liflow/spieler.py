"""Wiedergabe: gemischter Ton im Hintergrund, Uhr der Zeitachse."""
import array
import json
import mmap
import threading
import time

from gi.repository import GLib, Gst

from . import umgebung
from .ausgabe import _tonblende, mische_ton, tonquelle


class Spieler:
    def __init__(self, projekt, bereit=lambda: None):
        self.p, self.bereit = projekt, bereit
        self.datei = umgebung.cache() / f"mix-{id(self):x}.wav"
        self.laeuft = False
        self.t = 0.0                    # Stelle auf der Zeitachse
        self.tempo = 1                  # beim Spulen 2, 4, 8 oder rückwärts −1, −2, −4, −8, dann ohne Ton
        self.kennung = self.gemischt = None
        self.prozess = self.pipeline = None
        self.hat_ton = False
        self.warten = self.stumm = False
        self.auftrag = 0
        self.mischen()

    def _kennung(self):
        toene = [[c[k] for k in ("art", "ab", "von", "bis", "tempo", "laut")] + [c.get("datei"), c.get("rueck"), c.get("sprache"), c.get("aus_video"), c.get("kf", {}).get("laut"),
                                                                                  _tonblende(self.p, c, self.p.laenge_von(c))] for c in self.p.clips
                 if tonquelle(self.p, c) and not self.p.stumm(c)]
        return json.dumps([toene, self.p.werte["rauschen"], self.p.werte["leiser"] and self.p.werte["leiser_um"], self.p.gesamt])

    def mischen(self):
        """Neu mischen, wenn sich etwas Hörbares geändert hat (kurz gesammelt)."""
        if self._kennung() == self.kennung:
            return
        self.kennung = self._kennung()
        self.auftrag += 1
        GLib.timeout_add(250, self._mische, self.auftrag)

    def _mische(self, nr):
        if nr != self.auftrag:
            return False
        if self.prozess and self.prozess.poll() is None:
            self.prozess.kill()
        kennung = self.kennung
        neu = self.datei.with_suffix(f".{nr}.wav")
        prozess = self.prozess = mische_ton(self.p, neu)

        def warte():
            gut = prozess is not None and prozess.wait() == 0
            GLib.idle_add(self._fertig, nr, kennung, neu, gut)
        threading.Thread(target=warte, daemon=True).start()
        return False

    def _fertig(self, nr, kennung, neu, gut):
        if nr != self.auftrag:
            neu.unlink(missing_ok=True)
            return False
        weiter = self.laeuft or self.warten
        self._ton_aus()
        if gut:
            neu.replace(self.datei)
            self._ton_oeffnen()
        else:
            neu.unlink(missing_ok=True)
        self.hat_ton, self.gemischt = gut, kennung
        if weiter:
            self.warten = False
            self._los()
        self.bereit()
        return False

    def _ton_oeffnen(self):
        with open(self.datei, "rb") as d:
            self.pcm = mmap.mmap(d.fileno(), 0, access=mmap.ACCESS_READ)
        self.pcm_ab = self.pcm.find(b"data") + 8

    def spitzen(self):
        """Lautester Wert (0–1) links und rechts um die Abspielposition; Stille, solange nichts läuft."""
        if not (self.laeuft and self.hat_ton and self.tempo == 1 and not self.stumm):
            return 0.0, 0.0
        ab = self.pcm_ab + int(self.t * 48000) * 4
        werte = array.array("h", self.pcm[ab:ab + 1600 * 4])
        return tuple(max(map(abs, werte[k::2]), default=0) / 32768 for k in (0, 1))

    def _ton_aus(self):
        if self.pipeline:
            self.pipeline.set_state(Gst.State.NULL)
            self.pipeline = None

    def _los(self):
        self._ton_aus()
        if self.hat_ton and self.tempo == 1 and not self.stumm:
            self.pipeline = Gst.parse_launch("filesrc name=q ! wavparse ! audioconvert ! audioresample ! pulsesink client-name=LiFlow")
            self.pipeline.get_by_name("q").set_property("location", str(self.datei))
            self.pipeline.set_state(Gst.State.PAUSED)
            self.pipeline.get_state(Gst.SECOND)
            self.pipeline.seek_simple(Gst.Format.TIME, Gst.SeekFlags.FLUSH | Gst.SeekFlags.ACCURATE, int(self.t * Gst.SECOND))
            self.pipeline.get_state(Gst.SECOND)
            self.pipeline.set_state(Gst.State.PLAYING)
        self.null = time.monotonic() - self.t / self.tempo
        self.laeuft = True

    def start(self, tempo=1, stumm=False):
        self.tempo, self.stumm = tempo, stumm
        if self.t >= self.p.gesamt - 0.05 and tempo > 0:
            self.t = 0.0
        if tempo == 1 and not stumm and self.gemischt != self._kennung():
            self.warten = True          # geht los, sobald der Ton fertig ist
            return
        self._los()

    def halt(self):
        self.warten = self.laeuft = self.stumm = False
        self.tempo = 1
        self._ton_aus()

    def gehe(self, t):
        self.t = max(0.0, min(t, self.p.gesamt))
        if self.laeuft:
            self._los()

    def takt(self):
        """Einmal je Bild aufrufen; stellt t weiter. False, wenn das Ende erreicht ist."""
        if not self.laeuft:
            return True
        t = (time.monotonic() - self.null) * self.tempo
        if self.pipeline:
            gut, ns = self.pipeline.query_position(Gst.Format.TIME)
            if gut and ns >= 0 and abs(ns / Gst.SECOND - t) > 0.04 and ns / Gst.SECOND < self.p.gesamt - 0.1:
                self.null += (t - ns / Gst.SECOND) * 0.5
                t = time.monotonic() - self.null
        self.t = max(0.0, t)
        if self.t >= self.p.gesamt or (t <= 0 and self.tempo < 0):
            self.t = min(self.t, self.p.gesamt)
            self.halt()
            return False
        return True

    def zu(self):
        self.auftrag += 1
        self.halt()
        if self.prozess and self.prozess.poll() is None:
            self.prozess.kill()
        for d in self.datei.parent.glob(self.datei.stem + "*"):
            d.unlink(missing_ok=True)
