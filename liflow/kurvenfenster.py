"""Kurve zwischen zwei Keyframes: Auswahl, Verlauf mit zwei ziehbaren Griffen und ein Punkt, der die Bewegung vormacht."""
import time

from gi.repository import Gdk, Graphene, Gtk

from .i18n import tr, zahl
from . import bewegung
from .bewegung import GRIFFE, KURVEN

WERTE = {"x": tr("Position"), "y": tr("Position"), "groesse": tr("Größe"), "dreh": tr("Drehung"), "deckkraft": tr("Deckkraft"), "zl": tr("Beschnitt links"),
         "zr": tr("Beschnitt rechts"), "zo": tr("Beschnitt oben"), "zu": tr("Beschnitt unten"), "ecken": tr("Eckenrundung"), "s_deck": tr("Schlagschatten: Deckkraft"),
         "s_weich": tr("Schlagschatten: Weichheit"), "s_abstand": tr("Schlagschatten: Abstand"), "saettigung": tr("Sättigung"), "helligkeit": tr("Helligkeit"),
         "kontrast": tr("Kontrast"), "laut": tr("Lautstärke"), "b": tr("Breite"), "h": tr("Höhe"), "strich": tr("Dicke"), "zweite": tr("Ab 2. Zeile"),
         "grunddeck": tr("Deckkraft Hintergrund"), "faktor": tr("Größe"), "radius": tr("Größe"), "dunkel": tr("Abdunkeln"), "farbe": tr("Farbe"),
         "grundfarbe": tr("Hintergrundfarbe"), "linienfarbe": tr("Linienfarbe")}
UNTEN, OBEN = -0.5, 1.5                                     # so weit dürfen die Griffe über Anfang und Ziel hinaus
DAUER, PAUSE = 1.2, 0.4                                     # Sekunden der Vorführung


