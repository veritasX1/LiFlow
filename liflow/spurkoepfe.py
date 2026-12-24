"""Köpfe links an den Spuren: ausblenden, stummschalten, umsortieren (Griff) und Höhe ändern (untere Kante)."""
from gi.repository import Gdk, Gtk

from .i18n import tr
from .ausgabe import tonquelle
from .projekt import BILDER, SPURHOEHE

BREITE = 74
KLEINSTE, GROESSTE = 36, 200


class Spurkoepfe(Gtk.Overlay):
    def __init__(self, editor):
        super().__init__()
        self.ed, self.p, self.z = editor, editor.p, editor.zeitleiste
        self.feld = Gtk.Fixed()
        rollen = Gtk.ScrolledWindow(child=self.feld, vadjustment=editor.rollen.get_vadjustment(), hscrollbar_policy=Gtk.PolicyType.NEVER,
                                    vscrollbar_policy=Gtk.PolicyType.EXTERNAL, width_request=BREITE)
        self.set_child(rollen)
        ecke = Gtk.Box(valign=Gtk.Align.START, height_request=self.z.LINEAL)     # deckt neben dem stehenden Lineal ab
        ecke.add_css_class("spurecke")
        self.add_overlay(ecke)
        self.add_css_class("spurkoepfe")
        self.set_hexpand(False)                         # sonst dehnen die Griffe die ganze Leiste
        self.koepfe = {}
        self.stand = None

    def zeige(self):
        """Nach jeder Änderung; baut nur neu, wenn sich an den Spuren etwas geändert hat."""
        inhalt = [(s["nr"], bool(s.get("aus")), bool(s.get("stumm")), *self.kann(s)) for s in self.p.spuren]
        if inhalt != self.stand:
            self.stand = inhalt
            for k in self.koepfe.values():
                self.feld.remove(k)
            self.koepfe = {}
            for nr, aus, stumm, bild, ton in inhalt:
                self.koepfe[nr] = self.kopf(nr, aus, stumm, bild, ton)
                self.feld.put(self.koepfe[nr], 0, 0)
        for i, s in enumerate(self.p.spuren):
            self.feld.move(self.koepfe[s["nr"]], 0, self.z.spur_y(i))
            self.koepfe[s["nr"]].set_size_request(BREITE, self.p.spurhoehe(s))
        self.feld.set_size_request(BREITE, self.z.hoehe())

    def kann(self, s):
        """(hat etwas zu sehen, hat etwas zu hören)"""
        darauf = [c for c in self.p.clips if c["spur"] == s["nr"]]
        return any(c["art"] in BILDER for c in darauf), any(tonquelle(self.p, c) for c in darauf)

    def kopf(self, nr, aus, stumm, bild, ton):
        kasten = Gtk.Box()
        kasten.add_css_class("spurkopf")

        def knopf(an, zeichen, name, kann, feld):
            k = Gtk.ToggleButton(icon_name=zeichen, active=an, sensitive=kann, tooltip_text=name, valign=Gtk.Align.CENTER)
            k.update_property([Gtk.AccessibleProperty.LABEL], [name])
            k.add_css_class("flat")
            k.connect("toggled", lambda k: self.schalte(nr, feld, k.get_active()))
            kasten.append(k)
        knopf(aus, "view-conceal-symbolic" if aus else "view-reveal-symbolic", tr("Spur einblenden") if aus else tr("Spur ausblenden"), bild, "aus")
        knopf(stumm, "audio-volume-muted-symbolic" if stumm else "audio-volume-high-symbolic", tr("Audio einschalten") if stumm else tr("Audio stummschalten"),
              ton, "stumm")
        griff = Gtk.Image(icon_name="list-drag-handle-symbolic", hexpand=True, tooltip_text=tr("Ziehen: Reihenfolge · untere Kante: Höhe"))
        kasten.append(griff)
        zieh = Gtk.GestureDrag(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        zieh.connect("drag-begin", lambda g, x, y: self.zieh_an(g, nr, x, y))
        zieh.connect("drag-update", lambda _g, _dx, dy: self.zieh(dy))
        zieh.connect("drag-end", lambda *_: self.zieh_aus())
        kasten.add_controller(zieh)
        maus = Gtk.EventControllerMotion()
        maus.connect("motion", lambda _c, x, y: kasten.set_cursor(Gdk.Cursor.new_from_name(
            {"hoehe": "ns-resize", "ort": "grab"}.get(self.griff(nr, x, y), "default"))))
        kasten.add_controller(maus)
        return kasten

    def spur(self, nr):
        return next((s for s in self.p.spuren if s["nr"] == nr), None)

    def schalte(self, nr, feld, an):
        self.ed.halt()
        self.p.merken()
        self.spur(nr)[feld] = an
        self.ed.geaendert()

    # ---- Ziehen ----
    zug = None

    def griff(self, nr, x, y):
        return "hoehe" if y > self.p.spurhoehe(self.spur(nr)) - 7 else "ort" if x > BREITE - 22 else None

    def zieh_an(self, g, nr, x, y):
        art = self.griff(nr, x, y)
        if not art:
            g.set_state(Gtk.EventSequenceState.DENIED)
            self.zug = None
            return
        g.set_state(Gtk.EventSequenceState.CLAIMED)
        i = next(i for i, s in enumerate(self.p.spuren) if s["nr"] == nr)
        self.zug = art, nr, i, self.p.spurhoehe(self.spur(nr)), self.z.spur_y(i) + y
        self.gemerkt = False

    def zieh(self, dy):
        # Die Köpfe wandern beim Ziehen nicht mit, deshalb zählt der Weg seit dem Anfassen
        if not self.zug or (not self.gemerkt and abs(dy) < 3):
            return
        art, nr, i, hoch, oben = self.zug
        if not self.gemerkt:
            self.ed.halt()
            self.p.merken()
            self.gemerkt = True
        if art == "hoehe":
            self.spur(nr)["hoehe"] = round(max(KLEINSTE, min(GROESSTE, hoch + dy)))
            self.ed.geaendert(sichern=False)
        else:
            y = oben + dy
            ziel = sum(y > self.z.spur_y(n) + self.p.spurhoehe(s) / 2 for n, s in enumerate(self.p.spuren))
            self.z.neue_spur = ziel if ziel not in (i, i + 1) else None
            self.z.queue_draw()

    def zieh_aus(self):
        if self.zug and self.gemerkt:
            _art, _nr, i, _hoch, _oben = self.zug
            ziel, self.z.neue_spur = self.z.neue_spur, None
            if ziel is not None:
                s = self.p.spuren.pop(i)
                self.p.spuren.insert(ziel - (ziel > i), s)
            elif self.zug[0] == "ort":
                self.p.zurueck.pop()                    # nichts verschoben: kein Schritt zum Widerrufen
            self.ed.geaendert()
        self.zug = None


assert KLEINSTE <= SPURHOEHE <= GROESSTE
