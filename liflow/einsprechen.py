"""Nachträglich einsprechen: Das Mikrofon läuft mit, während der Film stumm abgespielt wird."""
import time

from gi.repository import GLib, Gst
from .i18n import tr

QUELLE = "pulsesrc device=@DEFAULT_SOURCE@ client-name=LiFlow provide-clock=false"


class Einsprechen:
    """Zählt herunter, startet dann den Film und ruft am Ende fertig(datei, ab, von, bis, dauer) oder fehler(text) auf.
    Das Mikrofon läuft schon beim Herunterzählen, weil es beim Einschalten knackt; dieser Anfang steht mit in der Datei, der Clip lässt ihn weg."""

    def __init__(self, editor, zeige, fertig, fehler):
        self.ed, self.zeige, self.fertig, self.fehler = editor, zeige, fertig, fehler
        ordner = editor.p.ordner / "medien"
        ordner.mkdir(exist_ok=True)
        n = 1
        while (ordner / f"Sprecher {n}.wav").exists():
            n += 1
        self.datei = ordner / f"Sprecher {n}.wav"
        self.erstes = self.start = None                     # erstes Tonstück und Filmbeginn, beide in Laufzeit der Aufnahme
        self.zu_ende = False
        self.pipeline = Gst.parse_launch(f"{QUELLE} name=q ! queue ! audioconvert ! audioresample ! audio/x-raw,format=S16LE,rate=48000,channels=1 ! "
                                         "wavenc ! filesink name=z")
        self.pipeline.get_by_name("z").set_property("location", str(self.datei))
        self.pipeline.use_clock(Gst.SystemClock.obtain())   # dieselbe Uhr wie time.monotonic
        self.pipeline.get_by_name("q").get_static_pad("src").add_probe(Gst.PadProbeType.BUFFER, self._stueck)
        self.bus = self.pipeline.get_bus()
        self.pipeline.set_state(Gst.State.PLAYING)
        self.rest = 3
        self._zaehle()

    def _stueck(self, _pad, info):
        self.erstes = info.get_buffer().pts / Gst.SECOND
        return Gst.PadProbeReturn.REMOVE

    def _zaehle(self):
        if self.zu_ende:
            return False
        if m := self.bus.pop_filtered(Gst.MessageType.ERROR):
            self._weg()
            self.fehler(tr("Das Mikrofon ist nicht verfügbar: {message}", message=m.parse_error()[0].message))
            return False
        if self.rest:
            self.zeige(self.rest)
            self.rest -= 1
            GLib.timeout_add(1000, self._zaehle)
            return False
        self.zeige(0)
        s = self.ed.spieler
        self.ed.spielen(stumm=True)
        self.ab = s.t
        self.start = s.null + s.t - self.pipeline.get_base_time() / Gst.SECOND
        return False

    def ende(self):
        """Beenden; während des Herunterzählens ohne Clip."""
        if self.zu_ende:
            return
        if self.start is None or self.erstes is None:
            self._weg()
            if self.start is not None:
                self.fehler(tr("Vom Mikrofon kam kein Audio."))
            else:
                self.zeige(None)
            return
        self.zu_ende = True
        jetzt = time.monotonic() - self.pipeline.get_base_time() / Gst.SECOND
        self.pipeline.send_event(Gst.Event.new_eos())
        self.bus.timed_pop_filtered(2 * Gst.SECOND, Gst.MessageType.EOS | Gst.MessageType.ERROR)
        self.pipeline.set_state(Gst.State.NULL)
        self.zeige(None)
        dauer = max(0, self.datei.stat().st_size - 44) / 96000
        von = max(0.0, self.start - self.erstes)
        bis = min(dauer, jetzt - self.erstes)
        if bis - von < 0.3:
            self.datei.unlink(missing_ok=True)
            return
        self.fertig(self.datei.name, self.ab, von, bis, dauer)

    def _weg(self):
        self.zu_ende = True
        self.pipeline.set_state(Gst.State.NULL)
        self.datei.unlink(missing_ok=True)
        self.zeige(None)
