"""Maße, Blenden und alles, was mit cairo gezeichnet wird: Text, Zeiger, Fokus, Verpixeln, Abspann. Zusammengesetzt wird in szene.py."""
import math
import re
import unicodedata

import cairo
import gi
gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Pango, PangoCairo  # noqa: E402

from .i18n import tr
from .bewegung import kurve  # noqa: E402
from .projekt import BLENDE, RICHTUNGEN, STRICHE, einpassen, wert  # noqa: E402

RAMPE = 0.7


def weich(p):
    p = max(0.0, min(1.0, p))
    return p * p * p * (p * (6 * p - 15) + 10)


def grenzen(z):
    """Mittelpunkt so begrenzen, dass kein Rand zu sehen ist."""
    r = 0.5 / z["faktor"]
    return max(r, min(1 - r, z["x"])), max(r, min(1 - r, z["y"]))


def zoom(effekte, t):
    """(Faktor, x, y) zur Aufnahmezeit t. Aneinanderstoßende Zooms fahren direkt ineinander über."""
    z = sorted((e for e in effekte if e["art"] == "zoom"), key=lambda e: e["von"])
    ganz = (1.0, 0.5, 0.5)
    ergebnis = ganz
    for i, e in enumerate(z):
        if not e["von"] <= t < e["bis"]:
            continue
        ziel = (e["faktor"], *grenzen(e))
        davor = z[i - 1] if i and e["von"] - z[i - 1]["bis"] < 0.05 else None
        danach = i + 1 < len(z) and z[i + 1]["von"] - e["bis"] < 0.05
        r = min(RAMPE, (e["bis"] - e["von"]) / 2)
        start = (davor["faktor"], *grenzen(davor)) if davor else ganz
        p = weich((t - e["von"]) / r)
        if not danach and t > e["bis"] - r:
            start, p = ganz, weich((e["bis"] - t) / r)
        ergebnis = mische(start, ziel, p)
    return ergebnis


def mische(a, b, p):
    f = a[0] * (b[0] / a[0]) ** p                       # gleichmäßig empfundene Fahrt
    if abs(b[0] - a[0]) < 1e-6:
        q = p
    else:
        q = (1 / a[0] - 1 / f) / (1 / a[0] - 1 / b[0])  # Ausschnitt wandert geradlinig mit
    return f, a[1] + (b[1] - a[1]) * q, a[2] + (b[2] - a[2]) * q


def ein_aus(von, bis, t, ein=BLENDE, aus=BLENDE):
    n = (bis - von) / 2
    ein, aus = min(ein, n), min(aus, n)
    return weich(min((t - von) / ein if ein > 0 else 1, (bis - t) / aus if aus > 0 else 1))


def lauf(projekt, c, t):
    """Stand der Übergänge: (Deckkraft, seitlicher Versatz in Filmbreiten, sichtbar von, sichtbar bis, Anteil Schwarz)."""
    a, schub, von, bis, schwarz = 1.0, 0.0, 0.0, 1.0, 0.0
    art, dauer, nachbar = projekt.uebergang(c, True)
    if dauer > 0 and t < c["ab"] + dauer:
        p = weich((t - c["ab"]) / dauer)
        if art == "blende":
            a = p
        elif art == "schieben":
            schub = 1 - p
        elif art == "wischen":
            bis = p
        elif nachbar:                                       # erst wird der vorige schwarz, dann kommt dieser aus dem Schwarz
            a, schwarz = float(p >= 0.5), 2 - 2 * p
        else:
            schwarz = 1 - p
    art, dauer, nachbar = projekt.uebergang(c, False)
    if dauer > 0 and t > projekt.ende(c) - dauer:
        p = weich((projekt.ende(c) - t) / dauer)
        if art == "schieben":
            schub -= 1 - p
        elif art == "schwarz":
            schwarz = min(1.0, 2 - 2 * p) if nachbar else 1 - p
        elif nachbar:                                       # wird vom nächsten überdeckt
            pass
        elif art == "blende":
            a = min(a, p)
        else:
            von = 1 - p
    return a, schub, von, bis, max(0.0, min(1.0, schwarz))


def rundeck(cr, x, y, b, h, r):
    r = min(r, b / 2, h / 2)
    cr.new_sub_path()
    for cx, cy, w in ((x + b - r, y + r, -90), (x + b - r, y + h - r, 0), (x + r, y + h - r, 90), (x + r, y + r, 180)):
        cr.arc(cx, cy, r, math.radians(w), math.radians(w + 90))
    cr.close_path()


