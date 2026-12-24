"""Leiste zwischen Vorschau und Zeitachse: Anfang, Wiedergabe, Ende, Zeitanzeige, Tonpegel."""
import math

from gi.repository import Gdk, Graphene, Gtk, Pango
from .i18n import tr, zahl


class Pegel(Gtk.Widget):
    """Zwei Balken für links und rechts, −60 bis 0 dB."""
    __gtype_name__ = "LiFlowPegel"
    TON = ((0.0, "#34c759"), (0.72, "#ffd60a"), (0.92, "#ff453a"))

    def __init__(self):
        super().__init__(valign=Gtk.Align.CENTER, tooltip_text=tr("Audiopegel"))
        self.set_size_request(110, 11)
        self.werte = [0.0, 0.0]
        self.faellt = False
        self.farben = []
        for ab, f in self.TON:
            c = Gdk.RGBA()
            c.parse(f)
            self.farben.append((ab, c))
        self.grund = Gdk.RGBA(red=0, green=0, blue=0, alpha=0.55)

    def zeige(self, spitzen):
        neu = [max(1 + 20 * math.log10(s) / 60 if s > 0.001 else 0.0, w - 0.035) for s, w in zip(spitzen, self.werte)]       # fällt weich
        neu = [max(0.0, min(1.0, n)) for n in neu]
        if neu != self.werte:
            self.werte = neu
            self.queue_draw()

    def ausklingen(self):
        """Nach dem Anhalten fällt der Pegel von selbst auf null."""
        if any(self.werte) and not self.faellt:
            self.faellt = True

            def takt(*_):
                self.zeige((0, 0))
                self.faellt = any(self.werte)
                return self.faellt
            self.add_tick_callback(takt)

    def do_snapshot(self, snap):
        b = self.get_width()
        for i, w in enumerate(self.werte):
            y = i * 6
            snap.append_color(self.grund, Graphene.Rect().init(0, y, b, 5))
            for n, (ab, farbe) in enumerate(self.farben):
                bis = min(w, self.farben[n + 1][0] if n + 1 < len(self.farben) else 1.0)
                if bis > ab:
                    snap.append_color(farbe, Graphene.Rect().init(ab * b, y, (bis - ab) * b, 5))


class Uhr(Gtk.Widget):
    """Zeitanzeige mit fester Größe, damit ein neuer Text beim Abspielen nicht jedes Mal das Fenster neu anordnet."""
    __gtype_name__ = "LiFlowUhr"
    BLAU, BLASS = Gdk.RGBA(red=0.44, green=0.69, blue=1, alpha=1), Gdk.RGBA(red=0.44, green=0.69, blue=1, alpha=0.4)

    def __init__(self):
        super().__init__(valign=Gtk.Align.CENTER, margin_start=10)
        self.add_css_class("uhr")
        self.stand = None
        self.gross, self.klein = self.create_pango_layout("00:00:00"), self.create_pango_layout("00")
        for l, n in ((self.gross, 17), (self.klein, 12)):
            f = Pango.FontDescription("Inter Semi-Bold")
            f.set_absolute_size(n * Pango.SCALE)
            l.set_font_description(f)
            a = Pango.AttrList()
            a.insert(Pango.attr_font_features_new("tnum"))
            l.set_attributes(a)
        self.b, self.h = self.gross.get_pixel_size()
        self.kb, self.kh = self.klein.get_pixel_size()

    def do_measure(self, richtung, _fuer):
        n = self.b + self.kb + 6 if richtung == Gtk.Orientation.HORIZONTAL else self.h
        return n, n, -1, -1

    def zeige(self, marke, bild):
        if (marke, bild) != self.stand:
            self.stand = marke, bild
            self.update_property([Gtk.AccessibleProperty.LABEL], [tr("{marke}, Bild {bild}", marke=marke, bild=bild)])
            self.queue_draw()

    def do_snapshot(self, snap):
        marke, bild = self.stand or ("00:00:00", "00")
        n = next((i for i, z in enumerate(marke) if z not in "0:"), len(marke) - 1)        # führende Nullen blass wie in der Vorlage
        self.gross.set_text(marke, -1)
        self.klein.set_text(bild, -1)
        x = self.gross.index_to_pos(n).x / Pango.SCALE
        for farbe, a, e in ((self.BLASS, 0, x), (self.BLAU, x, self.b)):
            snap.push_clip(Graphene.Rect().init(a, 0, e - a, self.h))
            snap.append_layout(self.gross, farbe)
            snap.pop()
        snap.translate(Graphene.Point().init(self.b + 6, (self.h - self.kh) * 0.7))
        snap.append_layout(self.klein, self.BLAU)


def zeitmarke(t, fps):
    """(Stunden:Minuten:Sekunden, Bildnummer in der Sekunde)."""
    bild = int(t * fps + 0.01)
    s = bild // fps
    return f"{s // 3600:02d}:{s // 60 % 60:02d}:{s % 60:02d}", f"{bild % fps:02d}"


class Abspielleiste(Gtk.CenterBox):
    def __init__(self, editor):
        super().__init__()
        self.ed, self.an = editor, None
        self.add_css_class("leiste")

        def knopf(bild, hilfe, tat):
            k = Gtk.Button(icon_name=bild, tooltip_text=hilfe)
            k.add_css_class("flat")
            k.connect("clicked", lambda *_: tat())
            return k
        mitte = Gtk.Box(spacing=4)
        self.spiel = knopf("media-playback-start-symbolic", tr("Abspielen (Leertaste)"), editor.spielen)
        self.uhr = Uhr()
        self.aufnahme = knopf("media-record-symbolic", tr("Neue Aufnahme (Umschalt+Strg+R)"), lambda: editor.get_application().zeige_start(editor))
        self.aufnahme.add_css_class("aufnahme")
        for w in (knopf("media-skip-backward-symbolic", tr("Zum Anfang der Zeitleiste (Pos1)"), lambda: editor.gehe(0)),
                  knopf("media-skip-forward-symbolic", tr("Zum Ende der Zeitleiste (Ende)"), lambda: editor.gehe(editor.p.gesamt)),
                  self.spiel, self.aufnahme, self.uhr):
            mitte.append(w)
        self.set_center_widget(mitte)
        self.pegel = Pegel()
        self.set_end_widget(self.pegel)

    def zeige(self, t, an):
        if an != self.an:
            self.an = an
            self.spiel.set_icon_name("media-playback-pause-symbolic" if an else "media-playback-start-symbolic")
        self.uhr.zeige(*zeitmarke(t, self.ed.p.werte["fps"]))


def dauer(t):
    """25,4 s · 3 Min. 52 s · 1 Std. 5 Min."""
    if t < 59.95:
        return zahl(f"{t:.1f} s")
    s = round(t)
    return tr("{value} Min. {value2} s", value=s // 60, value2=s % 60) if s < 3600 else tr("{value} Std. {value2} Min.", value=s // 3600, value2=s // 60 % 60)
