"""Liest einzelne Bilder aus der Aufnahme: bild(t) liefert das Bild, das zur Zeit t zu sehen war."""
import threading
import time
from pathlib import Path

import cairo
import gi
gi.require_version("Gdk", "4.0")
gi.require_version("Gst", "1.0")
gi.require_version("GstApp", "1.0")
gi.require_version("GstVideo", "1.0")
from gi.repository import Gdk, Gio, GLib, Gst, GstApp, GstVideo  # noqa: E402,F401

Gst.init(None)
S = Gst.SECOND
# Ab GTK 4.20 rechnet die Grafikkarte die Videofarben um: genauer (Weiß bleibt 255) und schneller als videoconvert
DIREKT = hasattr(Gdk.MemoryFormat, "G8_B8_R8_420")


def andere_spuren(film, spur):
    """Wo in der MP4-Datei die Köpfe aller Spuren außer dieser Bildspur stehen: [Stelle des Wortes „trak“].
    qtdemux springt sonst auf das Schlüsselbild der Spur, bei der es am weitesten zurückliegt, und liest von dort alles."""
    def kaesten(d, a, b):
        while a + 8 <= b:
            d.seek(a)
            kopf = d.read(16)
            n, art = int.from_bytes(kopf[:4]), kopf[4:8]
            innen = 8
            if n == 1:
                n, innen = int.from_bytes(kopf[8:16]), 16
            elif n == 0:
                n = b - a
            if n < innen:
                return
            yield art, a, a + innen, min(b, a + n)
            a += n

    def suche(d, a, b, *weg):
        for art, _anfang, innen, ende in kaesten(d, a, b):
            if art == weg[0]:
                return suche(d, innen, ende, *weg[1:]) if weg[1:] else (innen, ende)
        return None
    try:
        with open(film, "rb") as d:
            moov = suche(d, 0, Path(film).stat().st_size, b"moov")
            if not moov:
                return []
            weg, n = [], 0
            for art, anfang, innen, ende in kaesten(d, *moov):
                if art == b"trak":
                    hdlr = suche(d, innen, ende, b"mdia", b"hdlr")
                    if hdlr:
                        d.seek(hdlr[0] + 8)
                    bild = bool(hdlr) and d.read(4) == b"vide"
                    if not bild or n != spur:
                        weg.append(anfang + 4)
                    n += bild
            return weg if n > spur else []
    except OSError:
        return []