def farbe(hexwert, a=1.0):
    return (*(int(hexwert[i:i + 2], 16) / 255 for i in (1, 3, 5)), a)


AUSRICHTUNG = {"links": Pango.Alignment.LEFT, "mitte": Pango.Alignment.CENTER, "rechts": Pango.Alignment.RIGHT}


def textkasten(cr, e, B, H):
    """Layout, Lage des Texts im Kasten und Rechteck (x, y, b, h) eines Texts in Bildpunkten."""
    g = max(4, e["groesse"] * H)
    layout = PangoCairo.create_layout(cr)
    schrift = Pango.FontDescription(wert(e, "schrift"))
    schrift.set_absolute_size(g * Pango.SCALE)
    layout.set_font_description(schrift)
    layout.set_alignment(AUSRICHTUNG[wert(e, "ausrichtung")])
    layout.set_width(int(B * 0.92 * Pango.SCALE))
    layout.set_wrap(Pango.WrapMode.WORD_CHAR)
    text = e["text"] or " "
    layout.set_text(text, -1)
    if "\n" in text and wert(e, "zweite") != 1:
        klein = Pango.attr_size_new_absolute(int(max(3, g * wert(e, "zweite")) * Pango.SCALE))
        klein.start_index = len(text.split("\n")[0].encode()) + 1
        liste = Pango.AttrList()
        liste.insert(klein)
        layout.set_attributes(liste)
    r = layout.get_pixel_extents()[1]
    rand = e["groesse"] * H * 0.45
    tx, ty, b, h = rand, rand / 2, r.width + 2 * rand, r.height + rand
    if wert(e, "linie"):                                # Platz für die Zierlinie: neben dem Text, bei mittigem darunter
        platz = e["groesse"] * H * 0.3
        if wert(e, "ausrichtung") == "mitte":
            h += platz
        else:
            b += platz
            tx += platz if wert(e, "ausrichtung") == "links" else 0
    return layout, (tx - r.x, ty - r.y), rand, (e["x"] * B - b / 2, e["y"] * H - (h if e.get("untertitel") else h / 2), b, h)


def bildkasten(c, B, H):
    """Rechteck (x, y, b, h) eines Clips mit Bild; groesse 1 = passt gerade ganz in den Film."""
    b, h = (x * c["groesse"] for x in einpassen(c["seite"], B, H))
    if c.get("rund"):                                   # Kreis: quadratischer Ausschnitt, etwas größer
        b = h = h * 1.25
    return c["x"] * B - b / 2, c["y"] * H - h / 2, b, h


MESSEN = cairo.Context(cairo.ImageSurface(cairo.FORMAT_A8, 1, 1))


def kasten(cr, c, B, H):
    if c["art"] == "text":
        return textkasten(cr or MESSEN, c, B, H)[3]
    return hinweiskasten(c, B, H) if c["art"] == "hinweis" else bildkasten(c, B, H)


def abspann(cr, B, H, quellen, p):
    """Quellenhinweis am Filmende; p = Fortschritt 0–1."""
    cr.set_source_rgb(0, 0, 0)
    cr.rectangle(0, 0, B, H)
    cr.fill()
    a = weich(min(p, 1 - p) / 0.12)
    layout = PangoCairo.create_layout(cr)
    layout.set_alignment(Pango.Alignment.CENTER)
    layout.set_width(int(B * 0.86 * Pango.SCALE))
    layout.set_wrap(Pango.WrapMode.WORD_CHAR)
    layout.set_spacing(int(H * 0.012 * Pango.SCALE))
    groesse = 0.032
    while True:                                         # viele Quellen: kleiner, bis alles passt
        schrift = Pango.FontDescription("Inter")
        schrift.set_absolute_size(groesse * H * Pango.SCALE)
        layout.set_font_description(schrift)
        layout.set_text(tr("Quellen\n") + "\n".join(quellen), -1)
        if layout.get_pixel_size()[1] < H * 0.88 or groesse < 0.012:
            break
        groesse *= 0.9
    cr.move_to(B * 0.07, (H - layout.get_pixel_size()[1]) / 2)
    cr.set_source_rgba(1, 1, 1, a)
    PangoCairo.show_layout(cr, layout)