class Verlauf(Gtk.Widget):
    __gtype_name__ = "LiFlowVerlauf"

    def __init__(self, beginnt, zieht, fertig):
        super().__init__(height_request=104, hexpand=True, tooltip_text=tr("Griffe ziehen für eine benutzerdefinierte Kurve"))
        self.set_overflow(Gtk.Overflow.HIDDEN)
        self.update_property([Gtk.AccessibleProperty.LABEL], [tr("Kurve")])
        self.beginnt, self.zieht, self.fertig = beginnt, zieht, fertig
        self.k, self.griff, self.seit, self.takt_nr = "sanft", None, None, None
        zug = Gtk.GestureDrag()
        zug.connect("drag-begin", self.an)
        zug.connect("drag-update", self.zieh)
        zug.connect("drag-end", self.aus)
        self.add_controller(zug)
        maus = Gtk.EventControllerMotion()
        maus.connect("enter", lambda *_: self.vor())
        self.add_controller(maus)

    def zeige(self, k):
        if k != self.k:
            self.k = k
            self.queue_draw()

    def griffe(self):
        """Lage der Griffe oder None, wenn die Kurve keine hat."""
        return GRIFFE.get(self.k) if isinstance(self.k, str) else self.k

    def ort(self, x, y):
        return 10 + x * (self.get_width() - 20), 8 + (OBEN - y) / (OBEN - UNTEN) * (self.get_height() - 28)

    def wert(self, px, py):
        return max(0.0, min(1.0, (px - 10) / (self.get_width() - 20))), max(UNTEN, min(OBEN, OBEN - (py - 8) / (self.get_height() - 28) * (OBEN - UNTEN)))

    # ---- Griffe ----
    def an(self, _g, x, y):
        g = self.griffe()
        self.griff = None
        if g:
            weit = [((x - a) ** 2 + (y - b) ** 2, i) for i in (0, 2) for a, b in (self.ort(*g[i:i + 2]),)]
            d, i = min(weit)
            if d < 18 ** 2:
                self.griff, self.ab, self.erst = i, (x, y), True

    def zieh(self, _g, dx, dy):
        if self.griff is None or (self.erst and abs(dx) + abs(dy) < 3):
            return
        if self.erst:
            self.erst = False
            self.beginnt()
        k = list(self.griffe())
        k[self.griff:self.griff + 2] = (round(v, 3) for v in self.wert(self.ab[0] + dx, self.ab[1] + dy))
        self.zeige(k)
        self.zieht(k)

    def aus(self, *_):
        if self.griff is not None and not self.erst:
            self.fertig()
            self.vor()
        self.griff = None

    # ---- Vorführung ----
    def vor(self):
        """Den Punkt zweimal laufen lassen, danach ruht die Anzeige wieder."""
        self.seit = time.monotonic()
        if self.takt_nr is None:
            self.takt_nr = self.add_tick_callback(self.takt)

    def takt(self, *_):
        if time.monotonic() - self.seit > 2 * (DAUER + PAUSE):
            self.seit = self.takt_nr = None
        self.queue_draw()
        return self.takt_nr is not None

    def do_snapshot(self, snap):
        b, h = self.get_width(), self.get_height()
        cr = snap.append_cairo(Graphene.Rect().init(0, 0, b, h))
        cr.set_source_rgba(0, 0, 0, 0.3)
        cr.paint()
        cr.set_line_width(1)
        cr.set_source_rgba(1, 1, 1, 0.16)
        for y in (0, 1):
            cr.move_to(*self.ort(0, y))
            cr.line_to(*self.ort(1, y))
        cr.stroke()
        if g := self.griffe():
            cr.set_source_rgba(1, 1, 1, 0.45)
            for ende, i in ((0, 0), (1, 2)):
                cr.move_to(*self.ort(ende, ende))
                cr.line_to(*self.ort(*g[i:i + 2]))
            cr.stroke()
        cr.set_source_rgb(1, 0.84, 0.04)
        cr.set_line_width(2)
        for i in range(101):
            cr.line_to(*self.ort(i / 100, bewegung.kurve(self.k, i / 100)))
        cr.stroke()
        for i in (0, 2) if g else ():
            cr.arc(*self.ort(*g[i:i + 2]), 5.5, 0, 6.3)
            cr.set_source_rgb(1, 1, 1)
            cr.fill()
        p = 1.0 if self.seit is None else min(1.0, (time.monotonic() - self.seit) % (DAUER + PAUSE) / DAUER)
        w = bewegung.kurve(self.k, p)
        cr.set_source_rgba(1, 1, 1, 0.16)                   # Bahn, auf der der Punkt läuft
        cr.rectangle(b * 0.2, h - 11, b * 0.6, 2)
        cr.fill()
        cr.arc(b * (0.2 + 0.6 * w), h - 10, 5, 0, 6.3)
        cr.set_source_rgb(1, 0.84, 0.04)
        cr.fill()