class Leser:
    def __init__(self, film, spur=0, breite=None, klein=""):
        self.breite = breite
        self.weg = andere_spuren(film, spur)
        self.pipeline = Gst.parse_launch(
            f"{'giostreamsrc' if self.weg else 'filesrc'} name=q ! qtdemux name=d d.video_{0 if self.weg else spur} ! queue ! h264parse ! avdec_h264 name=a max-threads=2 ! "
            f"videocrop name=c ! {klein}videoconvert n-threads=2 ! video/x-raw,format={'I420' if DIREKT else 'BGRx'} ! appsink name=s sync=false max-buffers=3")
        q = self.pipeline.get_by_name("q")
        q.set_property(*(("stream", self._nur_eigene(film)) if self.weg else ("location", str(film))))
        self.senke = self.pipeline.get_by_name("s")
        self.pipeline.get_by_name("a").get_static_pad("src").add_probe(Gst.PadProbeType.EVENT_DOWNSTREAM, self._zuschnitt)
        self.jetzt = self.naechstes = None      # (pts, sample)
        self.flaeche = self._textur = self.wandler = None
        self.fuer = [None, None]                # zu welchem Bild Fläche und Textur gehören
        self.ende = False
        self.vorrat = []                        # Abschnitt für zurueck
        self.pipeline.set_state(Gst.State.PAUSED)
        self.pipeline.get_state(5 * S)
        self.pipeline.set_state(Gst.State.PLAYING)

    def _nur_eigene(self, film):
        """Die Datei als Strom, in dem die Köpfe der anderen Spuren „free“ heißen: für qtdemux gibt es sie nicht. Nichts wird kopiert."""
        alles, strom, a = GLib.MappedFile.new(str(film), False).get_bytes(), Gio.MemoryInputStream(), 0
        for w in self.weg:
            strom.add_bytes(GLib.Bytes.new_from_bytes(alles, a, w - a))
            strom.add_bytes(GLib.Bytes.new(b"free"))
            a = w + 4
        strom.add_bytes(GLib.Bytes.new_from_bytes(alles, a, alles.get_size() - a))
        return strom

    def _zuschnitt(self, _pad, info):
        """avdec_h264 lässt einen Zuschnitt links (Fensteraufnahmen) stehen; der Rest kommt hier weg."""
        ereignis = info.get_event()
        if ereignis.type == Gst.EventType.CAPS:
            ist = ereignis.parse_caps().get_structure(0).get_value("width")
            if self.breite:
                self.pipeline.get_by_name("c").set_property("left", max(0, ist - self.breite))
        return Gst.PadProbeReturn.OK

    def _hole(self):
        probe = self.senke.try_pull_sample(2 * S)
        if not probe:
            self.ende = True
            return None
        s = probe.get_segment()                             # bei Filmen mit B-Bildern beginnt die Zählung in der Datei nicht bei null
        return (probe.get_buffer().pts - s.start + s.time) / S, probe

    def springe(self, t):
        self.jetzt = self.naechstes = None
        self.ende = False
        self.pipeline.seek_simple(Gst.Format.TIME, Gst.SeekFlags.FLUSH | Gst.SeekFlags.KEY_UNIT | Gst.SeekFlags.SNAP_BEFORE,
                                  int(max(0, t) * S))

    def zurueck(self, t):
        """Wie ruecke, für fallende Zeiten im Export: dekodiert einen Abschnitt am Stück und geht ihn dann rückwärts durch."""
        v = self.vorrat
        if not v or not v[0][0] - 0.0005 <= t <= v[-1][0] + 0.1:
            v.clear()                                       # erst Platz schaffen
            self.springe(t)
            platz = None
            while (b := self._hole()) and (not v or b[0] <= t + 0.0005):
                v.append(b)
                platz = platz or max(2, 500_000_000 // b[1].get_buffer().get_size())
                if len(v) > platz:                          # sehr große Bilder: lieber öfter lesen als den Speicher füllen
                    del v[0]
        if v:
            while len(v) > 1 and v[-1][0] > t + 0.0005:
                v.pop()
            self.jetzt, self.naechstes = v[-1], None

    def bild(self, t, rueck=False):
        """cairo-Fläche zur Zeit t; rueck: die Zeiten fallen."""
        (self.zurueck if rueck else self.ruecke)(t)
        if self.jetzt and self.fuer[0] is not self.jetzt:
            self.flaeche, self.fuer[0] = self._flaeche(self.jetzt[1]), self.jetzt
        return self.flaeche

    def textur(self, t, rueck=False):
        """Dasselbe für die Grafikkarte."""
        (self.zurueck if rueck else self.ruecke)(t)
        if self.jetzt and self.fuer[1] is not self.jetzt:
            self._textur = (self._textur_yuv if DIREKT else self._textur_rgb)(self.jetzt[1])
            self.fuer[1] = self.jetzt
        return self._textur

    def ruecke(self, t):
        if t > 1.2 if not self.jetzt else (t < self.jetzt[0] - 0.0005 or t > (self.naechstes or self.jetzt)[0] + 1.2):
            self.springe(t)
        if not self.jetzt:
            self.jetzt = self._hole()
            self.naechstes = self._hole()
        while self.naechstes and self.naechstes[0] <= t + 0.0005:
            self.jetzt, self.naechstes = self.naechstes, self._hole()

    @staticmethod
    def _textur_rgb(probe):
        s, puffer = probe.get_caps().get_structure(0), probe.get_buffer()
        b, h = s.get_value("width"), s.get_value("height")
        daten = puffer.extract_dup(0, puffer.get_size())
        return Gdk.MemoryTexture.new(b, h, Gdk.MemoryFormat.B8G8R8X8, GLib.Bytes.new(daten), len(daten) // h)

    @staticmethod
    def _textur_yuv(probe):
        i, puffer = GstVideo.VideoInfo.new_from_caps(probe.get_caps()), probe.get_buffer()
        farben = Gdk.CicpParams()
        farben.set_color_primaries(1)
        farben.set_transfer_function(13)                # sRGB wie der Bildschirm, damit sich die Helligkeit nicht verschiebt
        farben.set_matrix_coefficients(6 if i.colorimetry.matrix == GstVideo.VideoColorMatrix.BT601 else 1)
        farben.set_range(Gdk.CicpRange.FULL if int(i.colorimetry.range) == 1 else Gdk.CicpRange.NARROW)
        b = Gdk.MemoryTextureBuilder()
        b.set_width(i.width)
        b.set_height(i.height)
        b.set_format(Gdk.MemoryFormat.G8_B8_R8_420)
        b.set_color_state(farben.build_color_state())
        b.set_bytes(GLib.Bytes.new(puffer.extract_dup(0, puffer.get_size())))
        for k in range(3):
            b.set_offset(k, i.offset[k])
            b.set_stride_for_plane(k, i.stride[k])
        return b.build()

    def _flaeche(self, probe):
        if DIREKT:                                      # nur zum Verpixeln nötig, deshalb erst bei Bedarf umrechnen
            if not self.wandler:
                self.wandler = Gst.parse_launch("appsrc name=q format=time ! videoconvert n-threads=2 ! video/x-raw,format=BGRx ! "
                                                "appsink name=s sync=false")
                self.wandler.set_state(Gst.State.PLAYING)
            self.wandler.get_by_name("q").push_sample(probe)
            probe = self.wandler.get_by_name("s").try_pull_sample(2 * S)
        s, puffer = probe.get_caps().get_structure(0), probe.get_buffer()
        b, h = s.get_value("width"), s.get_value("height")
        daten = bytearray(puffer.extract_dup(0, puffer.get_size()))
        return cairo.ImageSurface.create_for_data(daten, cairo.FORMAT_RGB24, b, h, len(daten) // h)

    def zu(self):
        self.pipeline.set_state(Gst.State.NULL)
        if self.wandler:
            self.wandler.set_state(Gst.State.NULL)


class Ruecklauf(threading.Thread):
    """Bilder für die Wiedergabe rückwärts. Liest im Hintergrund Abschnitt für Abschnitt vorwärts und merkt sich die Bilder verkleinert;
    der Hauptablauf wartet nie auf den Dekoder."""
    KLEIN = "videoscale ! video/x-raw,pixel-aspect-ratio=1/1,width=[16,1280],height=[16,1280] ! "

    def __init__(self, film, spur, breite, t, tempo):
        super().__init__(daemon=True)
        self.was = film, spur, breite
        self.t, self.tempo = t, tempo                       # gesuchte Stelle und Quellsekunden je Sekunde
        self.bilder = []                                    # [(pts, probe)] nach Zeit geordnet; wird nur als Ganzes ersetzt
        self.aus = False
        self.leser = self.gezeigt = self.fertig = None
        self.start()

    def run(self):
        self.leser = leser = Leser(*self.was, self.KLEIN)
        unten, dauer = self.t + 0.05, 0.0                   # bis hier hinunter ist gelesen; so lange brauchte der letzte Abschnitt
        while not self.aus:
            if unten > self.t + 0.05:                       # nicht nachgekommen: auslassen und so weit vorgreifen, wie das Lesen dauert
                unten = self.t - self.tempo * dauer
            if unten <= 0 or unten < self.t - max(0.7, self.tempo * 0.7):
                time.sleep(0.01)
                continue
            beginn, frist = time.monotonic(), None
            leser.springe(max(0.0, unten - 0.02))
            neu, grob = [], self.tempo >= 4                 # ab 4× reicht ein Bild je Abschnitt
            while not self.aus and (b := leser._hole()) and b[0] < unten:
                if not neu or b[0] - neu[-1][0] > 0.03 * max(1, self.tempo / 2):
                    neu.append(b)
                # Ein Abschnitt darf nicht länger dauern, als er gezeigt wird: lieber hinten Bilder weglassen als zurückfallen
                frist = frist or beginn + 0.8 * (unten - b[0]) / self.tempo
                if grob or time.monotonic() > frist:
                    break
            dauer = min(0.5, time.monotonic() - beginn)
            if not neu:
                unten -= 0.25
                continue
            unten = neu[0][0]
            self.bilder = neu + [b for b in self.bilder if b[0] <= self.t + 0.3 and b[0] > neu[-1][0]]
        leser.zu()

    def bild(self, t):
        """(pts, probe) zur Zeit t oder das nächstliegende, das schon da ist."""
        self.t = t
        alle = self.bilder
        return next((b for b in reversed(alle) if b[0] <= t + 0.0005), alle[0] if alle else None)

    def textur(self, t):
        b = self.bild(t)
        if b and b is not self.gezeigt:
            self.gezeigt, self.fertig = b, (Leser._textur_yuv if DIREKT else Leser._textur_rgb)(b[1])
        return self.fertig