def sichtbar(c, b, h):
    """Zugeschnittener Teil (x, y, b, h) eines Clips mit den Maßen b × h."""
    l, r, o, u = (wert(c, k) for k in ("zl", "zr", "zo", "zu"))
    return l * b, o * h, max(1.0, (1 - l - r) * b), max(1.0, (1 - o - u) * h)


def ecke(c, b, h):
    """Eckenradius; ecken 1 = ganz rund."""
    return (1.0 if c.get("rund") else wert(c, "ecken")) * min(b, h) / 2


def filmzone(B, H, projekt, zeiger, q, ohne_zoom=False):
    """Der Teil von B × H, den zeichne_film() verändert (x, y, b, h), oder None. Meist nur ein Fleck um den Zeiger."""
    if any(e["art"] in ("pixel", "fokus") and e["von"] <= q < e["bis"] for e in projekt.effekte):
        return 0, 0, B, H
    w = projekt.werte
    if not w["zeiger_zeigen"] or not zeiger:
        return None
    f, zx, zy = (1.0, 0.5, 0.5) if ohne_zoom else zoom(projekt.effekte_bei(q), q)
    a = projekt.aufnahme(q)
    mx, my = B / a.b * f, H / a.h * f
    flecken = []                                        # in Punkten der Aufnahme: x, y, b, h
    if (ort := zeiger.ort(q)) and (bild := zeiger.bild(q)):
        flaeche, mass, hx, hy = bild
        m = mass * w["zeiger"]
        flecken.append((ort[0] - hx * m, ort[1] - hy * m, flaeche.get_width() * m, flaeche.get_height() * m))
    if w["klicks"] and (k := zeiger.klick(q)) and (wo := zeiger.ort(k[1])):
        r = 24 * max(1, w["zeiger"] * 0.8)
        flecken.append((wo[0] - r, wo[1] - r, 2 * r, 2 * r))
    if not flecken:
        return None
    x0 = max(0, math.floor(B / 2 + (min(s[0] for s in flecken) - zx * a.b) * mx) - 2)
    y0 = max(0, math.floor(H / 2 + (min(s[1] for s in flecken) - zy * a.h) * my) - 2)
    x1 = min(B, math.ceil(B / 2 + (max(s[0] + s[2] for s in flecken) - zx * a.b) * mx) + 2)
    y1 = min(H, math.ceil(H / 2 + (max(s[1] + s[3] for s in flecken) - zy * a.h) * my) + 2)
    return (x0, y0, x1 - x0, y1 - y0) if x1 > x0 and y1 > y0 else None


def zeichne_film(cr, B, H, projekt, zeiger, q, film, ohne_zoom=False, voll=None):
    """Verpixeln, Fokus und Zeiger über die Aufnahme zur Aufnahmezeit q. film: ihr Bild, nur zum Verpixeln nötig.
    voll: Nummer des Effekts, der gerade bearbeitet wird und deshalb nicht ein- oder ausgeblendet ist."""
    w, effekte = projekt.werte, [e for e in projekt.effekte_bei(q) if e["von"] <= q < e["bis"]]
    a = projekt.aufnahme(q)
    bb, bh = a.b, a.h
    cr.rectangle(0, 0, B, H)
    cr.clip()
    f, zx, zy = (1.0, 0.5, 0.5) if ohne_zoom else zoom(projekt.effekte_bei(q), q)
    m = B / bb * f
    cr.translate(B / 2, H / 2)
    cr.scale(m, H / bh * f)
    cr.translate(-zx * bb, -zy * bh)
    if film:
        for e in effekte:
            if e["art"] == "pixel":
                verpixeln(cr, film, e, bb, bh)
    ort = zeiger.ort(q) if zeiger else None
    for e in effekte:
        if e["art"] == "fokus" and ort:
            a = 1.0 if e["nr"] == voll else ein_aus(e["von"], e["bis"], q)
            cr.set_source_rgba(0, 0, 0, e["dunkel"] * a)
            cr.set_fill_rule(cairo.FILL_RULE_EVEN_ODD)
            cr.rectangle(0, 0, bb, bh)
            cr.new_sub_path()
            cr.arc(ort[0], ort[1], e["radius"] * bh, 0, 2 * math.pi)
            cr.fill()
            cr.set_fill_rule(cairo.FILL_RULE_WINDING)
    if w["zeiger_zeigen"] and zeiger:
        if w["klicks"] and (k := zeiger.klick(q)) and (wo := zeiger.ort(k[1])):
            p = k[0]
            cr.arc(wo[0], wo[1], (6 + 16 * (1 - (1 - p) ** 2)) * max(1, w["zeiger"] * 0.8), 0, 2 * math.pi)
            cr.set_source_rgba(0.04, 0.52, 1, 0.35 * (1 - p))
            cr.fill_preserve()
            cr.set_line_width(2)
            cr.set_source_rgba(0.04, 0.52, 1, 0.9 * (1 - p))
            cr.stroke()
        bild = zeiger.bild(q)
        if ort and bild:
            flaeche, mass, hx, hy = bild
            cr.save()
            cr.translate(*ort)
            cr.scale(mass * w["zeiger"], mass * w["zeiger"])
            cr.set_source_surface(flaeche, -hx, -hy)
            cr.get_source().set_filter(cairo.FILTER_GOOD)
            cr.paint()
            cr.restore()


