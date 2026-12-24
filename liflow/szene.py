"""Setzt ein fertiges Bild aus allen Clips zusammen. Vorschau und Export zeichnen beide hiermit: Was man sieht, kommt heraus."""
import gi
gi.require_version("Gdk", "4.0")
gi.require_version("Graphene", "1.0")
gi.require_version("Gsk", "4.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, Graphene, Gsk, Gtk  # noqa: E402,F401

from . import bild  # noqa: E402
from .projekt import wert  # noqa: E402

SCHWARZ = Gdk.RGBA(red=0, green=0, blue=0, alpha=1)


def rechteck(x, y, b, h):
    return Graphene.Rect().init(x, y, b, h)


def punkt(x, y):
    return Graphene.Point().init(x, y)


def farbmatrix(c):
    """Sättigung, Helligkeit und Kontrast als (Matrix, Versatz) oder None."""
    s, h, k = (wert(c, n) for n in ("saettigung", "helligkeit", "kontrast"))
    if s == h == k == 1:
        return None
    grau = (0.2126, 0.7152, 0.0722)
    m = [((1 - s) * grau[j] + (s if i == j else 0)) * h * k if i < 3 and j < 3 else float(i == j) for j in range(4) for i in range(4)]
    v = (1 - k) / 2
    return Graphene.Matrix().init_from_float(m), Graphene.Vec4().init(v, v, v, 0)


def lineare(farbe, toleranz, kante):
    """[(r, g, b, Versatz)]: lineare Funktionen einer Farbe. Ihr Produkt, jede auf 0 bis 1 begrenzt, sagt, wie sehr sie Hintergrund ist.
    Bei bunten Hintergründen zählt der Farbton, damit auch Schatten darauf verschwinden, bei Weiß, Grau und Schwarz die Nähe zur Farbe."""
    kante, grau = max(kante, 0.01), (0.2126, 0.7152, 0.0722)
    cb = [((j == 2) - grau[j]) / 1.8556 for j in range(3)]
    cr = [((j == 0) - grau[j]) / 1.5748 for j in range(3)]
    kb, kr = (sum(x * y for x, y in zip(farbe, z)) for z in (cb, cr))
    k = kb * kb + kr * kr
    if k > 0.01:
        u = [(cb[j] * kb + cr[j] * kr) / k for j in range(3)]           # 1 = so bunt wie der Hintergrund, 0 = grau
        v = [(cb[j] * kr - cr[j] * kb) / k for j in range(3)]           # Abweichung im Farbton
        return [(*((u[j] + z * v[j]) / kante for j in range(3)), (toleranz + kante - 1) / kante) for z in (1, -1)]
    aus, d, kante = [], 0.4 * toleranz, max(0.4 * kante, 0.01)
    for j in range(3):
        for z in (1, -1):                                   # nicht dunkler und nicht heller als erlaubt
            if 0 < farbe[j] - z * d < 1:
                aus.append((*(z / kante if i == j else 0.0 for i in range(3)), 1 + (d - z * farbe[j]) / kante))
    return aus


def gerechnet(knoten, spalten, versatz):
    """Knoten durch eine Farbmatrix. spalten[i]: Anteile von r, g, b am Ausgang i (r, g, b, a)."""
    snap = Gtk.Snapshot()
    m = [spalten[i][j] if j < 3 else 0.0 for j in range(4) for i in range(4)]
    snap.push_color_matrix(Graphene.Matrix().init_from_float(m), Graphene.Vec4().init(*versatz))
    snap.append_node(knoten)
    snap.pop()
    return snap.to_node()


def gemischt(anfang, unten, oben):
    """Zwei Knoten verbinden: anfang(snap) öffnet eine Maske oder Mischung."""
    snap = Gtk.Snapshot()
    anfang(snap)
    snap.append_node(unten)
    snap.pop()
    snap.append_node(oben)
    snap.pop()
    return snap.to_node()


def freigestellt(knoten, c):
    """Der Inhalt ohne seinen einfarbigen Hintergrund. Rechnet mit Farbmatrizen und Masken, das kann jede Grafikausgabe."""
    farbe, null, eins = bild.farbe(wert(c, "gs_farbe"))[:3], (0.0, 0.0, 0.0), None
    for *anteile, v in lineare(farbe, wert(c, "gs_toleranz"), wert(c, "gs_kante")) or [(*null, 1.0)]:
        teil = gerechnet(knoten, (null, null, null, anteile), (1, 1, 1, v))
        eins = gemischt(lambda s: s.push_mask(Gsk.MaskMode.ALPHA), eins, teil) if eins else teil
    d = max(range(3), key=lambda i: farbe[i])
    if wert(c, "gs_saum") and saumfarbe(farbe):             # Grün darf nirgends stärker sein als Rot und Blau: nimmt den Schimmer am Rand
        deckel = [gerechnet(knoten, [[float(i == d and j == k) for j in range(3)] if i < 3 else null for i in range(4)],
                            [float(i != d) for i in range(4)]) for k in range(3) if k != d]
        deckel = gemischt(lambda s: s.push_blend(Gsk.BlendMode.LIGHTEN), *deckel)
        knoten = gemischt(lambda s: s.push_blend(Gsk.BlendMode.DARKEN), knoten, deckel)
    return gemischt(lambda s: s.push_mask(Gsk.MaskMode.INVERTED_ALPHA), eins, knoten)


def saumfarbe(farbe):
    """Nur bei Grün und Blau; Rot steckt in jeder Haut."""
    r, g, b = farbe
    return max(g, b) > r + 0.15 and abs(g - b) > 0.1


def male(snap, B, H, projekt, zeiger, t, bilder, bearbeitet=None, ohne_zoom=False):
    """Das Bild zur Zeit t der Zeitachse im Rechteck B × H ab (0, 0).
    bearbeitet: Clip oder Effekt, der gerade eingestellt wird und deshalb nicht ein- oder ausgeblendet ist."""
    ganz = rechteck(0, 0, B, H)
    snap.push_clip(ganz)
    if projekt.abspann and t >= projekt.laenge:
        bild.abspann(snap.append_cairo(ganz), B, H, projekt.quellen(), (t - projekt.laenge) / projekt.abspann)
    else:
        snap.append_color(SCHWARZ, ganz)
        clips = projekt.sichtbare(t)
        bilder.beginne(clips)
        for c in clips:
            a, schub, von, bis, schwarz = bild.lauf(projekt, c, t)
            c = projekt.zur_zeit(c, t)
            if bearbeitet and c["nr"] == bearbeitet["nr"] and "ein_art" not in c and "aus_art" not in c:
                a = 1
            a *= wert(c, "deckkraft")
            if a > 0 and bis > von:
                snap.save()
                # Wer hinausgeschoben wird, reicht einen Bildpunkt unter den Nächsten: sonst scheint an der Naht der Grund durch
                snap.translate(punkt(schub * B + (min(1, -schub * B) if schub < 0 and projekt.uebergang(c, False)[2] else 0), 0))
                male_clip(snap, c, t, B, H, projekt, zeiger, bilder, a, bearbeitet, ohne_zoom, (von, bis), schwarz)
                snap.restore()
    snap.pop()


def male_clip(snap, c, t, B, H, projekt, zeiger, bilder, a, bearbeitet, ohne_zoom, teil=(0, 1), schwarz=0):
    gezeichnet = bild.GEZEICHNET.get(c["art"])
    textur = None if gezeichnet else bilder.textur(c, t)
    if not gezeichnet and not textur:
        return
    x, y, b, h = bild.kasten(None, c, B, H)
    snap.save()
    snap.translate(punkt(x + b / 2, y + h / 2))
    if wert(c, "dreh"):
        snap.rotate(wert(c, "dreh"))
    snap.translate(punkt(-b / 2, -h / 2))
    frei = not gezeichnet and wert(c, "gs_farbe") and bilder.roh != c["nr"]
    if gezeichnet or frei:                              # hier wäre Schwarz ein Kasten
        a, schwarz = a * (1 - schwarz), 0
    if a < 1:
        snap.push_opacity(a)
    if teil != (0, 1):                                  # Wischen: nur ein Streifen; zur fertigen Seite hin auch der Schatten
        l, r = (-B if teil[0] == 0 else teil[0] * b), (b + B if teil[1] == 1 else teil[1] * b)
        snap.push_clip(rechteck(l, -H, r - l, h + 2 * H))
    if gezeichnet:
        mehr = 2
        if lauf := bild.textlauf(projekt, c, t):
            c, mehr = {**c, "lauf": lauf}, 2 + bild.textweg(c, H)
        cr = snap.append_cairo(rechteck(-mehr, -mehr, b + 2 * mehr, h + 2 * mehr))
        cr.translate(-x, -y)
        gezeichnet(cr, c, B, H)
    else:
        sx, sy, sb, sh = bild.sichtbar(c, b, h)
        rand = Gsk.RoundedRect()
        rand.init_from_rect(rechteck(sx, sy, sb, sh), bild.ecke(c, sb, sh))
        if wert(c, "schatten") and not frei:
            snap.append_outset_shadow(rand, Gdk.RGBA(red=0, green=0, blue=0, alpha=wert(c, "s_deck")), 0, wert(c, "s_abstand") * H, 0,
                                      wert(c, "s_weich") * H)
        snap.push_rounded_clip(rand)
        if m := farbmatrix(c):
            snap.push_color_matrix(*m)
        weich = wert(c, "unscharf") * H
        if frei or weich or wert(c, "spiegel_h") or wert(c, "spiegel_v"):
            eigen = Gtk.Snapshot()
            eigen.translate(punkt(b * wert(c, "spiegel_h"), h * wert(c, "spiegel_v")))
            eigen.scale(-1 if wert(c, "spiegel_h") else 1, -1 if wert(c, "spiegel_v") else 1)
            inhalt(eigen, c, t, b, h, textur, projekt, zeiger, bilder, bearbeitet, ohne_zoom)
            knoten = eigen.to_node()
            if frei:
                knoten = freigestellt(knoten, c)
            if weich:
                snap.push_blur(weich)
                if not frei:                            # etwas größer darunter, sonst würde der Rand durchsichtig
                    snap.save()
                    snap.translate(punkt(b / 2, h / 2))
                    snap.scale(1 + 4 * weich / b, 1 + 4 * weich / h)
                    snap.translate(punkt(-b / 2, -h / 2))
                    snap.append_node(knoten)
                    snap.restore()
            snap.append_node(knoten)
            if weich:
                snap.pop()
        else:
            inhalt(snap, c, t, b, h, textur, projekt, zeiger, bilder, bearbeitet, ohne_zoom)
        if m:
            snap.pop()
        if schwarz > 0:
            snap.append_color(Gdk.RGBA(red=0, green=0, blue=0, alpha=schwarz), rechteck(0, 0, b, h))
        snap.pop()
    if teil != (0, 1):
        snap.pop()
    if a < 1:
        snap.pop()
    snap.restore()


def lage(c, t, b, h, tb, th, projekt, ohne_zoom):
    """Wo das Bild (tb × th) im Kasten b × h liegt: (x, y, Breite, Höhe)."""
    f, zx, zy = 1.0, 0.5, 0.5
    if c["art"] == "film" and not ohne_zoom:
        q = projekt.quellzeit(c, t)
        f, zx, zy = bild.zoom(projekt.effekte_bei(q), q)
    kb, kh = b * f, h * f
    if c["art"] == "kamera":                            # füllt ihren Rahmen
        m = max(b / tb, h / th)
        kb, kh = tb * m, th * m
    return b / 2 - zx * kb, h / 2 - zy * kh, kb, kh


def inhalt(snap, c, t, b, h, textur, projekt, zeiger, bilder, bearbeitet, ohne_zoom):
    tb, th = textur.get_width(), textur.get_height()
    x, y, kb, kh = lage(c, t, b, h, tb, th, projekt, ohne_zoom)
    q = projekt.quellzeit(c, t) if c["art"] == "film" else None
    if c["art"] == "kamera":                            # gespiegelt, wie man sich selbst kennt
        snap.save()
        snap.translate(punkt(b, 0))
        snap.scale(-1, 1)
    filt = Gsk.ScalingFilter.LINEAR if kb > tb * 0.6 else Gsk.ScalingFilter.TRILINEAR
    snap.append_scaled_texture(textur, filt, rechteck(x, y, kb, kh))
    if c["art"] == "kamera":
        snap.restore()
    elif c["art"] == "film":
        pixel = any(e["art"] == "pixel" and e["von"] <= q < e["bis"] for e in projekt.effekte)
        if zone := bild.filmzone(b, h, projekt, zeiger, q, ohne_zoom):
            bild.zeichne_film(snap.append_cairo(rechteck(*zone)), b, h, projekt, zeiger, q, bilder.bild(c, t) if pixel else None, ohne_zoom,
                              bearbeitet["nr"] if bearbeitet else None)


class Zeichner:
    """Zeichnet Bilder außerhalb eines Fensters, für den Export."""

    def __init__(self, B, H):
        self.B, self.H = B, H
        Gtk.init_check()
        schirm = Gdk.Display.get_default()
        self.renderer = None
        if schirm:
            try:
                r = Gsk.GLRenderer()
                r.realize_for_display(schirm)
                self.renderer = r
            except Exception:                           # ohne brauchbare Grafikkarte: langsamer, aber dasselbe Bild
                pass
        if not self.renderer:
            self.renderer = Gsk.CairoRenderer()
            self.renderer.realize(None)

    def bild(self, *arg):
        """Bildpunkte (BGRx) des fertigen Bilds."""
        snap = Gtk.Snapshot()
        male(snap, self.B, self.H, *arg)
        textur = self.renderer.render_texture(snap.to_node(), rechteck(0, 0, self.B, self.H))
        laden = Gdk.TextureDownloader.new(textur)
        laden.set_format(Gdk.MemoryFormat.B8G8R8X8)
        daten, zeile = laden.download_bytes()
        daten = daten.get_data()
        n = self.B * 4
        return daten if zeile == n else b"".join(daten[i * zeile:i * zeile + n] for i in range(self.H))

    def zu(self):
        self.renderer.unrealize()
