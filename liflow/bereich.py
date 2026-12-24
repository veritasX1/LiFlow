"""Bereich für die Aufnahme wählen: Standbild des Bildschirms im Vollbild (hinter durchsichtigen Vollbildfenstern
zeigt GNOME nur Schwarz), Rechteck aufziehen, verschieben oder an den Griffen ändern."""
import math

from gi.repository import Gdk, GLib, Gtk

from .i18n import tr
from . import einstellungen

MIN, GRIFF = 64, 14


class Bereich(Gtk.Window):
    """fertig((x, y, b, h)) in Koordinaten der Bildschirmanordnung, sonst abbruch()."""

    def __init__(self, app, monitor, bild, fertig, abbruch):
        super().__init__(application=app, title=tr("Bereich wählen"), decorated=False)
        self.add_css_class("bereich")
        self.fertig, self.abbruch, self.vorbei, self.zahl = fertig, abbruch, False, None
        g = monitor.get_geometry()
        self.rahmen = (g.x, g.y, g.width, g.height)
        alt = einstellungen.WERTE["bereich"]
        if alt and alt[0] >= g.x and alt[1] >= g.y and alt[0] + alt[2] <= g.x + g.width and alt[1] + alt[3] <= g.y + g.height:
            self.r = [alt[0] - g.x, alt[1] - g.y, alt[2], alt[3]]
        else:
            self.r = [g.width * 0.2, g.height * 0.2, g.width * 0.6, g.height * 0.6]
        self.flaeche = Gtk.DrawingArea(hexpand=True, vexpand=True)
        self.flaeche.set_draw_func(self.male)
        self.leiste = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER, valign=Gtk.Align.END, margin_bottom=28)
        self.leiste.add_css_class("bereichsleiste")
        for text, klasse, tat in ((tr("Abbrechen"), None, self.zu), (tr("Aufnehmen"), "destructive-action", self.weiter)):
            k = Gtk.Button(label=text)
            k.add_css_class("pill")
            if klasse:
                k.add_css_class(klasse)
            k.connect("clicked", lambda _k, t=tat: t())
            self.leiste.append(k)
        ueber = Gtk.Overlay(child=Gtk.Picture(paintable=bild, content_fit=Gtk.ContentFit.FILL))
        ueber.add_overlay(self.flaeche)
        ueber.add_overlay(self.leiste)
        self.set_child(ueber)
        zug = Gtk.GestureDrag()
        zug.connect("drag-begin", self.zug_an)
        zug.connect("drag-update", self.zug)
        self.flaeche.add_controller(zug)
        maus = Gtk.EventControllerMotion()
        maus.connect("motion", lambda _m, x, y: self.flaeche.set_cursor(Gdk.Cursor.new_from_name(self.zeigerform(self.griff(x, y)))))
        self.flaeche.add_controller(maus)
        tasten = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)     # vor den Knöpfen
        tasten.connect("key-pressed", self.taste)
        self.add_controller(tasten)
        self.connect("close-request", lambda *_: self.zu() or True)
        self.fullscreen_on_monitor(monitor)

    # ---- Ziehen ----
    def griff(self, x, y):
        """(waagerecht, senkrecht) je −1/0/1 für Kante oder Ecke, „innen“ oder None."""
        a, b, w, h = self.r
        if not (a - GRIFF < x < a + w + GRIFF and b - GRIFF < y < b + h + GRIFF):
            return None
        s = (-1 if abs(x - a) < GRIFF else 1 if abs(x - a - w) < GRIFF else 0,
             -1 if abs(y - b) < GRIFF else 1 if abs(y - b - h) < GRIFF else 0)
        return s if any(s) else "innen"

    @staticmethod
    def zeigerform(g):
        return {None: "crosshair", "innen": "move", (-1, -1): "nw-resize", (1, 1): "se-resize", (1, -1): "ne-resize",
                (-1, 1): "sw-resize", (-1, 0): "w-resize", (1, 0): "e-resize", (0, -1): "n-resize", (0, 1): "s-resize"}[g]

    def zug_an(self, _g, x, y):
        self.art, self.alt, self.ab = self.griff(x, y), list(self.r), (x, y)

    def zug(self, _g, dx, dy):
        if self.zahl:
            return
        B, H = self.rahmen[2:]
        x, y, b, h = self.alt
        if self.art == "innen":
            self.r = [min(max(0, x + dx), B - b), min(max(0, y + dy), H - h), b, h]
        else:
            if self.art is None:                    # neu aufziehen
                if max(abs(dx), abs(dy)) < 6:
                    return
                kx, ky = [self.ab[0], self.ab[0] + dx], [self.ab[1], self.ab[1] + dy]
            else:
                kx, ky = [x, x + b], [y, y + h]
                if self.art[0]:
                    kx[self.art[0] > 0] += dx
                if self.art[1]:
                    ky[self.art[1] > 0] += dy
            self.r = [*self.kante(kx, B), *self.kante(ky, H)]
            self.r = [self.r[0], self.r[2], self.r[1], self.r[3]]
        self.flaeche.queue_draw()

    @staticmethod
    def kante(k, grenze):
        a, e = sorted(min(max(0, v), grenze) for v in k)
        a = min(a, grenze - MIN)
        return a, max(MIN, e - a)

    def taste(self, _c, taste, _code, _zustand):
        if taste == Gdk.KEY_Escape:
            self.zu()
        elif taste in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self.weiter()
        else:
            return False
        return True

    # ---- Ablauf ----
    def ergebnis(self):
        """Ganze, gerade Bildschirmpunkte (H.264 braucht gerade Maße)."""
        x, y, b, h = (round(v) for v in self.r)
        return x + self.rahmen[0], y + self.rahmen[1], b & ~1, h & ~1

    def zu(self):
        if not self.vorbei:
            self.vorbei = True
            self.abbruch()                          # erst das nächste Fenster zeigen, sonst verliert LiFlow den Fokus
            self.destroy()

    def weiter(self):
        if self.zahl:
            return
        einstellungen.setze("bereich", list(self.ergebnis()))
        self.get_application().mikrofon_an()
        self.zahl = 3
        self.leiste.set_visible(False)
        self.flaeche.queue_draw()

        def takt():
            if self.vorbei:
                return False
            self.zahl -= 1
            self.flaeche.queue_draw()
            if self.zahl:
                return True
            self.vorbei = True
            self.destroy()
            self.fertig(self.ergebnis())
            return False
        GLib.timeout_add(800, takt)

    def male(self, _w, cr, B, H):
        x, y, b, h = self.r
        cr.set_source_rgba(0, 0, 0, 0.45)
        cr.set_fill_rule(1)
        cr.rectangle(0, 0, B, H)
        cr.rectangle(x, y, b, h)
        cr.fill()
        cr.set_source_rgb(1, 1, 1)
        cr.set_line_width(2)
        cr.rectangle(x - 1, y - 1, b + 2, h + 2)
        cr.stroke()
        cr.select_font_face("Inter")
        if self.zahl:
            cr.set_font_size(150)
            text = str(self.zahl)
            e = cr.text_extents(text)
            cr.move_to(x + b / 2 - e.width / 2 - e.x_bearing, y + h / 2 - e.height / 2 - e.y_bearing)
            cr.text_path(text)
            cr.set_source_rgba(0, 0, 0, 0.6)
            cr.set_line_width(8)
            cr.stroke_preserve()
            cr.set_source_rgb(1, 1, 1)
            cr.fill()
            return
        for px in (x, x + b / 2, x + b):
            for py in (y, y + h / 2, y + h):
                if (px, py) != (x + b / 2, y + h / 2):
                    cr.arc(px, py, 5, 0, 2 * math.pi)
                    cr.fill()
        text = f"{self.ergebnis()[2]} × {self.ergebnis()[3]}"
        cr.set_font_size(13)
        e = cr.text_extents(text)
        tx, ty = x + 12, y + 14
        cr.set_source_rgba(0, 0, 0, 0.6)
        cr.rectangle(tx, ty, e.width + 16, 24)
        cr.fill()
        cr.set_source_rgb(1, 1, 1)
        cr.move_to(tx + 8, ty + 17)
        cr.show_text(text)