def textlauf(projekt, c, t):
    """(Sekunden seit dem Anfang, Sekunden bis zum Ende, Verkürzung der Dauern), so lange ein Text kommt oder geht, sonst None."""
    if c["art"] != "text" or not (c.get("tb_ein") or c.get("tb_aus")):
        return None
    ein, aus = (wert(c, f"tb_{s}_dauer") if c.get(f"tb_{s}") else 0.0 for s in ("ein", "aus"))
    seit, rest = t - c["ab"], projekt.ende(c) - t
    kurz = min(1.0, projekt.laenge_von(c) / max(1e-6, ein + aus))
    return (seit, rest, kurz) if seit < ein * kurz or rest < aus * kurz else None


def textweg(e, H):
    """So weit reicht ein bewegter Text über seinen Kasten hinaus."""
    return H * e["groesse"] * (1 + max(wert(e, f"tb_{s}_weg") if e.get(f"tb_{s}") else 0 for s in ("ein", "aus")))


def textstuecke(layout, art):
    """[(von, bis)] der Stücke in Bytes, ohne Leerraum."""
    text = layout.get_text()
    if art == "ganz":
        return [(0, len(text.encode()))]
    if art == "wort":
        return [(len(text[:m.start()].encode()), len(text[:m.end()].encode())) for m in re.finditer(r"\S+", text)]
    if art == "zeile":
        return [(z.start_index, z.start_index + z.length) for z in layout.get_lines_readonly() if z.length]
    orte, i = {len(text.encode())}, layout.get_iter()       # Zeichen, wie man sie sieht: Verbundenes bleibt beisammen
    while True:
        orte.add(i.get_index())
        if not i.next_cluster():
            break
    orte, roh = sorted(orte), text.encode()
    return [(a, a + len(roh[a:b].rstrip())) for a, b in zip(orte, orte[1:]) if roh[a:b].strip()]


GRUPPEN = {}


def gruppen(layout):
    """[(Ort in Bytes, (x, y, b, h), Emoji)] der sichtbaren Zeichen. Emojis sind bunte Bilder, die Schriftfarbe blendet sie nicht aus."""
    aus, i, roh = [], layout.get_iter(), layout.get_text().encode()
    while True:
        ort = i.get_index()
        zeichen = roh[ort:ort + 7].decode(errors="ignore")[:2]
        r = i.get_cluster_extents()[1]
        aus.append((ort, [v / Pango.SCALE for v in (r.x, r.y, r.width, r.height)],
                    bool(zeichen) and (ord(zeichen[0]) >= 0x1F000 or unicodedata.category(zeichen[0]) == "So" or "\ufe0f" in zeichen)))
        if not i.next_cluster():
            return aus


