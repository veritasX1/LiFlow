"""Zeitachse: Lineal, Effekte der Aufnahme, darunter die Spuren mit ihren Clips. Die oberste Spur liegt im Bild vorn."""
import math
import threading

import cairo
from gi.repository import Gdk, GLib, Graphene, Gtk

from .i18n import tr, zahl
from .ausgabe import tonquelle, wellenform
from . import bewegung, einstellungen
from .bild import GEZEICHNET, farbe, kasten, rundeck
from .miniaturen import Miniaturen
from .projekt import BILDER, FORMEN, STRICHE, WEIT, endlos, wert

LINEAL, EFFEKT, TITEL, ABSTAND, RAND = 26, 26, 20, 9, 16
NAH = 8                                     # so nah rasten Kanten ein (Bildpunkte)
FARBEN = {"zoom": (0.95, 0.62, 0.04), "fokus": (0.20, 0.68, 0.35), "pixel": (0.90, 0.30, 0.35),
          "film": (0.27, 0.56, 0.94), "kamera": (0.96, 0.50, 0.05), "ton": (0.56, 0.57, 0.62), "mikrofon": (0.56, 0.57, 0.62),
          "text": (0.56, 0.57, 0.62), "hinweis": (0.56, 0.57, 0.62), "video": (0.96, 0.50, 0.05), "bild": (0.75, 0.10, 0.85), "folge": (0.75, 0.10, 0.85),
          "musik": (0.56, 0.57, 0.62)}
CLIPFARBEN = ((tr("Blau"), "#458ff0"), (tr("Violett"), "#bf1ad9"), (tr("Rosa"), "#f0508c"), (tr("Rot"), "#e5484d"), (tr("Orange"), "#f5800d"),
              (tr("Gelb"), "#f2c811"), (tr("Grün"), "#3fc62b"), (tr("Grau"), "#8f919e"))
GELB = (1.0, 0.92, 0.0)
NAMEN = {"zoom": tr("Zoom"), "fokus": tr("Callout"), "pixel": tr("Verpixeln"), "film": tr("Bildschirmaufnahme"), "kamera": tr("Kamera"), "ton": tr("Computeraudio"),
         "mikrofon": tr("Mikrofon"), "text": tr("Text"), "hinweis": tr("Anmerkung"), "video": tr("Video"), "bild": tr("Bild"), "folge": tr("Animation"), "musik": tr("Musik")}


def clipfarbe(c):
    return farbe(c["marke"])[:3] if c.get("marke") else FARBEN[c["art"]]


class Abspielstrich(Gtk.Widget):
    __gtype_name__ = "LiFlowAbspielstrich"
    ROT = Gdk.RGBA(red=1, green=0.27, blue=0.23, alpha=1)

    def __init__(self, zeitleiste):
        super().__init__(can_target=False)
        self.z = zeitleiste

    def do_snapshot(self, snap):
        x, oben = self.z.x(self.z.ed.spieler.t), self.z.oben()
        snap.append_color(self.ROT, Graphene.Rect().init(x - 0.75, oben + 12, 1.5, self.get_height() - oben - 12))
        cr = snap.append_cairo(Graphene.Rect().init(x - 7, oben + 4, 14, 15))
        cr.set_source_rgb(1, 0.27, 0.23)
        cr.translate(x, oben)
        for px, py in ((-6, 5), (6, 5), (6, 11), (0, 18), (-6, 11)):
            cr.line_to(px, py)
        cr.close_path()
        cr.fill()