class Kurvenwahl(Gtk.Box):
    """Abschnitt der rechten Leiste; zu sehen, sobald ein Wert zwei Keyframes hat."""

    def __init__(self, editor, eintraege):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8, visible=False)
        self.ed, self.eintraege = editor, eintraege
        self.still, self.gruppen, self.stand = False, [], None
        self.titel = Gtk.Label(xalign=0, hexpand=True)
        self.titel.add_css_class("kopf")
        self.fuer = Gtk.DropDown(tooltip_text=tr("Für welchen Wert die Kurve gilt"))
        self.fuer.connect("notify::selected", lambda *_: self.still or self.gewechselt())
        self.wahl = Gtk.DropDown(model=Gtk.StringList.new(list(KURVEN.values())), tooltip_text=tr("Kurventyp bis zum nächsten Keyframe"))
        self.wahl.connect("notify::selected", lambda *_: self.still or self.gewaehlt(list(KURVEN)[self.wahl.get_selected()]))
        self.verlauf = Verlauf(lambda: (editor.halt(), editor.p.merken()), self.gezogen, editor.geaendert)
        kasten = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=6)
        for w in (self.fuer, self.wahl, self.verlauf):
            kasten.append(w)
        self.klappe = Gtk.Expander(label_widget=self.titel, child=kasten, expanded=editor.kurve_offen)      # zu, damit die Regler zu sehen sind
        self.klappe.connect("notify::expanded", lambda *_: setattr(editor, "kurve_offen", self.klappe.get_expanded()))
        self.append(self.klappe)
        self.folge()

    def ziele(self, namen):
        """{Wertname: [Nummern der Keyframes]}, für die die Kurve gilt."""
        q = self.ed.p.schreibstelle(self.e, self.ed.spieler.t)
        stellen = self.ed.rauten if self.e is self.ed.gewaehlter() else []
        for s in (stellen, []):                             # nur der letzte gewählt: der Abschnitt, in dem die Abspielposition steht
            z = {n: i for n in namen if (i := bewegung.strecke(self.e, n, s, q))}
            if z:
                return z
        return {}

    def namen(self):
        i = self.fuer.get_selected()
        return self.gruppen[i][1] if i < len(self.gruppen) else self.gruppen[0][1]

    def folge(self):
        self.e = next((e for e in self.eintraege if any(len(v) > 1 for v in e.get("kf", {}).values())), None)
        self.set_visible(self.e is not None)
        if not self.e:
            return
        einzeln, ruhig = {}, []                             # zur Wahl steht, was sich bewegt; „Alle Werte“ gilt auch für den Rest
        for n, liste in self.e["kf"].items():
            if len(liste) > 1:
                if any(k["w"] != liste[0]["w"] for k in liste):
                    einzeln.setdefault(WERTE[n], []).append(n)
                else:
                    ruhig.append(n)
        gruppen = [(tr("Alle Werte"), [n for v in einzeln.values() for n in v] + ruhig)] + (sorted(einzeln.items()) if len(einzeln) > 1 else [])
        self.still = True
        if gruppen != self.gruppen:
            alt = self.gruppen and self.gruppen[min(self.fuer.get_selected(), len(self.gruppen) - 1)][0]
            self.gruppen = gruppen
            self.fuer.set_model(Gtk.StringList.new([g[0] for g in gruppen]))
            self.fuer.set_selected(next((i for i, g in enumerate(gruppen) if g[0] in (alt, self.ed.kurve_fuer)), 0))
            self.fuer.set_visible(len(gruppen) > 1)
        z = self.ziele(self.namen())
        n, nummern = next(iter(z.items()))
        a, b = self.e["kf"][n][nummern[0]], self.e["kf"][n][nummern[0] + 1]
        orte = [self.ed.p.stellen(self.e, k["t"]) for k in (a, b)]
        zeiten = [zahl(f"{o[0]:.1f}") for o in orte if o]
        self.titel.set_label(tr("Kurve {value}–{value2} s", value=zeiten[0], value2=zeiten[1]) if len(zeiten) == 2 and len(nummern) == 1 else tr("Kurve"))
        k = bewegung.rein(a["k"])
        self.wahl.set_selected(list(KURVEN).index(k if isinstance(k, str) else "eigen"))
        if self.verlauf.griff is None:
            self.verlauf.zeige(k)
        self.still = False

    def gewechselt(self):
        self.ed.kurve_fuer = self.gruppen[self.fuer.get_selected()][0]
        self.folge()

    def gewaehlt(self, k):
        if k == "eigen":                                    # beginnt mit dem jetzigen Verlauf
            k = list(self.verlauf.griffe() or GRIFFE["sanft"])
        z = self.ziele(self.namen())
        if all(bewegung.rein(self.e["kf"][n][i]["k"]) == k for n, nummern in z.items() for i in nummern):
            return                                          # die Liste meldet manche Wahl zweimal
        self.ed.halt()
        self.ed.p.merken()
        bewegung.setze_kurve(self.e, z, k)
        self.ed.geaendert()
        self.verlauf.vor()

    def gezogen(self, k):
        bewegung.setze_kurve(self.e, self.ziele(self.namen()), k)
        self.ed.geaendert(sichern=False)