def zeige_bewegt(cr, layout, e, H, x, y):
    """Der Text, während er kommt oder geht. Was steht, wird auf einmal gezeichnet, jedes bewegte Stück für sich."""
    seit, rest, kurz = e["lauf"]
    ganz, g = len(layout.get_text().encode()), e["groesse"] * H
    stand = {}                                              # Grenze oder Stück → was davon zu sehen ist
    for seite, zeit in (("ein", seit), ("aus", rest)):
        art, dauer = e.get(f"tb_{seite}"), wert(e, f"tb_{seite}_dauer") * kurz
        if not art or zeit >= dauer:
            continue
        stuecke = textstuecke(layout, art)
        je = 1 - wert(e, f"tb_{seite}_ueber")
        lang = dauer / (1 + (len(stuecke) - 1) * je)
        rx, ry = RICHTUNGEN[wert(e, f"tb_{seite}_richtung")]
        for i, ort in enumerate(stuecke):
            p = (zeit - (i if seite == "ein" else len(stuecke) - 1 - i) * lang * je) / lang
            weg = 1 - kurve(wert(e, f"tb_{seite}_kurve"), p) if seite == "ein" else kurve(wert(e, f"tb_{seite}_kurve"), 1 - p)
            a = 1 - weg if wert(e, f"tb_{seite}_blass") else float(p > 0)
            d = weg * g * wert(e, f"tb_{seite}_weg")
            stand[ort] = a, d * rx, d * ry
        break                                               # beides zugleich gibt es nicht, dafür sorgt kurz
    grund = layout.get_attributes()
    wofuer = layout.get_text(), layout.get_width(), H, *(wert(e, n) for n in ("schrift", "groesse", "zweite", "ausrichtung"))
    if wofuer not in GRUPPEN:                               # einmal je Text messen, nicht für jedes Bild
        if len(GRUPPEN) > 20:
            GRUPPEN.clear()
        GRUPPEN[wofuer] = gruppen(layout)
    orte = GRUPPEN[wofuer]

    def zeige(teile, a, dx=0, dy=0):
        liste, vorher = grund.copy() if grund else Pango.AttrList(), 0
        for von, bis in [*sorted(teile), (ganz, ganz)]:     # alles andere unsichtbar, so bleibt jeder Buchstabe genau an seiner Stelle
            if von > vorher:
                weg = Pango.attr_foreground_alpha_new(1)
                weg.start_index, weg.end_index = vorher, von
                liste.insert(weg)
            vorher = bis
        layout.set_attributes(liste)
        cr.save()
        if weg := [r for ort, r, bunt in orte if bunt and not any(von <= ort < bis for von, bis in teile)]:
            cr.set_fill_rule(cairo.FILL_RULE_EVEN_ODD)
            cr.rectangle(-1e5, -1e5, 2e5, 2e5)
            for rx, ry, rb, rh in weg:
                cr.rectangle(x + rx, y + ry, rb, rh)
            cr.clip()
        if a == 1 and not dx and not dy:
            cr.move_to(x, y)
            cr.set_source_rgba(*farbe(e["farbe"]))
            PangoCairo.show_layout(cr, layout)
            cr.restore()
            return
        kasten = [r for ort, r, _bunt in orte if teile[0][0] <= ort < teile[0][1]]
        links, oben = (min(r[k] for r in kasten) - g / 2 for k in (0, 1))              # nur dieses Stück, mit Luft für Überhänge
        rechts, unten = (max(r[k] + r[k + 2] for r in kasten) + g / 2 for k in (0, 1))
        cr.rectangle(x + links, y + oben, rechts - links, unten - oben)
        cr.clip()
        cr.push_group()                                     # erst fertig zeichnen, dann verschieben: Buchstaben selbst rasten auf ganze Bildpunkte ein
        cr.move_to(x, y)
        cr.set_source_rgba(*farbe(e["farbe"]))
        PangoCairo.show_layout(cr, layout)
        muster = cr.pop_group()
        cr.restore()                                        # der Ausschnitt gilt für den festen Platz, nicht für den verschobenen
        cr.save()
        cr.translate(dx, dy)
        cr.set_source(muster)
        cr.paint_with_alpha(a)
        cr.restore()
    if fest := [ort for ort, s in stand.items() if s == (1, 0, 0)]:
        zeige(fest, 1)
    for ort, s in stand.items():
        if s != (1, 0, 0) and s[0] > 0.002:
            zeige([ort], *s)