class Zeitleiste(Gtk.DrawingArea):
    LINEAL = LINEAL

    def __init__(self, editor):
        super().__init__()
        self.kopf = Abspielstrich(self)                     # getrennt: beim Abspielen wird nur er neu gezeichnet
        self.gezeichnet = None                              # (wofür, Textur) des sichtbaren Teils
        self.ed, self.p = editor, editor.p
        self.pps = 0                                    # Punkte je Sekunde, 0 = alles einpassen
        self.wellen, self.gefragt = {}, set()          # (Datei, Tonspur) → Messwerte
        self.bilder = Miniaturen(self.queue_draw)
        self.neue_spur = None                           # Einfügestelle beim Ziehen zwischen zwei Spuren
        self.zug = None
        zieh = Gtk.GestureDrag()
        zieh.connect("drag-begin", self.zieh_an)
        zieh.connect("drag-update", self.zieh)
        zieh.connect("drag-end", self.zieh_aus)
        self.add_controller(zieh)
        rechts = Gtk.GestureClick(button=3)
        rechts.connect("pressed", self.kontextmenue)
        self.add_controller(rechts)
        self.lasso = None                               # aufgezogener Rahmen (x, y, x2, y2)
        maus = Gtk.EventControllerMotion()
        maus.connect("motion", lambda _c, x, y: self.set_cursor(Gdk.Cursor.new_from_name(
            "ew-resize" if (self.treffer(x, y)[0] or "").endswith(("links", "rechts")) else "default")))
        self.add_controller(maus)

    def neue_pfade(self):
        self.bilder.zu()
        self.bilder = Miniaturen(self.queue_draw)
        self.wellen, self.gefragt = {}, set()

    def welle(self, c):
        """Messwerte zum Ton des Clips; beim ersten Mal im Hintergrund berechnet."""
        q = tonquelle(self.p, c)
        if q and q not in self.gefragt:
            self.gefragt.add(q)

            def arbeit():
                w = wellenform(*q)
                GLib.idle_add(lambda: (self.wellen.update({q: w}), self.queue_draw()) and False)
            threading.Thread(target=arbeit, daemon=True).start()
        return self.wellen.get(q)

    # ---- Maße ----
    def masse(self, breite):
        """Breite des sichtbaren Bereichs → Maßstab und Größe setzen."""
        self.sichtbar = breite
        pps = self.massstab()
        self.set_content_width(int(self.p.gesamt * pps + 2 * RAND) if self.pps else 0)
        self.set_content_height(self.hoehe())

    def einpassen(self):
        return max(1.0, (getattr(self, "sichtbar", 800) - 2 * RAND) / max(0.5, self.p.gesamt or 10))

    def massstab(self):
        if self.zug and self.gemerkt:                   # beim Ziehen fest, sonst rutscht der Clip unter dem Zeiger weg
            return self.fest
        return max(self.pps, self.einpassen())

    def x(self, t):
        return RAND + t * self.massstab()

    def t(self, x):
        return max(0.0, min(self.p.gesamt, (x - RAND) / self.massstab()))

    def zeilen(self):
        """Effektnummer → Zeile, ohne Überlappung."""
        ende, zeile = [], {}
        for e in sorted(self.p.effekte, key=lambda e: e["von"]):
            i = next((i for i, b in enumerate(ende) if e["von"] >= b - 1e-6), len(ende))
            ende[i:i + 1] = [e["bis"]]
            zeile[e["nr"]] = i
        return zeile

    def spur_y(self, i):
        """Oberkante der Spur i."""
        return LINEAL + max(self.zeilen().values(), default=-1) * EFFEKT + EFFEKT + 4 + \
            sum(self.p.spurhoehe(s) + ABSTAND for s in self.p.spuren[:i])

    def hoehe(self):
        return self.spur_y(len(self.p.spuren)) + 28         # unten Platz zum Ablegen auf einer neuen Spur

    def effektkaesten(self):
        """[(Effekt, x, y, b)]"""
        zeile = self.zeilen()
        return [(e, self.x(a), LINEAL + zeile[e["nr"]] * EFFEKT, self.x(b) - self.x(a))
                for e in self.p.effekte for _c, a, b in self.p.abschnitte(e["von"], e["bis"])]

    def clipkaesten(self):
        """[(Clip, x, y, b, h)] von hinten nach vorn"""
        platz = {s["nr"]: (self.spur_y(i), self.p.spurhoehe(s)) for i, s in enumerate(self.p.spuren)}
        return [(c, self.x(c["ab"]), platz[c["spur"]][0], self.p.laenge_von(c) * self.massstab(), platz[c["spur"]][1])
                for c in self.p.gestapelt()]

    def rauten(self):
        """[(Clip oder Effekt, Zeit in seiner Quelle, x, y)] aller Keyframes, x und y = Mitte. Am Rand rücken sie nach innen."""
        aus = []
        for liste, unten in ((self.clipkaesten(), 9), ([(*k, EFFEKT) for k in self.effektkaesten()], 8)):
            for e, x, y, b, h in liste:
                if "kf" in e:
                    aus += [(e, q, max(x + 7, min(x + b - 7, self.x(t))), y + h - unten) for q in bewegung.zeiten(e) for t in self.p.stellen(e, q)
                            if x - 1 <= self.x(t) <= x + b + 1]
        return aus

    def male_rauten(self, cr, links, rechts):
        nr = self.ed.auswahl and self.ed.auswahl[1]
        for e, q, x, y in self.rauten():
            if links - 8 <= x <= rechts + 8:
                an = e["nr"] == nr and any(abs(q - t) < bewegung.GLEICH for t in self.ed.rauten)
                cr.new_path()                               # sonst zieht sich ein Strich von der letzten Schrift her
                for px, py in ((0, -5.5), (5.5, 0), (0, 5.5), (-5.5, 0)):
                    cr.line_to(x + px, y + py)
                cr.close_path()
                cr.set_source_rgb(*(GELB if an else (1, 1, 1)))
                cr.fill_preserve()
                cr.set_source_rgba(0, 0, 0, 0.8)
                cr.set_line_width(1.2)
                cr.stroke()

    def uebergaenge(self):
        """[(Clip, links, x1, x2, y, Höhe, Nachbar)] der Übergänge; einer zwischen zwei Clips gehört zum späteren."""
        aus = []
        for c, x, y, b, h in self.clipkaesten():
            for links in (True, False):
                _art, dauer, nachbar = self.p.uebergang(c, links)
                n = dauer * self.massstab()
                if dauer > 0 and (nachbar and links or not nachbar and ("ein_art" if links else "aus_art") in c):
                    aus.append((c, links, x, x + n, y, h, nachbar) if links else (c, links, x + b - n, x + b, y, h, nachbar))
        return aus

    @staticmethod
    def blendgriff(u):
        """Mitte des Griffs, an dem man die Dauer zieht: an der inneren Kante, in der Titelzeile."""
        return u[3] if u[1] else u[2], u[4] + TITEL / 2

    def male_uebergaenge(self, cr, links, rechts):
        for u in self.uebergaenge():
            _c, am_anfang, x1, x2, y, h, nachbar = u
            if x2 < links or x1 > rechts:
                continue
            cr.save()
            cr.new_path()
            cr.rectangle(x1, y, x2 - x1, h)
            cr.set_source_rgba(0, 0, 0, 0.45)
            cr.fill_preserve()
            cr.clip()
            cr.set_source_rgba(1, 1, 1, 0.8)
            cr.set_line_width(1.5)
            if am_anfang or nachbar:
                cr.move_to(x1, y + h)
                cr.line_to(x2, y)
            if not am_anfang or nachbar:
                cr.move_to(x1, y)
                cr.line_to(x2, y + h)
            cr.stroke()
            cr.restore()
            cr.arc(*self.blendgriff(u), 4.5, 0, 6.3)
            cr.set_source_rgb(1, 1, 1)
            cr.fill_preserve()
            cr.set_source_rgba(0, 0, 0, 0.8)
            cr.set_line_width(1.2)
            cr.stroke()

    # ---- Zeichnen ----
    def queue_draw(self):
        self.gezeichnet = None
        super().queue_draw()

    def do_snapshot(self, snap):
        """Zeichnet den sichtbaren Teil einmal in eine Textur. Sonst würde GTK beim Abspielen alles für jedes Bild neu rastern."""
        links, rechts = self.fenster()
        oben, m = self.oben(), self.get_scale_factor()
        b = math.ceil(min(rechts, self.get_width()) - links)
        h = math.ceil(min(self.ed.rollen.get_vadjustment().get_page_size() or 1e9, self.get_height() - oben))
        if b < 1 or h < 1:
            return
        wofuer = links, oben, b, h, m
        if not self.gezeichnet or self.gezeichnet[0] != wofuer:
            flaeche = cairo.ImageSurface(cairo.FORMAT_ARGB32, b * m, h * m)
            cr = cairo.Context(flaeche)
            cr.scale(m, m)
            cr.translate(-links, -oben)
            self.male(cr, self.get_width())
            flaeche.flush()
            self.gezeichnet = wofuer, Gdk.MemoryTexture.new(b * m, h * m, Gdk.MemoryFormat.B8G8R8A8_PREMULTIPLIED,
                                                            GLib.Bytes.new(bytes(flaeche.get_data())), flaeche.get_stride())
        snap.append_texture(self.gezeichnet[1], Graphene.Rect().init(links, oben, b, h))

    def male(self, cr, B):
        cr.select_font_face("Inter")
        cr.set_font_size(11)
        g = self.ed.auswahl
        for i, s in enumerate(self.p.spuren):
            cr.set_source_rgba(1, 1, 1, 0.035)
            cr.rectangle(0, self.spur_y(i), B, self.p.spurhoehe(s))
            cr.fill()
        for e, x, y, b in self.effektkaesten():
            an = g == ("effekt", e["nr"])
            rundeck(cr, x + 1, y + 2, max(3, b - 2), EFFEKT - 4, 5)
            cr.set_source_rgba(*FARBEN[e["art"]], 1 if an else 0.75)
            cr.fill()
            self.schrift(cr, x, y + 17, b, zahl(f"Zoom {e['faktor']:.1f}×") if e["art"] == "zoom" else NAMEN[e["art"]])
            if an:
                self.rahmen(cr, x, y + 2, b, EFFEKT - 4, 5)
        gewaehlt = self.p.clip(g[1]) if g and g[0] == "clip" else None
        wahl = {c["nr"] for c in self.ed.gewaehlte()}
        mit = {c["nr"] for c in self.p.mit_verbundenen(self.ed.gewaehlte())} if gewaehlt else set()
        links, rechts = self.fenster()
        for c, x, y, b, h in self.clipkaesten():
            if x + b < links or x > rechts:
                continue
            self.clip(cr, c, x, y, b, h, links, rechts)
            if c["nr"] in mit:
                self.rahmen(cr, x, y, b, h, 5, 1 if c["nr"] in wahl else 0.45, GELB)
        self.male_uebergaenge(cr, links, rechts)
        self.male_rauten(cr, links, rechts)
        if self.p.abspann:
            x, b = self.x(self.p.laenge), self.p.abspann * self.massstab()
            rundeck(cr, x + 1, self.spur_y(0), max(3, b - 2), self.p.spurhoehe(self.p.spuren[0]), 6)
            cr.set_source_rgb(0.24, 0.24, 0.26)
            cr.fill()
            self.schrift(cr, x, self.spur_y(0) + 14, b, tr("Quellen"))
        if self.neue_spur is not None:
            cr.set_source_rgb(0.04, 0.52, 1)
            cr.rectangle(0, self.spur_y(self.neue_spur) - ABSTAND / 2 - 1, B, 2)
            cr.fill()
        if self.ed.bereich:
            a, b = map(self.x, self.ed.bereich)
            cr.set_source_rgba(0, 0, 0, 0.45)
            cr.rectangle(0, 0, a, 1e4)
            cr.rectangle(b, 0, max(0, B - b), 1e4)
            cr.fill()
        if self.lasso:
            x, y, x2, y2 = self.lasso
            cr.rectangle(x, y, x2 - x, y2 - y)
            cr.set_source_rgba(1, 1, 1, 0.1)
            cr.fill_preserve()
            cr.set_source_rgba(1, 1, 1, 0.6)
            cr.set_line_width(1)
            cr.stroke()
        cr.translate(0, self.oben())                        # das Lineal bleibt beim Rollen stehen
        cr.set_source_rgb(0.118, 0.118, 0.125)
        cr.rectangle(0, 0, B, LINEAL)
        cr.fill()
        if self.ed.bereich:
            cr.set_source_rgba(0.04, 0.52, 1, 0.55)
            cr.rectangle(a, 0, b - a, LINEAL)
            cr.fill()
        self.lineal(cr, B)
        self.male_marken(cr, B)

    @staticmethod
    def schrift(cr, x, y, b, text, dunkel=False):
        cr.save()
        cr.rectangle(x + 2, y - 14, max(0, b - 6), 20)
        cr.clip()
        cr.set_source_rgba(*((0, 0, 0) if dunkel else (1, 1, 1)), 0.92)
        cr.move_to(x + 8, y)
        cr.show_text(text)
        cr.restore()

    @staticmethod
    def rahmen(cr, x, y, b, h, r, a=1, ton=(1, 1, 1)):
        rundeck(cr, x + 1, y, max(3, b - 2), h, r)
        cr.set_source_rgba(*ton, a)
        cr.set_line_width(2)
        cr.stroke()

    def lineal(self, cr, B):
        pps = self.massstab()
        schritt = next((s for s in (0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600) if s * pps >= 64), 1200)
        for i in range(int((self.p.gesamt or 10) / schritt) + 2):
            t = i * schritt
            x = round(self.x(t)) + 0.5
            if x > B:
                break
            cr.set_source_rgba(1, 1, 1, 0.18)
            cr.rectangle(x, 16, 1, 8)
            cr.fill()
            cr.set_source_rgba(1, 1, 1, 0.55)
            cr.move_to(x + 4, 20)
            cr.show_text(zeit(t, schritt < 1))

    def clip(self, cr, c, x, y, b, hoehe, links, rechts):
        """Oben die farbige Titelzeile, darunter Miniaturbilder, Wellenform oder der Text."""
        cr.save()
        rundeck(cr, x + 1, y, max(2, b - 2), hoehe, 5)
        cr.clip()
        blass = not c.get("zeigen", True) or (self.p.ausgeblendet(c) if c["art"] in BILDER else self.p.stumm(c))
        if blass:
            cr.push_group()
        cr.set_source_rgb(*((0, 0, 0) if c["art"] in BILDER else (0.17, 0.18, 0.19)))
        cr.paint()
        unten = y + TITEL, hoehe - TITEL
        if c["art"] in BILDER and not einstellungen.WERTE["miniaturen"]:
            cr.set_source_rgba(*clipfarbe(c), 0.3)
            cr.paint()
        elif c["art"] in GEZEICHNET:
            self.kacheln(cr, c, x, *unten, b, links, rechts)
        elif c["art"] in BILDER:
            self.miniaturen(cr, c, x, *unten, b, links, rechts)
        if w := self.welle(c):
            hoch = unten[1] - 4 if c["art"] not in BILDER else 10         # bei Videos nur schmal am unteren Rand
            mitte = y + hoehe - 2 - hoch / 2
            je = c["tempo"] / self.massstab() * 50              # Messwerte je Bildpunkt
            cr.set_source_rgba(0.62, 0.86, 0.45, 0.95)
            for px in range(max(0, int(links - x)), int(min(b, rechts - x)), 2):
                s = int(c["bis"] * 50 - px * je - je * 2 if c.get("rueck") else c["von"] * 50 + px * je)
                s = max(0, s % round(WEIT * 50))
                h = max(1, (max(w[s:s + max(1, int(je * 2))], default=0) / 127) ** 0.6 * hoch)
                cr.rectangle(x + px, mitte - h / 2, 1.2, h)
            cr.fill()
        f = clipfarbe(c)
        cr.set_source_rgb(*f)
        cr.rectangle(x, y, b, TITEL)
        cr.fill()
        if blass:
            cr.pop_group_to_source()
            cr.paint_with_alpha(0.4)
        cr.restore()
        name = c["text"].replace("\n", " ") if c["art"] == "text" else FORMEN[c["form"]] if c["art"] == "hinweis" else c.get("titel") or NAMEN[c["art"]]
        hell = 0.3 * f[0] + 0.59 * f[1] + 0.11 * f[2] > 0.5
        if "still" in c:
            name = tr("Standbild")
        if c.get("fest"):                                   # kleines Schloss vor dem Namen
            cr.set_source_rgba(*((0, 0, 0) if hell else (1, 1, 1)), 0.9)
            cr.rectangle(x + 8, y + 9, 8, 6)
            cr.fill()
            cr.new_path()
            cr.arc(x + 12, y + 9, 2.6, math.pi, 0)
            cr.set_line_width(1.4)
            cr.stroke()
        self.schrift(cr, x + (12 if c.get("fest") else 0), y + 14, b, ("◀ " if c.get("rueck") else "") + ("" if c["tempo"] == 1 else zahl(f"{c['tempo']:g}×  ")) + name, hell)

    def miniaturen(self, cr, c, x, y, h, b, links, rechts):
        if c["art"] in ("film", "kamera"):
            a = self.p.aufnahme_von(c)
            quelle = a.film, int(c["art"] == "kamera"), c["dauer"] % WEIT
        else:
            datei = self.p.ordner / "medien" / c["datei"]
            quelle = (datei / "0001.png" if c["art"] == "folge" else datei), 0, c.get("dauer") if c["art"] == "video" else None
        breit = max(8.0, h * c["seite"])
        for i in range(max(0, int((links - x) / breit)), int((min(b, rechts - x)) / breit) + 1):
            s = self.bilder.bild(*quelle, self.p.dateizeit(c, c["ab"] + i * breit / self.massstab()))
            if not s:
                return
            cr.save()
            px = round(x + i * breit)                           # auf ganze Punkte, sonst entstehen Haarlinien
            cr.translate(px, y)
            cr.scale((round(x + (i + 1) * breit) - px) / s.get_width(), h / s.get_height())
            if c["art"] == "kamera":                            # gespiegelt wie im Film
                cr.translate(s.get_width(), 0)
                cr.scale(-1, 1)
            cr.set_source_surface(s, 0, 0)
            cr.rectangle(0, 0, s.get_width(), s.get_height())
            cr.fill()
            cr.restore()

    def kacheln(self, cr, c, x, y, h, b, links, rechts):
        """Der Text oder Hinweis so, wie er im Film aussieht, wiederholt wie die Miniaturbilder daneben."""
        B, H = self.p.breite, self.p.hoehe
        if c["art"] == "text" and not c["grund"] and sum(farbe(c["farbe"])[:3]) < 0.6:
            c = {**c, "farbe": "#ffffff"}                       # dunkle Schrift bleibt auf Schwarz lesbar
        if c["art"] == "hinweis":
            c = {**c, "strich": max(wert(c, "strich"), 0.09 * (c["b"] if c["form"] in STRICHE else min(c["b"], c["h"])))}
        if c.get("untertitel"):
            c = {**c, "untertitel": False}                      # hier mittig statt an der Unterkante
        _x, _y, kb, kh = kasten(None, c, B, H)
        w = math.radians(wert(c, "dreh"))
        gb, gh = abs(kb * math.cos(w)) + abs(kh * math.sin(w)), abs(kb * math.sin(w)) + abs(kh * math.cos(w))
        m = min((h - 6) / gh, 160 / gb)
        breit, s = math.ceil(max(30, gb * m + 14)), self.get_scale_factor()
        kachel = cairo.ImageSurface(cairo.FORMAT_ARGB32, breit * s, math.ceil(h * s))
        kachel.set_device_scale(s, s)
        k = cairo.Context(kachel)
        k.translate(breit / 2, h / 2)
        k.scale(m, m)
        k.rotate(w)
        k.translate(-c["x"] * B, -c["y"] * H)
        GEZEICHNET[c["art"]](k, c, B, H)
        for i in range(max(0, int((links - x) / breit)), int(min(b, rechts - x) / breit) + 1):
            cr.set_source_surface(kachel, x + i * breit, y)
            cr.paint()

    def fenster(self):
        adj = self.ed.rollen.get_hadjustment()
        return adj.get_value(), adj.get_value() + adj.get_page_size()

    def oben(self):
        return self.ed.rollen.get_vadjustment().get_value()

    # ---- Maus ----
    def treffer(self, x, y):
        """Was liegt unter der Maus: (Art, Nummer); bei einem Keyframe ("raute", ("clip" oder "effekt", Nummer, Zeit))."""
        if y < self.oben() + LINEAL:
            m = min(self.p.marken, key=lambda m: abs(self.x(m["t"]) - x), default=None)
            return ("marke", m["nr"]) if m and abs(self.x(m["t"]) - x) <= 7 and y < self.oben() + 15 else ("kopf", None)
        for e, q, rx, ry in reversed(self.rauten()):
            if abs(x - rx) <= 7 and abs(y - ry) <= 7:
                return "raute", ("clip" if "spur" in e else "effekt", e["nr"], q)
        for u in self.uebergaenge():
            gx, gy = self.blendgriff(u)
            if abs(x - gx) <= 7 and abs(y - gy) <= 8:
                return "blende-links" if u[1] else "blende-rechts", u[0]["nr"]
        g = self.ed.auswahl
        for vor, kaesten in (("effekt", [(*k, EFFEKT) for k in self.effektkaesten()]), ("clip", self.clipkaesten()[::-1])):
            for k, kx, ky, b, hoehe in sorted(kaesten, key=lambda k: g != (vor, k[0]["nr"])):        # Gewähltes zuerst, dann von vorn
                if ky <= y < ky + hoehe and kx - 3 <= x <= kx + b + 3:
                    rand = min(8, b / 4)
                    return vor + ("-links" if x < kx + rand else "-rechts" if x > kx + b - rand else ""), k["nr"]
        return None, None

    def zieh_an(self, g, x, y):
        art, nr = self.treffer(x, y)
        self.gemerkt = False
        self.ax, self.ay, self.kopfzeit, self.fremd = x, y, self.ed.spieler.t, set()
        self.fest = self.massstab()                     # Maßstab beim Ziehen festhalten
        dazu = bool(g and g.get_current_event_state() & (Gdk.ModifierType.SHIFT_MASK | Gdk.ModifierType.CONTROL_MASK))
        self.eins = None
        if art in ("kopf", None):
            vorher = self.ed.gewaehlte() if dazu else []
            if art is None and not dazu:
                self.ed.waehle(None)
            self.zug = ("kopf", None, None) if art else ("lasso", None, vorher)
            self.ed.gehe(self.t(x))
        elif art == "marke":
            self.zug = art, nr, self.p.marke(nr)["t"]
            self.ed.gehe(self.zug[2])
        elif art == "raute":
            self.raute_an(nr, dazu)
        elif art.startswith("blende"):
            self.ed.waehle(("clip", nr))
            self.zug = art, nr, self.p.uebergang(self.p.clip(nr), art == "blende-links")
        elif art.startswith("effekt"):
            self.ed.waehle(("effekt", nr))
            self.zug = (art, nr, dict(self.p.effekt(nr)))
        else:
            wahl = [c["nr"] for c in self.ed.gewaehlte()]
            if dazu:                                    # dazunehmen oder wieder herausnehmen
                neu = [n for n in wahl if n != nr] if nr in wahl else [nr, *wahl]
                self.ed.waehle(("clip", neu[0]) if neu else None, mehr=neu[1:])
                self.zug = None
                return
            viele = art == "clip" and nr in wahl and len(wahl) > 1
            if viele:
                self.eins = nr                          # ohne Ziehen bleibt am Ende nur dieser gewählt
            self.ed.waehle(("clip", nr), mehr=[n for n in wahl if n != nr] if viele else ())
            c = self.p.clip(nr)
            mit = self.p.mit_verbundenen(self.ed.gewaehlte()) if art == "clip" else self.p.kante(c, art == "clip-links")
            self.fremd = {d["nr"] for d in self.p.mit_verbundenen([c, *mit])}         # daran rastet er nicht ein
            self.zug = (art, nr, {d["nr"]: dict(d) for d in mit})

    def zieh_lasso(self, vorher, dx, dy):
        """Alle Clips wählen, die der Rahmen berührt."""
        x, y = sorted((self.ax, self.ax + dx)), sorted((self.ay, self.ay + dy))
        self.lasso = x[0], y[0], x[1], y[1]
        neu = [c["nr"] for c, kx, ky, b, h in reversed(self.clipkaesten()) if kx < x[1] and kx + b > x[0] and ky < y[1] and ky + h > y[0]]
        neu += [c["nr"] for c in vorher if c["nr"] not in neu]
        if neu != [c["nr"] for c in self.ed.gewaehlte()]:
            self.ed.waehle(("clip", neu[0]) if neu else None, mehr=neu[1:])
        self.queue_draw()

    def kontextmenue(self, _g, _n, x, y):
        art, nr = self.treffer(x, y)
        ed = self.ed
        if art == "marke":
            self.benenne(nr)
            return
        if (art or "").startswith("clip") and nr not in [c["nr"] for c in ed.gewaehlte()]:
            ed.waehle(("clip", nr))
        elif (art or "").startswith("effekt"):
            ed.waehle(("effekt", nr))
        elif art == "raute":
            self.raute_an(nr, False)
            self.zug = None
        c = next(iter(ed.gewaehlte()), None)
        clip, clips = bool(ed.gewaehlte()), bool(ed.kopiert and ed.kopiert[0] == "clips")
        gruppen = (((tr("Teilen"), "T", ed.teilen, True), (tr("Vom Anfang bis Abspielzeiger kürzen"), "W", lambda: ed.kuerzen(True), clip),
                    (tr("Vom Ende bis Abspielzeiger kürzen"), "E", lambda: ed.kuerzen(False), clip)),
                   ((tr("Bereich lückenlos entfernen"), tr("Entf"), ed.loeschen, bool(ed.auswahl or ed.bereich)),
                    (tr("Löschen"), tr("Umschalt+Entf"), lambda: ed.loeschen(True), clip or bool(ed.bereich))),
                   ((tr("Ausschneiden"), tr("Strg+X"), lambda: ed.kopieren(True), clip), (tr("Kopieren"), tr("Strg+C"), ed.kopieren, clip or bool(ed.rauten)),
                    (tr("Einsetzen@@menü"), tr("Strg+V"), ed.einfuegen, bool(ed.kopiert)),
                    (tr("Eigenschaften einsetzen"), tr("Umschalt+Strg+V"), ed.einstellungen_einfuegen, clip and clips)),
                   ((tr("Standbild hinzufügen"), "", ed.standbild, True), (tr("Rückwärts wiedergeben") if not c or not c.get("rueck") else tr("Vorwärts wiedergeben"), "",
                                                                    lambda: ed.rueckwaerts(c), bool(c) and not endlos(c)),
                    (tr("Audio trennen"), "", lambda: ed.ton_abtrennen(c), bool(c) and c["art"] == "video" and bool(c.get("hat_ton"))),
                    (tr("Clip entsperren") if c and c.get("fest") else tr("Clip sperren"), "", ed.sperren, clip)),
                   ((tr("Start-Übergang hinzufügen"), "", lambda: ed.uebergang(ed.gewaehlte()[0], True, "blende"), clip),
                    (tr("End-Übergang hinzufügen"), "", lambda: ed.uebergang(ed.gewaehlte()[0], False, "blende"), clip)),
                   ((tr("Marker hinzufügen"), "N", ed.setze_marke, True), (tr("Alles auswählen"), tr("Strg+A"), ed.alles_waehlen, True)))
        kasten = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin_end=14)      # Platz für den Rollbalken
        rollen = Gtk.ScrolledWindow(child=kasten, hscrollbar_policy=Gtk.PolicyType.NEVER, overlay_scrolling=False, propagate_natural_height=True,
                                    max_content_height=max(200, round(ed.get_height() * 0.65)))        # passt auch auf kleine Bildschirme
        menue = Gtk.Popover(child=rollen, has_arrow=False, halign=Gtk.Align.START)
        menue.add_css_class("menu")
        for i, gruppe in enumerate(gruppen):
            if i:
                kasten.append(Gtk.Separator())
            for text, kuerzel, tat, geht in gruppe:
                zeile = Gtk.Box(spacing=24)
                zeile.append(Gtk.Label(label=text, xalign=0, hexpand=True))
                k = Gtk.Label(label=kuerzel)
                k.add_css_class("leise")
                zeile.append(k)
                b = Gtk.Button(child=zeile, sensitive=geht)
                b.add_css_class("eintrag")
                b.connect("clicked", lambda _b, tat=tat: (menue.popdown(), tat()))
                kasten.append(b)
        menue.set_parent(self)
        menue.set_pointing_to(Gdk.Rectangle(x=int(x), y=int(y), width=1, height=1))
        menue.connect("closed", lambda *_: GLib.idle_add(menue.unparent))
        self.menue = menue
        menue.popup()

    def male_marken(self, cr, B):
        """Fähnchen im Lineal, benannte mit Namen."""
        cr.set_font_size(9.5)
        for m in self.p.marken:
            x = round(self.x(m["t"])) + 0.5
            if x < -200 or x > B + 10:
                continue
            name = m["name"].strip()
            n = min(160, cr.text_extents(name).x_advance + 10) if name else 9
            cr.new_path()
            cr.set_source_rgb(0.2, 0.78, 0.35)
            cr.rectangle(x - 0.75, 1, 1.5, LINEAL - 1)
            cr.rectangle(x, 1, n, 11)
            cr.fill()
            if name:
                cr.save()
                cr.rectangle(x, 0, n - 2, 13)
                cr.clip()
                cr.set_source_rgb(0, 0, 0)
                cr.move_to(x + 4, 10)
                cr.show_text(name)
                cr.restore()
        cr.set_font_size(11)

    def benenne(self, nr):
        """Kleines Fenster an der Marke: Name und Löschen."""
        m = self.p.marke(nr)
        zeile = Gtk.Box(spacing=6)
        feld = Gtk.Entry(text=m["name"], placeholder_text=tr("Name, wird im Film ein Kapitel"), width_chars=26)
        weg = Gtk.Button(icon_name="user-trash-symbolic", tooltip_text=tr("Marker löschen"))
        zeile.append(feld)
        zeile.append(weg)
        fenster = Gtk.Popover(child=zeile)

        def fertig(loeschen=False):
            jetzt, name = self.p.marke(nr), feld.get_text().strip()
            if jetzt and (loeschen or name != jetzt["name"]):
                self.p.merken()
                self.p.marken = [{**x, "name": name} if x["nr"] == nr else x for x in self.p.marken if x["nr"] != nr or not loeschen]
                self.ed.geaendert()
        feld.connect("activate", lambda *_: fenster.popdown())
        weg.connect("clicked", lambda *_: (fertig(True), fenster.popdown()))
        fenster.connect("closed", lambda *_: (fertig(), GLib.idle_add(fenster.unparent)))
        fenster.set_parent(self)
        fenster.set_pointing_to(Gdk.Rectangle(x=round(self.x(m["t"])), y=round(self.oben() + 13), width=1, height=1))
        self.menue, self.namensfeld, self.markenweg = fenster, feld, weg
        fenster.popup()
        feld.grab_focus()

    def raute_an(self, wo, dazu):
        """Keyframe wählen; mit Umschalt oder Strg kommt er dazu oder geht wieder heraus."""
        was, q = wo[:2], wo[2]
        alt = self.ed.rauten if self.ed.auswahl == was else []
        drin = [t for t in alt if abs(t - q) < bewegung.GLEICH]
        if dazu:
            neu = [t for t in alt if t not in drin] if drin else [*alt, q]
        else:
            neu = alt if drin else [q]
        t0 = self.ed.spieler.t
        self.ed.waehle(was, neu)
        stand = dict(self.ed.gewaehlter())
        self.p.halte(stand)                                 # gezogen wird der ganze Keyframe
        self.zug = ("raute", q, stand) if neu and not (dazu and drin) else None
        self.kopfzeit, self.einfach = t0, not dazu

    def zieh_raute(self, q, alt, d):
        e, gewaehlt = self.ed.gewaehlter(), self.gewaehlt_vorher
        wo = min(self.p.stellen(alt, q), key=lambda t: abs(self.x(t) - self.ax))
        c = e if "spur" in e else next((c for c, a, b in self.p.abschnitte(e["von"], e["bis"]) if a - 1e-6 <= wo <= b + 1e-6), None)
        tempo = c["tempo"] * (-1 if c is not e and c.get("rueck") else 1) if c else 1.0
        self.fremd = set()
        andere = [t for z in bewegung.zeiten(alt) if not bewegung.an_stelle({"t": z}, gewaehlt) for t in self.p.stellen(alt, z)]
        d = (d + self.fang(wo + d, auch=andere)) * tempo
        d = max(e["von"] - gewaehlt[0], min(e["bis"] - gewaehlt[-1], d))
        bewegung.verschiebe(e, alt, gewaehlt, d)
        self.ed.rauten = [t + d for t in gewaehlt]

    def zieh(self, _g, dx, dy):
        if not self.zug:
            return
        art, nr, alt = self.zug
        if art == "kopf":
            self.ed.gehe(self.t(self.ax + dx))
            return
        if art == "lasso":
            if self.lasso or abs(dx) + abs(dy) > 4:
                if not self.lasso:
                    self.ed.gehe(self.kopfzeit)
                self.zieh_lasso(alt, dx, dy)
            return
        if not self.gemerkt:
            if abs(dx) < 3 and abs(dy) < 6:
                return
            if art != "marke" and not self.ed.frei(self.ed.gewaehlter(), *self.ed.gewaehlte()):
                self.zug = None
                return
            self.ed.halt()
            self.p.merken()
            self.gemerkt = True
            self.gewaehlt_vorher = list(self.ed.rauten)
        d = dx / self.fest
        if art.startswith("blende"):
            am_anfang = art == "blende-links"
            n = alt[1] + d * (1 if am_anfang else -1) * (2 if alt[2] else 1)            # zwischen zweien wächst er nach beiden Seiten
            self.p.uebergang_roh(self.p.clip(nr), am_anfang, alt[0], max(0.1, n))
            self.ed.geaendert(sichern=False)
            return
        if art == "marke":
            t = max(0.0, min(self.p.laenge, alt + d + self.fang(alt + d)))
            self.p.marken = sorted(({**m, "t": t} if m["nr"] == nr else m for m in self.p.marken), key=lambda m: m["t"])
            self.ed.gehe(t)
            self.ed.geaendert(sichern=False)
            return
        if art == "raute":
            self.zieh_raute(nr, alt, d)
            self.ed.geaendert(sichern=False)
            return
        if art.startswith("effekt"):
            self.zieh_effekt(art, self.p.effekt(nr), alt, d)
        elif art == "clip":
            a = alt[nr]
            self.p.verschieben_roh(alt, d + self.fang(a["ab"] + d, a["ab"] + d + self.p.laenge_von(a)))
            if not self.ed.mehr:
                self.zieh_spur(self.p.clip(nr), a, dy)
        else:
            links = art == "clip-links"
            a = alt[nr]
            ort = (a["ab"] if links else a["ab"] + self.p.laenge_von(a)) + d
            self.p.kuerzen_roh(alt, d + self.fang(ort), links)
            c = self.p.clip(nr)
            self.ed.gehe(c["ab"] if links else self.p.ende(c) - 0.001)
        self.ed.geaendert(sichern=False)

    def fang(self, *orte, auch=()):
        """Einrasten an Abspielposition, Anfang und Kanten anderer Clips: Versatz in Sekunden."""
        ziele = [0.0, self.kopfzeit, *auch]
        for c in self.p.clips:
            if c["nr"] not in self.fremd:
                ziele += [c["ab"], self.p.ende(c)]
        ziele += [m["t"] for m in self.p.marken if self.zug[:2] != ("marke", m["nr"])]
        best = min((z - o for z in ziele for o in orte), key=abs)
        return best if einstellungen.WERTE["einrasten"] and abs(best) * self.fest < NAH else 0.0

    def zieh_spur(self, c, a, dy):
        """Senkrecht ziehen: auf eine andere Spur, oder zwischen zwei Spuren bzw. an den Rand für eine neue."""
        y, n = self.ay + dy, len(self.p.spuren)
        self.neue_spur = None
        if abs(dy) < 6:
            c["spur"] = a["spur"]
            return
        i = sum(y >= self.spur_y(k) for k in range(n)) - 1
        if i < 0:
            self.neue_spur = 0
        elif y > self.spur_y(i) + self.p.spurhoehe(self.p.spuren[i]) - 2:
            self.neue_spur = i + 1
        else:
            c["spur"] = self.p.spuren[i]["nr"]

    def zieh_effekt(self, art, e, alt, d):
        c = next((c for c, a, b in self.p.abschnitte(alt["von"], alt["bis"]) if self.x(a) - 4 <= self.ax <= self.x(b) + 4), None)
        d *= c["tempo"] if c else 1
        if c and c.get("rueck"):                            # läuft rückwärts: links und rechts sind vertauscht
            d, art = -d, {"effekt-links": "effekt-rechts", "effekt-rechts": "effekt-links"}.get(art, art)
        a = self.p.aufnahme(alt["von"])
        unten, oben = a.ab, a.ab + (a.dauer if a.nr else self.p.dauer)
        nah, kopf = NAH / self.fest, self.ed.quelle if einstellungen.WERTE["einrasten"] else None

        def fang(z):
            return kopf if kopf is not None and abs(z - kopf) < nah else z
        if art == "effekt":
            n = alt["bis"] - alt["von"]
            e["von"] = max(unten, min(fang(alt["von"] + d), oben - n))
            e["bis"] = e["von"] + n
            if "kf" in alt:
                e["kf"] = bewegung.verschoben(alt, e["von"] - alt["von"])
        elif art == "effekt-links":
            e["von"] = max(unten, min(fang(alt["von"] + d), e["bis"] - 0.2))
        else:
            e["bis"] = min(oben, max(fang(alt["bis"] + d), e["von"] + 0.2))

    def zieh_aus(self, *_):
        zug, self.zug = self.zug, None
        if zug and zug[0] == "marke" and not self.gemerkt:  # nur angeklickt
            self.benenne(zug[1])
        if self.lasso:
            self.lasso = None
            self.queue_draw()
        if zug and self.eins and not self.gemerkt:
            self.ed.waehle(("clip", self.eins))
        if zug and zug[0] == "raute" and not self.gemerkt and self.einfach:          # nur angeklickt: dorthin springen
            self.ed.rauten = [zug[1]]
            self.ed.springe(self.ed.gewaehlter(), zug[1])
        if zug and self.gemerkt:
            if self.neue_spur is not None:
                self.p.clip(zug[1])["spur"] = self.p.neue_spur_roh(self.neue_spur)
            self.neue_spur = None
            self.p.aufraeumen_roh()
            if zug[0].startswith("clip"):
                self.p.ueberlappt_roh([self.p.clip(n) for n in zug[2]])
            self.ed.geaendert()
            self.ed.baue_inspektor()


def zeit(t, genau=False):
    m, s = divmod(t, 60)
    st, m = divmod(int(m), 60)
    sek = zahl(f"{s:04.1f}") if genau else f"{int(s + 0.001):02d}"
    return f"{st}:{m:02d}:{sek}" if st else f"{m}:{sek}"
