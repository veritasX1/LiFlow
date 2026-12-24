"""Vorschau des fertigen Bilds; Clips und Effekte lassen sich direkt darauf verschieben und in der Größe ändern."""
import math

import cairo
from gi.repository import Gdk, GLib, Gtk

from . import bild, szene
from .bewegung import BEWEGLICH
from .projekt import STRICHE, wert
from .medien import Bildquellen

BLAU = (0.04, 0.52, 1)
RAND_X, RAND_Y = 16, 12


class Leinwand(Gtk.Widget):
    __gtype_name__ = "LiFlowLeinwand"

    def __init__(self, editor):
        super().__init__(hexpand=True, vexpand=True)
        self.ed, self.p = editor, editor.p
        self.zug = None
        self.bilder = Bildquellen(self.p)
        self.set_overflow(Gtk.Overflow.HIDDEN)
        self.set_focusable(True)
        zieh = Gtk.GestureDrag()
        zieh.connect("drag-begin", self.zieh_an)
        zieh.connect("drag-update", self.zieh)
        zieh.connect("drag-end", self.zieh_aus)
        self.add_controller(zieh)
        maus = Gtk.EventControllerMotion()
        maus.connect("motion", self.maus)
        self.add_controller(maus)
        self.mass = None                                    # Bildschirmpunkte je Filmpunkt; None = einpassen
        self.schnitt = None                                 # Ausschnitt [x, y, b, h], der gerade gezogen wird
        self.waag, self.senk = Gtk.Adjustment(), Gtk.Adjustment()
        for a in (self.waag, self.senk):
            a.connect("value-changed", lambda *_: self.queue_draw())
        rad = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.BOTH_AXES)
        rad.connect("scroll", self.rad)
        self.add_controller(rad)
        zug = Gtk.GestureZoom()
        zug.connect("begin", lambda *_: setattr(self, "vor_zug", self.massstab()))
        zug.connect("scale-changed", self.auf_zu)
        self.add_controller(zug)
        schieb = Gtk.GestureDrag(button=2)                  # mit der mittleren Taste verschieben
        schieb.connect("drag-begin", lambda *_: setattr(self, "ab", (self.waag.get_value(), self.senk.get_value())))
        schieb.connect("drag-update", lambda _g, dx, dy: (self.waag.set_value(self.ab[0] - dx), self.senk.set_value(self.ab[1] - dy)))
        self.add_controller(schieb)

    # ---- Maße ----
    def kasten(self):
        """Lage des Films in der Vorschau (x, y, b, h)."""
        m = self.massstab()
        b, h = self.p.breite * m, self.p.hoehe * m
        W, H = self.get_width(), self.get_height()
        return (RAND_X - self.waag.get_value() if b + 2 * RAND_X > W + 1 else (W - b) / 2,
                RAND_Y - self.senk.get_value() if h + 2 * RAND_Y > H + 1 else (H - h) / 2, b, h)

    def massstab(self):
        return self.mass or max(0.05, min((self.get_width() - 2 * RAND_X) / self.p.breite, (self.get_height() - 2 * RAND_Y) / self.p.hoehe))

    def setze_mass(self, m, wo=None):
        """Vorschaugröße ändern; der Punkt wo bleibt unter der Maus, sonst die Mitte."""
        x, y = wo or (self.get_width() / 2, self.get_height() / 2)
        X, Y, B, H = self.kasten()
        fx, fy = (x - X) / B, (y - Y) / H
        self.mass = m
        self.rolle()
        _x, _y, B, H = self.kasten()
        self.waag.set_value(RAND_X + fx * B - x)
        self.senk.set_value(RAND_Y + fy * H - y)
        self.queue_draw()

    def rolle(self):
        """Rollbereich an Fenster, Film und Vorschaugröße anpassen."""
        m = self.massstab()
        for a, n, rand, sicht in ((self.waag, self.p.breite, RAND_X, self.get_width()), (self.senk, self.p.hoehe, RAND_Y, self.get_height())):
            ganz = max(n * m + 2 * rand, sicht) if self.mass else sicht
            a.configure(max(0, min(a.get_value(), ganz - sicht)), 0, ganz, 40, sicht * 0.9, sicht)
        self.ed.zeige_mass(m, self.mass is None)
        self.queue_draw()
        return False

    def do_size_allocate(self, _b, _h, _grund):
        GLib.idle_add(self.rolle)

    def rad(self, c, dx, dy):
        mod = c.get_current_event_state()
        if mod & Gdk.ModifierType.CONTROL_MASK:
            rasten = dy / 15 if c.get_unit() == Gdk.ScrollUnit.SURFACE else dy      # das Trackpad meldet Punkte, das Mausrad Rasten
            self.vergroessern(self.massstab() * 1.1 ** -rasten, self.zeigt)
            return True
        if mod & Gdk.ModifierType.SHIFT_MASK and not dx:
            dx, dy = dy, 0
        n = 1 if c.get_unit() == Gdk.ScrollUnit.SURFACE else 50
        self.waag.set_value(self.waag.get_value() + dx * n)
        self.senk.set_value(self.senk.get_value() + dy * n)
        return True

    def vergroessern(self, m, wo):
        """Stufenlos zwischen 10 und 400 %; beim Zuschneiden bleibt alles eingepasst."""
        if not self.schnitt:
            s = self.get_scale_factor()
            self.setze_mass(max(0.1 / s, min(4 / s, m)), wo)

    def auf_zu(self, g, faktor):
        """Zwei Finger auf dem Trackpad auseinander- oder zusammenziehen."""
        da, x, y = g.get_bounding_box_center()
        self.vergroessern(self.vor_zug * faktor, (x, y) if da else self.zeigt)

    zeigt = None                                            # letzter Ort der Maus

    # ---- Ausschnitt frei ziehen ----
    def setze_schnitt(self, rahmen):
        self.schnitt = rahmen
        self.zeige_schnitt()

    def zeige_schnitt(self):
        if self.schnitt:
            self.ed.schnittmass.set_label("{2} × {3}".format(*self.schnitt))
        self.queue_draw()

    def schnittrahmen(self):
        X, Y, B, _H = self.kasten()
        m = B / self.p.breite
        x, y, b, h = self.schnitt
        return X + x * m, Y + y * m, b * m, h * m

    def schnittgriff(self, x, y):
        """Angefasste Seiten (-1, 0, 1 je Richtung), "ort" im Inneren oder None."""
        rx, ry, rb, rh = self.schnittrahmen()
        if not (rx - 12 <= x <= rx + rb + 12 and ry - 12 <= y <= ry + rh + 12):
            return None
        sx = -1 if x < rx + min(12, rb / 4) else 1 if x > rx + rb - min(12, rb / 4) else 0
        sy = -1 if y < ry + min(12, rh / 4) else 1 if y > ry + rh - min(12, rh / 4) else 0
        return (sx, sy) if sx or sy else "ort"

    def zieh_schnitt(self, griff, alt, dx, dy):
        m = self.massstab()
        neu = list(alt)
        for i, (d, grenze) in enumerate(((dx / m, self.p.breite), (dy / m, self.p.hoehe))):
            a, n = alt[i], alt[i + 2]
            if griff == "ort":
                neu[i] = round(max(0, min(grenze - n, a + d)))
            elif griff[i]:                                  # gerade Maße, wie sie der Export braucht
                neu[i + 2] = int(max(64, min(a + n if griff[i] < 0 else grenze - a, n + griff[i] * d)) / 2 + 1e-6) * 2
                if griff[i] < 0:
                    neu[i] = a + n - neu[i + 2]
        self.schnitt = neu
        self.zeige_schnitt()

    def male_schnitt(self, snap, film):
        x, y, b, h = self.schnittrahmen()
        cr = snap.append_cairo(szene.rechteck(0, 0, self.get_width(), self.get_height()))
        cr.set_fill_rule(cairo.FILL_RULE_EVEN_ODD)
        cr.rectangle(*film)
        cr.rectangle(x, y, b, h)
        cr.set_source_rgba(0, 0, 0, 0.6)
        cr.fill()
        cr.set_source_rgba(1, 1, 1, 0.35)
        cr.set_line_width(1)
        for i in (1, 2):
            cr.move_to(x + b * i / 3, y)
            cr.rel_line_to(0, h)
            cr.move_to(x, y + h * i / 3)
            cr.rel_line_to(b, 0)
        cr.stroke()
        cr.set_source_rgb(1, 1, 1)
        cr.set_line_width(1.5)
        cr.rectangle(x, y, b, h)
        cr.stroke()
        cr.set_line_width(4)
        n = min(20, b / 3, h / 3)
        for ex, ey, sx, sy in ((x, y, 1, 1), (x + b, y, -1, 1), (x, y + h, 1, -1), (x + b, y + h, -1, -1)):
            cr.move_to(ex + sx * n, ey)
            cr.line_to(ex, ey)
            cr.line_to(ex, ey + sy * n)
        cr.stroke()

    def gewaehlt(self):
        """("clip" oder "effekt", Eintrag mit seinen Werten an der Abspielposition) oder (None, None)."""
        a, e = self.ed.auswahl, self.ed.gewaehlter()
        return (a[0], self.p.zur_zeit(e, self.ed.spieler.t)) if e else (None, None)

    def ohne_zoom(self):
        """Beim Bearbeiten eines Zooms zeigt die Vorschau das ganze Bild."""
        art, e = self.gewaehlt()
        return art == "effekt" and e["art"] == "zoom" and not self.ed.spieler.laeuft

    def farbe_bei(self, x, y):
        """(Clip, Farbe) des Bilds unter der Maus, ohne Effekte und Freistellen; (None, None), wo keins ist."""
        X, Y, B, H = self.kasten()
        t = self.ed.spieler.t
        for c in reversed(self.p.sichtbare(t)):
            c = self.p.zur_zeit(c, t)
            r = c["art"] not in bild.GEZEICHNET and self.rechteck("clip", c)
            x1, y1 = self.gedreht(c, x, y, True)
            if not r or not (r[0] <= x1 <= r[0] + r[2] and r[1] <= y1 <= r[1] + r[3]):
                continue
            kx, ky, b, h = bild.kasten(None, c, B, H)
            u, v = x1 - X - kx, y1 - Y - ky
            if wert(c, "spiegel_h"):
                u = b - u
            if wert(c, "spiegel_v"):
                v = h - v
            if f := self.bilder.farben(c, t):
                breit, hoch, lies = f
                if c["art"] == "kamera":
                    u = b - u
                lx, ly, lb, lh = szene.lage(c, t, b, h, breit, hoch, self.p, self.ohne_zoom())
                return c, lies([((u - lx) / lb, (v - ly) / lh)])
        return None, None

    def zoom(self):
        return (1.0, 0.5, 0.5) if self.ohne_zoom() or self.ed.quelle is None else bild.zoom(self.p.effekte_bei(self.ed.quelle), self.ed.quelle)

    def rechteck(self, art, e):
        """Rahmen in Punkten der Leinwand (x, y, b, h), solange der Clip oder Effekt gerade zu sehen ist, sonst None."""
        X, Y, B, H = self.kasten()
        t = self.ed.spieler.t
        if art == "clip":
            if not any(c["nr"] == e["nr"] for c in self.p.sichtbare(t)):
                return None
            x, y, b, h = bild.kasten(None, e, B, H)
            if e["art"] not in bild.GEZEICHNET:
                sx, sy, b, h = bild.sichtbar(e, b, h)
                x, y = x + sx, y + sy
            return X + x, Y + y, b, h
        film, q = self.p.film_bei(t)
        if not film or e["art"] not in ("zoom", "pixel") or not e["von"] <= q < e["bis"]:
            return None
        x, y, B, H = bild.bildkasten(film, B, H)
        X, Y = X + x, Y + y
        if e["art"] == "zoom":
            x, y = bild.grenzen(e)
            b = h = 1 / e["faktor"]
            x, y = x - b / 2, y - h / 2
        else:
            f, zx, zy = self.zoom()
            b, h = e["b"] * f, e["h"] * f
            x, y = (e["x"] - zx) * f + 0.5 - b / 2, (e["y"] - zy) * f + 0.5 - h / 2
        if wert(film, "spiegel_h"):
            x = 1 - x - b
        if wert(film, "spiegel_v"):
            y = 1 - y - h
        return X + x * B, Y + y * H, b * B, h * H

    # ---- Zeichnen ----
    def do_snapshot(self, snap):
        X, Y, B, H = self.kasten()
        t, laeuft = self.ed.spieler.t, self.ed.spieler.laeuft
        if laeuft:                                          # so viele Bilder wie im fertigen Film
            t = int(t * self.p.werte["fps"] + 0.01) / self.p.werte["fps"]
        self.ed.quelle = self.p.film_bei(t)[1]
        art, e = self.gewaehlt()
        self.bilder.tempo = self.ed.spieler.tempo if laeuft else 0
        snap.save()
        snap.translate(szene.punkt(X, Y))
        szene.male(snap, B, H, self.p, self.ed.zeiger, t, self.bilder, None if laeuft else e, self.ohne_zoom())
        snap.restore()
        if self.schnitt:
            self.male_schnitt(snap, (X, Y, B, H))
            return
        if laeuft and t < self.p.laenge:
            self.bilder.vorab(t)
        if not laeuft and e and (r := self.rechteck(art, e)):
            self.male_auswahl(snap, art, e, r, (X, Y, B, H))

    def male_auswahl(self, snap, art, e, r, film):
        cr = snap.append_cairo(szene.rechteck(0, 0, self.get_width(), self.get_height()))
        if e["art"] == "zoom":
            cr.set_fill_rule(cairo.FILL_RULE_EVEN_ODD)
            cr.rectangle(*film)
            cr.rectangle(*r)
            cr.set_source_rgba(0, 0, 0, 0.45)
            cr.fill()
        cr.save()
        if art == "clip" and wert(e, "dreh"):
            mx, my = self.mitte(e)
            cr.translate(mx, my)
            cr.rotate(math.radians(wert(e, "dreh")))
            cr.translate(-mx, -my)
        cr.rectangle(*r)
        cr.restore()
        cr.set_source_rgb(*BLAU)
        cr.set_line_width(2)
        cr.stroke()
        for x, y in self.griffe(art, e, r).values():
            cr.arc(x, y, 6, 0, 6.3)
            cr.set_source_rgb(1, 1, 1)
            cr.fill_preserve()
            cr.set_source_rgb(*BLAU)
            cr.stroke()

    def mitte(self, c):
        """Drehpunkt eines Clips in Punkten der Leinwand."""
        X, Y, B, H = self.kasten()
        return X + c["x"] * B, Y + c["y"] * H

    def gedreht(self, c, x, y, zurueck=False):
        """Punkt um die Mitte des Clips mitdrehen; zurueck: von der Leinwand in den ungedrehten Clip."""
        a = math.radians(wert(c, "dreh")) * (-1 if zurueck else 1)
        mx, my = self.mitte(c)
        x, y = x - mx, y - my
        return mx + x * math.cos(a) - y * math.sin(a), my + x * math.sin(a) + y * math.cos(a)

    def griffe(self, art, e, r):
        """Griffe zum Ziehen: rechte untere Ecke, bei Pfeil und Linie beide Enden; immer erreichbar."""
        punkte = {"groesse": (r[0] + r[2], r[1] + r[3])}
        if e.get("form") in STRICHE:
            punkte = {"groesse": (r[0] + r[2], r[1] + r[3] / 2), "anfang": (r[0], r[1] + r[3] / 2)}
        if art == "clip":
            punkte = {k: self.gedreht(e, *p) for k, p in punkte.items()}
        return {k: (max(8, min(x, self.get_width() - 8)), max(8, min(y, self.get_height() - 8))) for k, (x, y) in punkte.items()}

    # ---- Maus ----
    def treffer(self, x, y):
        """Was liegt unter der Maus: (Griff, "clip" oder "effekt", Eintrag)."""
        ga, g = self.gewaehlt()
        if g and (r := self.rechteck(ga, g)):
            for name, (gx, gy) in self.griffe(ga, g, r).items():
                if abs(x - gx) < 12 and abs(y - gy) < 12:
                    return name, ga, g
            if ga == "effekt" and r[0] <= x <= r[0] + r[2] and r[1] <= y <= r[1] + r[3]:
                return "ort", ga, g
        t = self.ed.spieler.t
        for c in reversed(self.p.sichtbare(t)):
            c = self.p.zur_zeit(c, t)
            frei = not g or c["nr"] != g["nr"]
            if c["art"] == "film":                          # Verpixeln liegt auf der Aufnahme
                for e in reversed(self.p.effekte_bei(self.p.quellzeit(c, t))):
                    if e["art"] == "pixel" and (r := self.rechteck("effekt", e)) and r[0] <= x <= r[0] + r[2] and r[1] <= y <= r[1] + r[3]:
                        return "ort", "effekt", e
            r = self.rechteck("clip", c)
            x1, y1 = self.gedreht(c, x, y, True)
            if r[0] <= x1 <= r[0] + r[2] and r[1] <= y1 <= r[1] + r[3]:
                innen = min(x1 - r[0], r[0] + r[2] - x1, y1 - r[1], r[1] + r[3] - y1)
                if c.get("form") in ("rechteck", "kreis") and not wert(c, "gefuellt") and frei and \
                        innen > wert(c, "strich") * self.kasten()[3] + 0.15 * min(r[2:]):
                    continue                                # durch einen leeren Rahmen greift man hindurch
                # Das bildfüllende Bild verrutscht nicht beim Anklicken: erst wählen, dann ziehen
                fuellt = c["art"] not in bild.GEZEICHNET and c["groesse"] >= 0.999 and frei
                return "waehlen" if fuellt else "ort", "clip", c
        return None, None, None

    def maus(self, _c, x, y):
        self.zeigt = x, y
        if self.schnitt:
            g = self.schnittgriff(x, y)
            self.set_cursor(Gdk.Cursor.new_from_name("default" if g is None else "grab" if g == "ort" else "ew-resize" if not g[1] else
                                                     "ns-resize" if not g[0] else "nwse-resize" if g[0] == g[1] else "nesw-resize"))
            return
        if self.bilder.roh is not None:
            self.set_cursor(Gdk.Cursor.new_from_name("crosshair"))
            return
        art = None if self.ed.spieler.laeuft else self.treffer(x, y)[0]
        self.set_cursor(Gdk.Cursor.new_from_name({"groesse": "nwse-resize", "anfang": "nwse-resize", "ort": "grab"}.get(art, "default")))

    def zieh_an(self, g, x, y):
        if self.schnitt:
            griff = self.schnittgriff(x, y)
            self.zug = griff and ("schnitt", griff, None, list(self.schnitt))
            return
        if self.ed.spieler.laeuft:
            self.ed.spielen()
            self.zug = None
            return
        if self.bilder.roh is not None:
            self.ed.pipette_fertig(self.farbe_bei(x, y))
            self.zug = None
            return
        griff, art, e = self.treffer(x, y)
        self.zug = None
        self.ed.waehle((art, e["nr"]) if e else None)
        if griff in ("ort", "groesse", "anfang"):
            self.zug = griff, art, e["nr"], dict(e)
        self.gemerkt = False

    def zieh(self, _g, dx, dy):
        if self.zug and self.zug[0] == "schnitt":
            if self.schnitt:
                self.zieh_schnitt(self.zug[1], self.zug[3], dx, dy)
            return
        if not self.zug or (not self.gemerkt and abs(dx) + abs(dy) < 3):
            return
        griff, art, nr, alt = self.zug
        e = self.p.clip(nr) if art == "clip" else self.p.effekt(nr)
        if not e:
            return
        if not self.gemerkt:
            if not self.ed.frei(e):
                self.zug = None
                return
            self.p.merken()
            self.gemerkt = True
        _X, _Y, B, H = self.kasten()
        neu, t = dict(alt), self.ed.spieler.t
        if art == "clip":
            self.zieh_clip(griff, neu, alt, dx, dy, B, H)
        else:
            film = self.p.film_bei(self.ed.spieler.t)[0]
            if film:
                _x, _y, B, H = bild.bildkasten(film, B, H)
            um = [k for k, n in (("x", "spiegel_h"), ("y", "spiegel_v")) if film and wert(film, n)]
            alt = {**alt, **{k: 1 - alt[k] for k in um}}        # wie man es sieht ziehen, wie es im Film liegt sichern
            neu = dict(alt)
            self.zieh_effekt(griff, neu, alt, dx / B, dy / H)
            neu.update({k: 1 - neu[k] for k in um})
        jetzt = self.p.zur_zeit(e, t)
        for name in BEWEGLICH:
            if name in neu and neu[name] != jetzt.get(name):
                self.p.schreibe(e, name, neu[name], t)
        self.ed.neu_zeichnen()

    def zieh_clip(self, griff, c, alt, dx, dy, B, H):
        if griff == "ort":
            _x, _y, b, h = bild.kasten(None, alt, B, H)
            for k, d, n, gross in (("x", dx, B, b), ("y", dy, H, h)):       # Größeres als der Film darf weiter hinaus
                v = max(min(0.0, 1 - gross / 2 / n), min(max(1.0, gross / 2 / n), alt[k] + d / n))
                c[k] = 0.5 if abs(v - 0.5) < 0.012 else v   # rastet mittig ein
            return
        if c.get("form") in STRICHE:                        # ein Ende folgt der Maus, das andere bleibt
            a, halb = math.radians(wert(alt, "dreh")), alt["b"] * B / 2
            vx, vy = halb * math.cos(a), halb * math.sin(a)
            mx, my = alt["x"] * B, alt["y"] * H
            z = 1 if griff == "groesse" else -1
            fest, lose = (mx - z * vx, my - z * vy), (mx + z * vx + dx, my + z * vy + dy)
            c["x"], c["y"] = (fest[0] + lose[0]) / 2 / B, (fest[1] + lose[1]) / 2 / H
            c["b"] = max(0.01, math.dist(fest, lose) / B)
            c["dreh"] = math.degrees(math.atan2((lose[1] - fest[1]) * z, (lose[0] - fest[0]) * z))
            return
        a = math.radians(-wert(alt, "dreh"))                # der Zug zählt in Richtung des gedrehten Clips
        dx, dy = dx * math.cos(a) - dy * math.sin(a), dx * math.sin(a) + dy * math.cos(a)
        _x, _y, b, h = bild.kasten(None, alt, B, H)
        if c["art"] == "text":
            c["groesse"] = max(0.02, min(0.25, alt["groesse"] * max(0.1, 1 + 2 * dy / h)))
            return
        if c["art"] == "hinweis":                           # frei in beide Richtungen
            c["b"], c["h"] = max(0.01, alt["b"] + dx / B), max(0.01, alt["h"] + dy / H)
            x, y = (c["b"] - alt["b"]) * B / 2, (c["h"] - alt["h"]) * H / 2
            c["x"] = alt["x"] + (x * math.cos(-a) - y * math.sin(-a)) / B
            c["y"] = alt["y"] + (x * math.sin(-a) + y * math.cos(-a)) / H
            return
        x, y, sb, sh = bild.sichtbar(alt, b, h)             # gegenüberliegende Ecke bleibt, Seitenverhältnis auch
        f = max((dx + sb) / sb, 0.01) if abs(dx) * sh > abs(dy) * sb else max((dy + sh) / sh, 0.01)
        c["groesse"] = max(0.03, min(10.0, alt["groesse"] * f))
        f = 1 - c["groesse"] / alt["groesse"]
        x, y = (x - b / 2) * f, (y - h / 2) * f
        c["x"] = alt["x"] + (x * math.cos(-a) - y * math.sin(-a)) / B
        c["y"] = alt["y"] + (x * math.sin(-a) + y * math.cos(-a)) / H

    def zieh_effekt(self, griff, e, alt, dx, dy):
        if e["art"] == "pixel":
            f = self.zoom()[0]
            dx, dy = dx / f, dy / f
        if griff == "ort":
            x, y = bild.grenzen(alt) if e["art"] == "zoom" else (alt["x"], alt["y"])
            e["x"], e["y"] = max(0.0, min(1.0, x + dx)), max(0.0, min(1.0, y + dy))
        elif e["art"] == "zoom":
            b = max(0.125, min(0.95, 1 / alt["faktor"] + (dx + dy)))
            x, y = bild.grenzen(alt)
            e["faktor"] = 1 / b
            e["x"], e["y"] = x + (b - 1 / alt["faktor"]) / 2, y + (b - 1 / alt["faktor"]) / 2
            e["x"], e["y"] = bild.grenzen(e)
        else:
            e["b"], e["h"] = max(0.02, min(1.0, alt["b"] + dx)), max(0.02, min(1.0, alt["h"] + dy))
            e["x"], e["y"] = alt["x"] + (e["b"] - alt["b"]) / 2, alt["y"] + (e["h"] - alt["h"]) / 2

    def zieh_aus(self, *_):
        if self.zug and self.zug[0] != "schnitt" and self.gemerkt:
            self.p.sichern()
            self.ed.waehle(self.ed.auswahl)
        self.zug = None

    def zu(self):
        self.bilder.zu()