def zeichne_text(cr, e, B, H, a):
    layout, (tx, ty), rand, (x, y, b, h) = textkasten(cr, e, B, H)
    schrift = a
    if e.get("lauf"):                                       # Hintergrund und Zierlinie blenden am Anfang und am Ende einfach
        seit, rest, kurz = e["lauf"]
        for seite, zeit in (("ein", seit), ("aus", rest)):
            if e.get(f"tb_{seite}"):
                a *= weich(zeit / max(1e-6, min(BLENDE, wert(e, f"tb_{seite}_dauer") * kurz)))
    if e["grund"]:
        rundeck(cr, x, y, b, h, e["groesse"] * H * 0.35)
        von_selbst = "#000000" if sum(farbe(e["farbe"])[:3]) > 1.5 else "#ffffff"
        cr.set_source_rgba(*farbe(wert(e, "grundfarbe") or von_selbst, wert(e, "grunddeck") * a))
        cr.fill()
    if wert(e, "linie"):
        d = e["groesse"] * H * 0.11
        wo = wert(e, "ausrichtung")
        if wo == "mitte":
            cr.rectangle(x + rand, y + h - rand / 2 - d, b - 2 * rand, d)
        else:
            cr.rectangle(x + rand if wo == "links" else x + b - rand - d, y + rand / 2, d, h - rand)
        cr.set_source_rgba(*farbe(wert(e, "linienfarbe"), a))
        cr.fill()
    if e.get("lauf"):
        zeige_bewegt(cr, layout, e, H, x + tx, y + ty)
        return
    cr.move_to(x + tx, y + ty)
    cr.set_source_rgba(*farbe(e["farbe"], schrift))
    PangoCairo.show_layout(cr, layout)


def hinweiskasten(c, B, H):
    """Rechteck eines Hinweises; Pfeil und Linie sind so hoch wie die Pfeilspitze."""
    b, h = c["b"] * B, wert(c, "strich") * H * 5 if c["form"] in STRICHE else c["h"] * H
    return c["x"] * B - b / 2, c["y"] * H - h / 2, b, h


def zeichne_hinweis(cr, c, B, H):
    x, y, b, h = hinweiskasten(c, B, H)
    s = wert(c, "strich") * H
    cr.set_source_rgba(*farbe(wert(c, "farbe")))
    cr.set_line_width(s)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    cr.set_line_join(cairo.LINE_JOIN_ROUND)
    if c["form"] in STRICHE:
        m, ende = y + h / 2, x + b
        if c["form"] == "pfeil":
            spitze = min(s * 5, b * 0.7)
            cr.move_to(ende, m)
            for seite in (-1, 1):
                cr.line_to(ende - spitze, m + seite * spitze / 2)
            cr.close_path()
            cr.fill()
            ende -= spitze * 0.8
        cr.move_to(min(x + s / 2, ende), m)
        cr.line_to(ende if c["form"] == "pfeil" else max(x + s / 2, ende - s / 2), m)
        cr.stroke()
        return
    n = min(s, b / 2, h / 2)                            # der Strich liegt ganz im Rahmen
    if c["form"] == "rechteck":
        rundeck(cr, x + n / 2, y + n / 2, b - n, h - n, max(0.01, wert(c, "ecken") * min(b, h) / 2))
    else:
        cr.save()
        cr.translate(x + b / 2, y + h / 2)
        cr.scale(max(0.5, (b - n) / 2), max(0.5, (h - n) / 2))
        cr.arc(0, 0, 1, 0, 2 * math.pi)
        cr.restore()
    if wert(c, "gefuellt"):
        cr.fill_preserve()
    cr.set_line_width(n)
    cr.stroke()


GEZEICHNET = {"text": lambda cr, c, B, H: zeichne_text(cr, c, B, H, 1), "hinweis": zeichne_hinweis}


def verpixeln(cr, film, e, bb, bh):
    """Bereich unkenntlich machen: jedes Kästchen bekommt den echten Mittelwert, Einzelheiten sind im Export nicht mehr da."""
    b, h = e["b"] * bb, e["h"] * bh
    x, y = e["x"] * bb - b / 2, e["y"] * bh - h / 2
    kasten = max(14, bh / 45)
    n, k = max(1, round(b / kasten)), max(1, round(h / kasten))
    klein = cairo.ImageSurface(cairo.FORMAT_RGB24, n, k)
    c = cairo.Context(klein)
    c.scale(n / b, k / h)
    c.set_source_surface(film, -x, -y)
    c.get_source().set_filter(cairo.FILTER_GOOD)        # mittelt beim Verkleinern über alle Punkte
    c.get_source().set_extend(cairo.EXTEND_PAD)
    c.paint()
    cr.save()
    cr.rectangle(x, y, b, h)
    cr.clip()
    cr.translate(x, y)
    cr.scale(b / n, h / k)
    cr.set_source_surface(klein, 0, 0)
    cr.get_source().set_filter(cairo.FILTER_NEAREST)
    cr.get_source().set_extend(cairo.EXTEND_PAD)
    cr.paint()
    cr.restore()
