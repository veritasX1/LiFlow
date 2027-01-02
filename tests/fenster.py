"""Ablauf durch das Schnittfenster (wird von fenster.sh in einer unsichtbaren Sitzung gestartet)."""
import copy
import json
import subprocess
import os
import sys
import threading
import time
import traceback
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent.parent)]
import hilfe  # noqa: E402

from liflow.i18n import SPRACHE, tr, zahl
from liflow.app import App  # noqa: E402
from gi.repository import Adw, Gdk, GLib, Graphene, Gsk, Gtk, Pango  # noqa: E402


BILDER = Path(os.environ["BILDER"])
assert "lf." in os.environ["WAYLAND_DISPLAY"], "nur in der unsichtbaren Sitzung"


def zeichnung(w):
    """(Knoten, Breite, Höhe) des Fensters oder eines Teils davon."""
    for _i in range(200):                               # ohne Aufbau des Fensters gibt es noch nichts zu zeichnen
        b, h = w.get_width(), w.get_height()
        s = Gtk.Snapshot()
        Gtk.WidgetPaintable.new(w).snapshot(s, b, h)
        if knoten := s.to_node():
            return knoten, b, h
        GLib.MainContext.default().iteration(False)
        time.sleep(0.01)
    raise AssertionError("zwei Sekunden lang nichts zu zeichnen")


def foto(w, name):
    knoten, b, h = zeichnung(w)
    t = w.get_native().get_renderer().render_texture(knoten, Graphene.Rect().init(0, 0, b, h))
    t.save_to_png(str(BILDER / f"{name}.png"))
    return t


def strich_stimmt(e):
    """Steht der Abspielzeiger im gezeichneten Fenster dort, wo der Film gerade ist?"""
    t, z = foto(e, "strich"), e.zeitleiste
    lader = Gdk.TextureDownloader.new(t)
    lader.set_format(Gdk.MemoryFormat.R8G8B8A8)
    daten, zeile = lader.download_bytes()
    daten = daten.get_data()
    y = int(z.compute_point(e, Graphene.Point().init(0, z.oben() + 9))[1].y)
    rot = [x for x in range(t.get_width()) if daten[y * zeile + 4 * x] > 240 and 55 < daten[y * zeile + 4 * x + 1] < 85 and 45 < daten[y * zeile + 4 * x + 2] < 75]
    soll = z.compute_point(e, Graphene.Point().init(z.x(e.spieler.t), 0))[1].x
    assert rot and abs(rot[len(rot) // 2] - soll) < 3, ("Abspielzeiger", rot[:1], soll)


def zeitwert(gut, werte):
    """Geschwindigkeit zählt nur auf einem ruhigen Rechner."""
    stau = max(float(open(f"/proc/pressure/{a}").readline().split("avg10=")[1].split()[0]) for a in ("io", "memory"))
    if not gut and (os.getloadavg()[0] > 4 or stau > 5):    # wartet ständig auf die Platte, etwa weil der Speicher voll ist
        print("  NICHT GEWERTET, der Rechner ist beschäftigt:", werte)
        return
    assert gut, werte


def warte_auf(fertig, hoechstens=3000):
    """Wartet auf ein Ergebnis statt auf eine feste Zeit: der Rechner kann nebenher beschäftigt sein."""
    ende = time.monotonic() + hoechstens / 1000
    yield 200
    while not fertig() and time.monotonic() < ende:
        yield 50


def ablauf(app, ordner):
    e = app.oeffne(ordner)
    yield 1500
    p, z, lw = e.p, e.zeitleiste, e.leinwand
    for _i in range(20):
        if e.teiler.get_height() - e.teiler.get_position() > 200:
            break
        yield 200
    print(tr("Fenster"), e.get_height(), "Zeitachse", e.teiler.get_height() - e.teiler.get_position(), "nach", 1500 + _i * 200, "ms")
    foto(e, "1-altes-projekt")
    assert e.teiler.get_height() - e.teiler.get_position() > 200, "Zeitachse zu niedrig"
    if os.environ.get("PROJEKT"):                           # nur öffnen und messen
        yield from messen(e)
        e.close()
        yield 300
        return
    from liflow.medien import Bildquellen
    from liflow.szene import Zeichner
    assert len(p.spuren) == 7, p.spuren
    adj = e.rollen.get_vadjustment()
    adj.set_value(adj.get_upper())
    yield 300
    foto(e, "5-unten")
    adj.set_value(0)

    def clip(art):
        return next(c for c in p.clips if c["art"] == art)

    def mitte(c):
        k = next(k for k in z.clipkaesten() if k[0] is c)
        return k[1] + k[3] / 2, k[2] + 24

    def ziehe(w, von, dx, dy):
        w.zieh_an(None, *von)
        w.zieh(None, dx / 2, dy / 2)
        w.zieh(None, dx, dy)
        w.zieh_aus()

    # Miniaturen: für Aufnahme, Kamera, Video und Bild; die Aufnahme zeigt an verschiedenen Stellen Verschiedenes
    for _i in range(40):
        if len(z.bilder.fertig) == 4 and all(liste for _s, liste in z.bilder.fertig.values()) and not z.bilder.prozesse:
            break
        yield 100
    assert len(z.bilder.fertig) == 4, z.bilder.fertig.keys()
    liste = z.bilder.fertig[p.film, 0][1]
    assert abs(len(liste) - 12) <= 1 and bytes(liste[0].get_data()) != bytes(liste[6].get_data()), len(liste)
    e.waehle(("clip", clip("film")["nr"]))
    e.aendere(clip("film"), "marke", "#3fc62b")
    yield 200
    foto(e, "6-miniaturen")
    e.widerrufen()
    assert "marke" not in clip("film")

    # Vorschau gegen Export an mehreren Stellen
    k, m = clip("kamera"), clip("bild")
    vorher = copy.deepcopy(p.stand())

    def pruefe_gleich(t):
        """Die Vorschau zeigt dasselbe wie der Export in derselben Größe."""
        knoten = zeichnung(lw)[0]
        X, Y, B, H = lw.kasten()
        vor = e.get_renderer().render_texture(knoten, Graphene.Rect().init(X, Y, int(B), int(H)))
        laden = Gdk.TextureDownloader.new(vor)
        laden.set_format(Gdk.MemoryFormat.B8G8R8X8)
        a, zeile = laden.download_bytes()
        a = a.get_data()
        q, z = Bildquellen(p), Zeichner(int(B), int(H))
        b = z.bild(p, e.zeiger, t, q)
        z.zu()
        q.zu()
        summe = n = 0
        for y in range(4, int(H) - 4, 7):
            for x in range(4, int(B) - 4, 5):
                i, j = y * zeile + x * 4, (y * int(B) + x) * 4
                summe += sum(abs(a[i + k] - b[j + k]) for k in range(3)) / 3
                n += 1
        print(f"Vorschau/Export bei {t}: mittlere Abweichung {summe / n:.2f} von 255")
        assert summe / n < 4
    e.waehle(None)
    for t, werte in ((0.5, {}), (1.5, {}), (3.7, {}), (1.0, {"dreh": 30, "deckkraft": 0.6, "schatten": True, "saettigung": 0.3, "kontrast": 1.4,
                                                          "ecken": 0.5, "zl": 0.2})):
        k.update(werte)
        m.update(werte)
        e.gehe(t)
        yield 250
        pruefe_gleich(t)
    foto(e, "7-bildwerte")
    p._setze(vorher)

    # Rechte Leiste
    ins = e.inspektor

    def felder(w=None):
        w = w or ins.inhalt
        k = w.get_first_child()
        while k:
            if hasattr(k, "setze"):
                yield k.get_first_child().get_label(), k
            yield from felder(k)
            k = k.get_next_sibling()

    def feld(name):
        return next(k for n, k in felder() if n == name)
    ins.reiter.set_active_name("zeiger")
    e.waehle(("clip", clip("film")["nr"]))
    assert ins.reiter.get_active_name() == "video"
    e.waehle(("clip", clip("ton")["nr"]))
    assert ins.reiter.get_active_name() == "ton"
    e.waehle(("clip", clip("film")["nr"]))
    assert ins.reiter.get_active_name() == "ton" and [n for n, _k in felder()].count(tr("Lautstärke")) == 2       # bleibt beim Ton der Aufnahme
    ins.reiter.set_active_name("video")
    e.waehle(("clip", clip("bild")["nr"]))
    f = feld(tr("Drehung"))
    f.feld.set_text("22,5")
    f.feld.emit("activate")
    assert clip("bild")["dreh"] == 22.5 and f.schieber.get_value() == 22.5 and f.feld.get_text() == zahl("22.5°"), f.feld.get_text()
    f.feld.set_text("Unsinn")
    f.feld.emit("activate")
    assert clip("bild")["dreh"] == 22.5 and f.feld.get_text() == zahl("22.5°")
    f.get_first_child().zuruecksetzen()
    assert clip("bild")["dreh"] == 0
    f = feld(tr("Größe"))
    f.feld.set_text("250")
    f.feld.emit("activate")
    assert clip("bild")["groesse"] == 2.5                   # eintippen geht über das Ende des Schiebers hinaus
    ins.offen |= {tr("Beschneiden"), tr("Schlagschatten")}
    ins.fuelle()
    feld(tr("Links")).setze(0.7)
    feld(tr("Rechts")).setze(0.7)
    assert abs(clip("bild")["zr"] - 0.28) < 1e-6            # es bleibt immer etwas übrig
    yield 200
    foto(e, "8-leiste")
    while p.zurueck:
        e.widerrufen()
    for name in ("video", "ton", "zeiger", "effekte", "text", "hinweis", "medien"):        # jeder Reiter ohne und mit Auswahl
        for wahl in [None, ("effekt", p.effekte[0]["nr"])] + [("clip", c["nr"]) for c in p.clips[:3]]:
            e.waehle(wahl)
            ins.reiter.set_active_name(name)
    e.waehle(None)

    # Aufnahmeknopf direkt rechts neben Wiedergabe, er öffnet das Aufnahmefenster
    leiste = e.abspielleiste
    assert leiste.spiel.get_next_sibling() is leiste.aufnahme and leiste.aufnahme.get_icon_name() == "media-record-symbolic"
    gerufen, echt = [], app.zeige_start
    app.zeige_start = gerufen.append
    leiste.aufnahme.emit("clicked")
    app.zeige_start = echt
    assert gerufen == [e], gerufen
    # Abspielleiste
    from liflow.abspielleiste import dauer, zeitmarke
    assert zeitmarke(3723.5, 60) == ("01:02:03", "30") and zeitmarke(1 / 60, 60) == ("00:00:00", "01")
    assert SPRACHE != "de" or (dauer(25.44), dauer(232), dauer(59.97), dauer(3900)) == ("25,4 s", "3 Min. 52 s", "1 Min. 0 s", "1 Std. 5 Min.")
    assert SPRACHE != "de" or e.dauer.get_label() == "Länge: 8,5 s"
    e.waehle(("clip", clip("film")["nr"]))
    assert SPRACHE != "de" or e.dauer.get_label() == "Auswahl: 3,0 s von 8,5 s", e.dauer.get_label()
    e.waehle(None)
    e.gehe(0.5)
    e.spielen()
    while not e.spieler.laeuft:
        yield 50
    yield 700
    assert all(0.3 < w <= 1 for w in e.abspielleiste.pegel.werte), e.abspielleiste.pegel.werte
    foto(e, "9-abspielen")
    e.halt()
    yield 1500
    assert e.abspielleiste.pegel.werte == [0, 0]

    # Spurköpfe: ausblenden, stumm, Höhe, Reihenfolge, widerrufen
    ko = e.koepfe
    assert ko.get_width() < 90, ko.get_width()
    stand = copy.deepcopy(p.stand())
    kam, ton = clip("kamera")["spur"], clip("ton")["spur"]
    ko.koepfe[kam].get_first_child().set_active(True)
    assert "kamera" not in [c["art"] for c in p.sichtbare(1)] and ko.spur(kam)["aus"]
    vor = e.spieler._kennung()
    ko.koepfe[ton].get_first_child().get_next_sibling().set_active(True)
    assert e.spieler._kennung() != vor and ko.spur(ton)["stumm"]
    assert not ko.koepfe[kam].get_first_child().get_next_sibling().get_sensitive()      # Kamera hat keinen Ton

    class Geste:
        def set_state(self, _s):
            pass
    y0 = z.spur_y(2)
    ko.zieh_an(Geste(), kam, 30, 46)
    ko.zieh(20)
    ko.zieh(40)
    ko.zieh_aus()
    assert ko.spur(kam)["hoehe"] == 88 and z.spur_y(2) == y0 + 40
    yield 300
    foto(e, "10-spurkoepfe")
    i = [s["nr"] for s in p.spuren].index(kam)
    ko.zieh_an(Geste(), kam, 65, 20)
    ko.zieh(z.spur_y(3) + 40 - z.spur_y(i) - 20)
    ko.zieh_aus()
    assert [s["nr"] for s in p.spuren].index(kam) == 3, p.spuren
    n = len(p.zurueck)
    ko.zieh_an(Geste(), kam, 65, 20)
    ko.zieh(5)
    ko.zieh_aus()
    assert len(p.zurueck) == n == 4
    for _i in range(4):
        e.widerrufen()
    assert p.stand() == stand
    adj = e.rollen.get_vadjustment()
    adj.set_value(100)
    yield 200
    foto(e, "11-gerollt")
    adj.set_value(0)

    # Schalter in der Fußleiste
    from liflow import einstellungen
    schalter, k = [], e.massstab.get_next_sibling()
    while k:
        if isinstance(k, Gtk.ToggleButton):
            schalter.append(k)
        k = k.get_next_sibling()
    stand, n = copy.deepcopy(p.stand()), len(p.zurueck)
    c = clip("bild")
    kante = clip("video")["ab"]
    versatz = kante - p.ende(c) + 4 / z.massstab()                                    # 4 Punkte hinter der Kante: rastet ein
    for an in (True, False):
        schalter[1].set_active(an)
        ziehe(z, mitte(c), versatz * z.massstab(), 0)
        c = p.clip(c["nr"])
        d = abs(p.ende(c) - kante) * z.massstab()
        assert d < 0.01 if an else abs(d - 4) < 0.2, (an, d)
        e.widerrufen()
        c = clip("bild")
    schalter[1].set_active(True)
    schalter[0].set_active(False)
    e.lookup_action("bildrate").activate(GLib.Variant("s", "25"))
    yield 200
    assert p.werte["fps"] == 25 and e.raten_knopf.get_label() == "25" and not einstellungen.WERTE["miniaturen"]
    foto(e, "17-schalter")
    schalter[0].set_active(True)
    e.widerrufen()
    assert p.stand() == stand and e.raten_knopf.get_label() == "60" and len(p.zurueck) == n

    # Einstellungen: Adresse des Heimservers
    from liflow.medienfenster import Einstellungen
    d = Einstellungen()
    d.present(e)
    d.server.set_text("server.test")
    assert d.adresse() and einstellungen.WERTE["server"] == "https://server.test:8796"
    d.server.set_text("a b")
    assert not d.adresse() and einstellungen.WERTE["server"] == "https://server.test:8796"
    yield 1500
    foto(e, "18-einstellungen")
    from unittest import mock
    from liflow import bestandteile
    pakete = [p for _n, _z, l in bestandteile.liste() for p in l]
    d.teile.emit("activated")
    da = lambda: zeilen(d, pakete)
    yield from warte_auf(lambda: len(da()) == len(pakete), 5000)
    assert [z.get_title() for z in da()] == pakete, [z.get_title() for z in da()]                # ein Foto allein beweist die Seite nicht
    yield 600
    geoeffnet = []
    with mock.patch.object(Gtk.FileLauncher, "new", lambda datei: mock.Mock(launch=lambda *_a: geoeffnet.append(datei.get_path()))):
        for reihe in da():
            reihe.emit("activated")
    assert geoeffnet == [str(t) for p in pakete if (t := bestandteile.lizenztext(p))], geoeffnet
    foto(e, "18-bestandteile")
    d.pop_subpage()
    yield 400
    d.server.set_text("")
    assert not d.adresse() and einstellungen.WERTE["server"] == "" and "Openverse" in d.netz.get_subtitle()       # leer: direkte Suche
    foto(e, "18b-direkt")
    d.force_close()
    yield 300

    # Medien ohne Heimserver: nichts geht ins Netz, bevor man selbst sucht und einmal zugestimmt hat
    from liflow import frei, quellen
    from liflow.medienfenster import Medienfenster
    with mock.patch.object(quellen, "_json", return_value={}) as netz, mock.patch.object(quellen, "abruf", side_effect=OSError) as laden:
        m = Medienfenster(e)
        m.present(e)
        for art, _name in frei.ARTEN:
            m.arten.set_active_name(art)
            yield 100
        assert m.info.get_label() == tr("Gib einen Suchbegriff ein oder wähle ein Thema.")
        for antwort in ("nein", "ja"):
            m.themen.get_first_child().emit("clicked")
            yield 500
            assert not netz.called and m.frage.get_mapped()
            if antwort == "nein":
                foto(e, "18c-frage")
            m.frage.emit("response", antwort)
            m.frage.force_close()
            yield 500
            assert netz.called == (antwort == "ja") == (einstellungen.WERTE["direkt_gefragt"] == 2)
        n, frage = netz.call_count, m.frage
        m.feld.set_text("wald")
        m.arten.set_active_name("bild")
        yield 300
        assert netz.call_count == n                     # auch nach der Zustimmung sucht der Wechsel der Art nicht von selbst
        m.feld.emit("activate")
        yield 500
        assert netz.call_count > n and m.frage is frage and not laden.called
        n, d = netz.call_count, Einstellungen()         # der Schalter wirkt sofort auf die offene Suche
        d.sensibel.set_active(True)
        yield 500
        assert einstellungen.WERTE["sensibel"] and any("mature=true" in a.args[0] for a in netz.call_args_list[n:]), netz.call_args_list[n:]
        d.sensibel.set_active(False)
        m.force_close()
        einstellungen.setze("server", "https://server.test:8796")
        with mock.patch.object(frei, "suche", return_value=[]) as s:
            m = Medienfenster(e)                        # mit Heimserver wie bisher sofort das erste Thema
            yield 300
            assert s.called
        einstellungen.setze("server", "")
        yield 300

    # Vorschaugröße und Format
    stand, n = copy.deepcopy(p.stand()), len(p.zurueck)
    e.gehe(0.5)
    passt = e.mass_knopf.get_label()
    e.lookup_action("vorschau").activate(GLib.Variant("s", "200"))
    yield 200
    X, Y, B, H = lw.kasten()
    assert e.mass_knopf.get_label() == "200 %" and abs(B - 2 * p.breite) < 0.01 and lw.waag.get_upper() > lw.waag.get_page_size()
    assert abs(X + B / 2 - lw.get_width() / 2) < 1                                    # die Mitte bleibt in der Mitte
    x0, y0 = 300, 120
    ort = (x0 - X) / B, (y0 - Y) / H
    lw.setze_mass(1.0, (x0, y0))
    X, Y, B, H = lw.kasten()
    assert abs((x0 - X) / B - ort[0]) < 0.01, "Punkt unter der Maus ist gewandert"

    class Rad:
        def __init__(self, einheit):
            self.get_unit = lambda: einheit
            self.get_current_event_state = lambda: Gdk.ModifierType.CONTROL_MASK

    lw.setze_mass(0.5)
    lw.rad(Rad(Gdk.ScrollUnit.WHEEL), 0, -1)
    assert abs(lw.mass - 0.55) < 1e-6
    lw.setze_mass(0.5)
    for _i in range(10):
        lw.rad(Rad(Gdk.ScrollUnit.SURFACE), 0, -6)                                     # Trackpad: 60 Punkte Weg
    assert 0.65 < lw.mass < 0.8, lw.mass

    class Finger:
        def get_bounding_box_center(self):
            return True, 300, 120
    lw.vor_zug = 0.5
    lw.auf_zu(Finger(), 1.5)
    assert abs(lw.mass - 0.75) < 1e-6
    lw.auf_zu(Finger(), 100)
    assert abs(lw.mass * lw.get_scale_factor() - 4) < 1e-6
    e.lookup_action("vorschau").activate(GLib.Variant("s", "200"))
    lw.waag.set_value(1e9)
    yield 200
    foto(e, "14-gross")
    e.lookup_action("vorschau").activate(GLib.Variant("s", "0"))
    yield 100
    assert e.mass_knopf.get_label() == passt
    e.waehle(None)                                          # sonst steht der blaue Rahmen im Bildvergleich
    e.lookup_action("format").activate(GLib.Variant("s", "9:16"))
    yield 300
    assert p.format() == "9:16" and e.lookup_action("format").get_state().get_string() == "9:16"
    foto(e, "15-hochformat")
    pruefe_gleich(0.5)
    vor = copy.deepcopy(p.stand())
    e.lookup_action("format").activate(GLib.Variant("s", "frei"))
    yield 200
    assert p.breite == p.aufnahme_b and not e.inspektor.get_sensitive()
    x, y, b, h = lw.schnittrahmen()
    lw.zieh_an(None, x + b, y + h)
    lw.zieh(None, 80, -40)
    lw.zieh_aus()
    yield 200
    foto(e, "16-frei")
    rahmen = list(lw.schnitt)
    e.schnitt_ende(False)
    assert p.stand() == vor
    e.format_waehlen("frei")
    lw.setze_schnitt(rahmen)
    e.schnitt_ende(True)
    assert p.werte["leinwand"] == rahmen and p.format() == "frei" and e.inspektor.get_sensitive()
    e.widerrufen()
    assert p.stand() == vor
    e.widerrufen()
    assert p.stand() == stand and len(p.zurueck) == n

    # Titel wie in der Vorlage und Hinweise
    stand = copy.deepcopy(p.stand())
    e.gehe(1.2)
    n = len(p.zurueck)
    e.werkzeug("text")
    c = p.clip(e.auswahl[1])
    e.textfeld.get_buffer().set_text("METAL WORKING\nTUTORIAL 3")
    c.update(schrift="DejaVu Sans Condensed Bold", ausrichtung="links", zweite=0.5, grund=False, linie=True, x=0.3, y=0.8, groesse=0.12)
    e.geaendert()
    ins.fuelle()
    from liflow import bild as zb
    links = zb.kasten(None, c, p.breite, p.hoehe)[0]
    e.textfeld.get_buffer().set_text("METAL WORKING II\nTUTORIAL 3")
    assert abs(zb.kasten(None, c, p.breite, p.hoehe)[0] - links) < 0.01             # linker Rand bleibt stehen
    ins.schriftknopf.set_font_desc(Pango.FontDescription("DejaVu Serif Bold 20"))
    assert c["schrift"] == "DejaVu Serif Bold", c["schrift"]
    c["schrift"] = "DejaVu Sans Condensed Bold"
    yield 300
    foto(e, "12-titel")
    yield 900
    foto(e, "12b-titel")
    e.gehe(2)
    e.waehle(None)
    yield 200
    pruefe_gleich(2)
    e.werkzeug("hinweis")
    h = p.clip(e.auswahl[1])
    assert h["form"] == "pfeil" and ins.reiter.get_active_name() == "hinweis"
    X, Y, B, H = lw.kasten()

    def enden():
        g = lw.griffe("clip", h, lw.rechteck("clip", h))
        return g["anfang"], g["groesse"]
    (ax, ay), (sx, sy) = enden()
    ziehe(lw, (sx, sy), X + 0.6 * B - sx, Y + 0.3 * H - sy)                           # die Spitze genau auf eine Stelle setzen
    a, s = enden()
    assert abs(s[0] - X - 0.6 * B) < 0.5 and abs(s[1] - Y - 0.3 * H) < 0.5 and abs(a[0] - ax) < 0.5 and abs(a[1] - ay) < 0.5, (a, s)
    ziehe(lw, a, X + 0.8 * B - a[0], Y + 0.6 * H - a[1])
    a, s = enden()
    assert abs(s[0] - X - 0.6 * B) < 0.5 and abs(a[1] - Y - 0.6 * H) < 0.5, (a, s)
    e.neuer_hinweis("rechteck")
    k = p.clip(e.auswahl[1])
    k.update(x=0.6, y=0.3, b=0.2, h=0.25, dreh=0)
    e.waehle(None)
    assert lw.treffer(X + 0.6 * B, Y + 0.3 * H)[2] is not k and lw.treffer(X + 0.502 * B, Y + 0.3 * H)[2] is k
    e.waehle(("clip", k["nr"]))
    yield 300
    foto(e, "13-hinweise")
    e.gehe(3)
    e.waehle(None)
    yield 200
    pruefe_gleich(3)
    p._setze(stand)
    del p.zurueck[n:]
    e.waehle(None)
    e.geaendert()

    # Schneiden mit Tasten, Bereich, Mehrfachauswahl, Kopieren
    stand, n = copy.deepcopy(p.stand()), len(p.zurueck)

    def taste(k, strg=False, gross=False):
        mod = (Gdk.ModifierType.CONTROL_MASK if strg else 0) | (Gdk.ModifierType.SHIFT_MASK if gross else 0)
        assert e.taste(None, Gdk.keyval_from_name(k), 0, Gdk.ModifierType(mod)), k

    class Maus:
        def __init__(self, mod=0):
            self.get_current_event_state = lambda: Gdk.ModifierType(mod)
    e.set_focus(None)
    e.waehle(None)
    f, laenge = clip("film"), p.laenge
    von, bis = f["von"], f["bis"]
    e.gehe(0.5)
    taste("w")
    assert abs(f["von"] - von - 0.5) < 1e-6 and abs(f["ab"] - 0.5) < 1e-6 and abs(clip("ton")["ab"] - 0.5) < 1e-6
    e.gehe(2.0)
    taste("e")
    assert abs(p.ende(f) - 2.0) < 1e-6 and len(p.zurueck) == n + 2
    taste("z", True)
    taste("z", True)
    assert p.stand() == stand
    e.gehe(1.0)
    taste("i")
    e.gehe(2.0)
    taste("o")
    assert e.bereich == (1.0, 2.0) and (SPRACHE != "de" or e.dauer.get_label() == "Bereich: 1,0 s von 8,5 s"), e.dauer.get_label()
    yield 200
    foto(e, "25-bereich")
    taste("Delete")
    assert abs(p.laenge - laenge + 1) < 1e-6 and e.bereich is None and e.spieler.t == 1.0
    taste("z", True)
    assert p.stand() == stand
    # Umschalt-Klick, gemeinsam ziehen, aufziehen, alles
    a, b = clip("bild"), clip("video")
    ziehe(z, mitte(a), 0, 0)
    z.zieh_an(Maus(Gdk.ModifierType.SHIFT_MASK), *mitte(b))
    z.zieh_aus()
    assert {c["nr"] for c in e.gewaehlte()} == {a["nr"], b["nr"]}
    yield 200
    foto(e, "26-mehrere")
    ab = a["ab"], b["ab"]
    ziehe(z, mitte(a), 30, 0)
    assert a["ab"] > ab[0] and abs((a["ab"] - ab[0]) - (b["ab"] - ab[1])) < 1e-9 and len(e.gewaehlte()) == 2
    taste("z", True)
    a, b = clip("bild"), clip("video")
    k = next(k for k in z.clipkaesten() if k[0] is b)
    t0 = e.spieler.t
    z.zieh_an(None, k[1] + k[3] + 30, k[2] + 5)
    z.zieh(None, -60, 20)
    yield 200
    foto(e, "27-aufziehen")
    z.zieh(None, z.x(0) - k[1] - k[3] - 20, 20)
    z.zieh_aus()
    assert {c["nr"] for c in e.gewaehlte()} == {a["nr"], b["nr"]} and e.spieler.t == t0 and not z.lasso, e.gewaehlte()
    taste("a", True)
    assert len(e.gewaehlte()) == len(p.clips)
    # kopieren, einfügen, ausschneiden, Einstellungen übertragen
    a = clip("bild")
    e.waehle(("clip", a["nr"]))
    e.aendere(a, "saettigung", 0.3)
    taste("c", True)
    e.gehe(6.0)
    taste("v", True)
    c = e.gewaehlte()[0]
    assert c["nr"] != a["nr"] and c["ab"] == 6.0 and c["saettigung"] == 0.3
    b = clip("video")
    e.waehle(("clip", b["nr"]))
    taste("v", True, True)
    assert b["saettigung"] == 0.3
    anzahl, mit = len(p.clips), len(p.verbunden(b))
    taste("x", True)
    assert len(p.clips) == anzahl - mit
    taste("v", True)
    assert len(p.clips) == anzahl
    z.kontextmenue(None, 1, *mitte(clip("bild")))
    yield 500
    k = z.menue.get_child()
    assert z.menue.get_mapped(), ("Menü geht nicht auf", k.measure(Gtk.Orientation.VERTICAL, -1)[:2], e.get_height())
    foto(z.menue.get_child(), "28-menue")
    z.menue.popdown()
    yield 300
    while len(p.zurueck) > n:
        e.widerrufen()
    assert p.stand() == stand
    # Spulen
    e.gehe(1.0)
    for k, soll in (("l", 1), ("l", 2), ("l", 4), ("j", -1), ("j", -2)):
        taste(k)
        assert e.spieler.tempo == soll, (k, e.spieler.tempo)
    taste("k")
    f = clip("film")
    for tempo, zeit in ((-1, 2000), (-2, 1000), (-4, 500)):
        e.halt()
        e.gehe(p.ende(f) - 0.05)
        yield 300
        e.spielen(tempo)
        bilder, ab, nr = set(), [], e.get_frame_clock().connect("after-paint", lambda *_: (ab.append(time.monotonic()), bilder.add(
            next((r.gezeigt[0] for n, r in lw.bilder.ruecklauf.items() if n == f["nr"] and r.gezeigt), None))))
        t0, uhr = e.spieler.t, time.monotonic()
        yield zeit
        weg, dauerte = t0 - e.spieler.t, time.monotonic() - uhr
        e.get_frame_clock().disconnect(nr)
        steht = max(b - a for a, b in zip(ab, ab[1:]))
        r = next(r for n, r in lw.bilder.ruecklauf.items() if n == f["nr"])
        assert r.gezeigt, "rückwärts kam kein Bild"
        nach = abs(r.gezeigt[0] - p.quellzeit(f, e.spieler.t))
        print(f"rückwärts {-tempo}×: {len(bilder) / dauerte:.0f} verschiedene Bilder/s, längste Pause {steht * 1000:.0f} ms, {nach * 1000:.0f} ms daneben")
        zeitwert(abs(weg + tempo * dauerte) < 0.15 * -tempo and steht < 0.2 and nach < 0.6, (weg, dauerte, steht, nach))
    e.spielen(-1)
    taste("k")
    yield 100
    assert not lw.bilder.ruecklauf
    assert not e.spieler.laeuft and e.spieler.tempo == 1
    e.gehe(0.2)
    taste("j")
    yield 800
    assert e.spieler.t == 0 and not e.spieler.laeuft
    e.waehle(None)

    # Übergänge: Überlappung durch Ziehen, Griff, Leiste, Vorschau gegen Export
    a, b = clip("bild"), clip("video")
    breite = z.massstab()
    ziehe(z, mitte(a), (b["ab"] + 0.5 - p.ende(a)) * breite, 0)
    art, d, nachbar = p.uebergang(b, True)
    assert art == "blende" and abs(d - 0.5) < 0.1 and nachbar is a, (art, d)
    e.waehle(("clip", b["nr"]))
    ins.offen.add(tr("Übergänge"))
    ins.fuelle()
    ins.uebergaenge[True].wahl.set_selected(2)
    yield from warte_auf(lambda: b.get("ein_art") == "schieben")
    assert b["ein_art"] == "schieben" and ins.uebergaenge[True].wahl.get_selected() == 2 and abs(p.uebergang(b, True)[1] - d) < 1e-6
    e.gehe(b["ab"] + d / 2)
    yield 200
    foto(e, "29-uebergang")
    e.waehle(None)
    yield 200
    pruefe_gleich(e.spieler.t)
    u = next(u for u in z.uebergaenge() if u[0] is b)
    ziehe(z, z.blendgriff(u), 0.1 * z.massstab(), 0)
    assert abs(p.uebergang(b, True)[1] - d - 0.2) < 0.01, p.uebergang(b, True)
    while len(p.zurueck) > n:
        e.widerrufen()
    assert p.stand() == stand
    f = clip("film")                                        # am Rand ohne Nachbarn, samt Ton
    e.waehle(("clip", f["nr"]))
    e.gehe(1.0)
    e.werkzeug("teilen")
    f = e.gewaehlter()
    ins.reiter.set_active_name("video")
    ins.uebergaenge[True].wahl.set_selected(4)
    yield from warte_auf(lambda: f.get("ein_art") == "schwarz")
    assert f["ein_art"] == "schwarz" and all(d["ein_art"] == "blende" for d in p.verbunden(f) if d["art"] == "ton")
    e.gehe(1.1)
    e.waehle(None)
    yield 200
    pruefe_gleich(1.1)
    foto(e, "30-schwarz")
    while len(p.zurueck) > n:
        e.widerrufen()
    assert p.stand() == stand
    ins.offen.discard(tr("Übergänge"))
    e.waehle(None)

    # Standbild, rückwärts, Ton abtrennen, sperren
    f, laenge = clip("film"), p.laenge
    e.waehle(("clip", f["nr"]))
    e.gehe(1.0)
    e.standbild()
    s = e.gewaehlter()
    assert s["still"] and abs(p.laenge - laenge - 2) < 1e-6
    e.waehle(None)
    e.gehe(2.0)
    yield 300
    pruefe_gleich(2.0)
    foto(e, "31-standbild")
    e.widerrufen()
    v = clip("video")
    e.waehle(("clip", v["nr"]))
    e.ton_abtrennen(v)
    assert e.gewaehlter()["art"] == "musik" and not v["hat_ton"] and ins.reiter.get_active_name() == "ton"
    e.widerrufen()
    f = clip("film")
    e.waehle(("clip", f["nr"]))
    e.rueckwaerts(f)
    assert all(c.get("rueck") for c in p.verbunden(f))
    e.waehle(None)
    e.gehe(1.0)
    yield 300
    pruefe_gleich(1.0)
    e.gehe(0.1)
    e.spielen()
    while not e.spieler.laeuft:
        yield 50
    bilder, nr = set(), e.get_frame_clock().connect("after-paint", lambda *_: bilder.update(
        r.gezeigt[0] for n, r in lw.bilder.ruecklauf.items() if n == f["nr"] and r.gezeigt))
    uhr = time.monotonic()
    yield 1500
    e.get_frame_clock().disconnect(nr)
    r = lw.bilder.ruecklauf[f["nr"]]
    nach = abs(r.gezeigt[0] - p.quellzeit(f, e.spieler.t)) if r.gezeigt else 9.0
    print(f"umgedrehter Clip: {len(bilder) / (time.monotonic() - uhr):.0f} Bilder/s, {nach * 1000:.0f} ms daneben")
    zeitwert(nach < 0.3 and len(bilder) > 20, (nach, len(bilder)))
    e.halt()
    e.waehle(("clip", f["nr"]))
    e.sperren()
    stand2 = copy.deepcopy(p.stand())
    e.gehe(1.0)
    x, y, b, h = lw.kasten()
    for name, tat in (("ziehen", lambda: ziehe(z, mitte(f), 60, 0)), ("löschen", e.loeschen), ("kürzen", lambda: e.kuerzen(True)), ("teilen", e.teilen),
                      ("bewegen", e.bewegen), ("übergang", lambda: e.uebergang(f, True, "blende")), ("ändern", lambda: e.aendere(f, "dreh", 20)),
                      ("im Bild ziehen", lambda: ziehe(lw, (x + 0.05 * b, y + 0.92 * h), 40, -40))):
        tat()
        assert p.stand() == stand2, (name, [(c, d) for c, d in zip(p.clips, stand2.get("clips", []) if isinstance(stand2, dict) else []) if c != d], e.auswahl)
    ins.reiter.set_active_name("video")
    yield 200
    foto(e, "32-gesperrt")
    e.sperren()
    assert "fest" not in f
    while len(p.zurueck) > n:
        e.widerrufen()
    assert p.stand() == stand
    e.waehle(None)

    # Weitere Aufnahme ins offene Projekt: Startfenster, Vorschau gegen Export
    from liflow.app import Start
    st = Start(app)
    assert not st.einfuegen.get_visible()
    st.fuer_projekt(e)
    st.present()
    yield 500
    foto(st, "33-start")
    from liflow import i18n
    if i18n.SPRACHE != "de":                # nichts bleibt deutsch, auch nicht in den Auswahllisten
        def sichtbar(w):
            if isinstance(w, Gtk.Label) and w.get_mapped():
                yield w.get_label()
            k = w.get_first_child()
            while k:
                yield from sichtbar(k)
                k = k.get_next_sibling()
        uebrig = [z for z in sichtbar(st) if z in i18n.KATALOG and i18n.KATALOG[z] != z]
        assert not uebrig, uebrig
    st.close()
    o = p.neuer_aufnahmeordner()
    o.mkdir(parents=True)
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=640x480:r=30:d=2", "-pix_fmt", "yuv420p", o / "aufnahme.mp4"], check=True)
    (o / "aufnahme.json").write_text(json.dumps({"basis": 0, "breite": 640, "hoehe": 480, "kamera": False, "ton": False, "mikrofon": False, "beginn": 0}))
    (o / "zeiger.txt").write_text("P 0 300 200\n")
    laenge = p.laenge
    e.weitere_aufnahme(o, 1.0)
    assert abs(p.laenge - laenge - 2) < 0.1 and p.aufnahme_von(e.gewaehlter()).nr == 1
    e.waehle(None)
    e.gehe(2.0)
    yield 400
    pruefe_gleich(2.0)
    foto(e, "34-weitere")
    e.widerrufen()
    assert p.stand() == stand

    # Einsprechen: Testton statt Mikrofon, Film läuft stumm mit
    from liflow import einsprechen
    einsprechen.QUELLE = "audiotestsrc is-live=true samplesperbuffer=480"
    e.gehe(0.5)
    e.einsprechen()
    assert e.zaehler.get_visible() and e.zaehler.get_label() == "3"
    foto(e, "35-countdown")
    e.halt()
    assert not e.zaehler.get_visible() and p.stand() == stand and not list((p.ordner / "medien").glob("Sprecher*"))
    e.einsprechen()
    yield from warte_auf(lambda: e.spieler.laeuft, 6000)
    assert not e.spieler.pipeline
    yield 1200
    foto(e, "36-einsprechen")
    yield 200
    weit = time.monotonic() - e.spieler.null - 0.5          # nicht spieler.t: das steht, solange das Fenster beschäftigt ist
    taste("space")
    c = e.gewaehlter()
    print(f"eingesprochen {p.laenge_von(c):.2f} s, Film lief {weit:.2f} s, Vorlauf {c['von']:.2f} s")
    assert c["sprache"] and c["ab"] == 0.5 and abs(p.laenge_von(c) - weit) < 0.1 and 2.5 < c["von"] < 3.8 and ins.reiter.get_active_name() == "ton"
    p.werte["leiser"] = True
    ins.fuelle()
    yield 300
    foto(e, "37-ton")
    p.werte["leiser"] = False
    e.widerrufen()
    assert p.stand() == stand
    e.waehle(None)

    # Untertitel: mit U anlegen, tippen, Länge ziehen, SRT laden
    e.gehe(1.0)
    e.set_focus(None)
    lw.grab_focus()
    taste("u")
    yield 200
    c = e.gewaehlter()
    assert c["untertitel"] and ins.reiter.get_active_name() == "text"
    e.textfeld.get_buffer().set_text("Hier steht der Untertitel\nin zwei Zeilen")
    yield 300
    y = z.spur_y(p.rang(c)) + p.spurhoehe(p.spuren[p.rang(c)]) / 2
    vorher = p.laenge_von(c)
    ziehe(z, (z.x(p.ende(c)) - 2, y), -0.5 * z.massstab(), 0)
    assert 0.3 < vorher - p.laenge_von(c) < 0.7, (vorher, p.laenge_von(c))
    foto(e, "38-untertitel")
    e.waehle(None)
    e.gehe(1.5)
    yield 200
    pruefe_gleich(1.5)
    srt = p.ordner / "u.srt"
    srt.write_text("1\n00:00:00,500 --> 00:00:01,500\nEins\n\n2\n00:00:02,000 --> 00:00:03,000\nZwei\n")
    e.lade_untertitel(srt)
    assert [x[2] for x in p.untertitel()] == ["Eins", "Zwei"]
    e.export_dialog()
    yield 400
    foto(e, "39-export")
    e.bereich = [0.5, 1.25]
    e.dialog.force_close()
    yield 300
    e.export_dialog()
    art, einstellung = e._exportwahl
    art.set_selected(1)
    yield 300
    foto(e, "40-gif")
    assert einstellung()[:2] == ("480", 15) and einstellung()[3]["bereich"] == [0.5, 1.25]
    ziel = ordner / "probe.gif"
    e._beginne(ziel)
    yield from warte_auf(ziel.exists, 90000)
    assert ziel.stat().st_size > 5000
    e.bereich = None
    e.dialog.force_close()
    yield 300
    while p.stand() != stand:
        e.widerrufen()
    e.waehle(None)

    # Greenscreen und Spiegeln: Farbe in der Vorschau anklicken
    kam = next(c for c in p.clips if c["art"] == "kamera")
    e.gehe(0.4)
    e.waehle(("clip", kam["nr"]))
    e.inspektor.reiter.set_active_name("video")
    e.inspektor.offen.add(tr("Chromakey"))
    e.inspektor.fuelle()
    yield 200
    e.inspektor.greenscreen.set_active(True)
    yield 300
    assert kam["gs_farbe"].startswith("#")
    r = lw.rechteck("clip", p.zur_zeit(kam, 0.4))
    e.pipette(kam)
    yield 300
    e.waehle(("clip", kam["nr"]))
    assert lw.bilder.roh is None                            # Wählen bricht die Farbwahl ab
    e.pipette(kam)
    ziehe(lw, (r[0] + r[2] * 0.4, r[1] + r[3] * 0.4), 0, 0)
    yield 300
    farbe1 = kam["gs_farbe"]
    print("angeklickte Farbe", farbe1)
    foto(e, "43-greenscreen")
    e.inspektor.spiegel[0].set_active(True)
    yield 200
    e.pipette(kam)
    ziehe(lw, (r[0] + r[2] * 0.7, r[1] + r[3] * 0.4), 0, 0)
    farbe2 = kam["gs_farbe"]
    e.inspektor.spiegel[0].set_active(False)
    yield 200
    e.pipette(kam)
    ziehe(lw, (r[0] + r[2] * 0.3, r[1] + r[3] * 0.4), 0, 0)
    assert kam["gs_farbe"] == farbe2, (farbe1, farbe2, kam["gs_farbe"])                 # gespiegelt liegt dieselbe Farbe gegenüber
    # Ein Zoom auf der gespiegelten Aufnahme sitzt, wo man ihn hinzieht
    film = next(c for c in p.clips if c["art"] == "film")
    zo = next(x for x in p.effekte if x["art"] == "zoom")
    e.gehe(p.stellen(zo, zo["von"] + 0.5)[0])
    e.waehle(("effekt", zo["nr"]))
    vorher = lw.rechteck("effekt", p.zur_zeit(zo, e.spieler.t))
    p.spiegeln(film, True)
    e.geaendert()
    r = lw.rechteck("effekt", p.zur_zeit(zo, e.spieler.t))
    ziehe(lw, (r[0] + r[2] / 2, r[1] + r[3] / 2), 30, 0)
    n = lw.rechteck("effekt", p.zur_zeit(zo, e.spieler.t))
    print("Zoom gespiegelt", vorher[0], r[0], n[0])
    while p.stand() != stand:
        e.widerrufen()
    yield 200

    # Textbewegung über den Reiter
    txt = next(c for c in p.clips if c["art"] == "text")
    e.waehle(("clip", txt["nr"]))
    e.inspektor.reiter.set_active_name("text")
    yield 200
    e.inspektor.listen["tb_ein"].set_selected(1)
    yield 300
    assert txt["tb_ein"] == "zeichen" and "tb_ein_kurve" in e.inspektor.listen
    e.inspektor.listen["tb_ein_richtung"].set_selected(2)
    yield 200
    assert txt["tb_ein_richtung"] == "links"
    e.gehe(txt["ab"] + 0.4)
    foto(e, "42-textbewegung")
    e.widerrufen()
    e.widerrufen()
    assert p.stand() == stand

    # Marken: setzen, benennen, ziehen, anspringen, löschen
    lw.grab_focus()
    e.gehe(1.0)
    taste("n")
    yield 200
    assert z.menue.get_mapped()
    z.namensfeld.set_text("Einleitung")
    z.namensfeld.emit("activate")
    yield 300
    assert [m["name"] for m in p.marken] == ["Einleitung"]
    e.gehe(3.0)
    e.p.neue_marke(3.4)
    e.geaendert()
    ziehe(z, (z.x(3.4), z.oben() + 6), -0.6 * z.massstab(), 0)
    assert abs(p.marken[1]["t"] - 2.8) < 0.05, p.marken
    lw.grab_focus()
    taste("comma")
    assert e.spieler.t == 1.0
    taste("period")
    assert e.spieler.t == p.marken[1]["t"]
    foto(e, "41-marken")
    ziehe(z, (z.x(1.0), z.oben() + 6), 0, 0)
    yield 200
    z.markenweg.emit("clicked")
    yield 300
    assert len(p.marken) == 1
    while p.stand() != stand:
        e.widerrufen()

    # Beschriftungen: im schmalsten Fenster ist nichts abgeschnitten, in keinem Reiter und keiner Sprache
    def eng(w):
        k = w.get_first_child()
        while k:
            if k.get_mapped():
                if isinstance(k, Gtk.Label) and k.get_label() and (k.get_layout().is_ellipsized() or not k.get_wrap() and k.get_layout().get_pixel_size()[0] > k.get_width() + 1):
                    yield k.get_label()
                gut, r = k.compute_bounds(e)
                if isinstance(k, (Gtk.Button, Gtk.Label, Gtk.DropDown, Gtk.Switch, Gtk.Entry)) and gut and (r.get_x() < -1 or r.get_x() + r.get_width() > e.get_width() + 1):
                    yield f"ragt hinaus: {k.get_tooltip_text() or type(k).__name__}"
                yield from eng(k)
            k = k.get_next_sibling()
    breite, hoehe = e.get_width(), e.get_height()
    vorher_t = e.spieler.t
    e.gehe(e.p.gesamt * 0.7)
    yield 200
    gross = e.is_maximized()
    e.unmaximize()
    yield 400
    schmal = max(e.measure(Gtk.Orientation.HORIZONTAL, -1)[0], 700)
    e.set_default_size(schmal, 700)
    yield 600
    print("  schmalstes Fenster:", e.get_width(), "von", breite)
    assert e.get_width() < breite - 50, "das Fenster ist nicht schmal geworden"
    strich_stimmt(e)                                    # neuer Maßstab: der Strich wandert mit
    e.gehe(vorher_t)
    offen, knapp = set(ins.offen), {}
    ins.offen |= {tr(n) for n in ("Chromakey", "Beschneiden", "Schlagschatten", "Farbe", "Übergänge")}
    e.waehle(None)
    from liflow.projekt import TEXT
    probe = e.p.neuer_clip("text", 0.2, 2.0, **{**TEXT, "tb_ein": "wort", "tb_aus": "zeichen", "linie": True})
    e.neuer_hinweis("rechteck")
    form = e.gewaehlter()
    for wer, c in (("nichts", None), ("Bildschirm", clip("film")), ("Kamera", clip("kamera")), ("Musik", clip("musik")), ("Text", probe), ("Form", form)):
        e.waehle(("clip", c["nr"]) if c else None)
        for reiter in ("video", "ton", "zeiger", "effekte", "text", "hinweis", "medien"):
            ins.reiter.set_active_name(reiter)
            yield 60
            for text in eng(e):
                knapp.setdefault(text, f"{wer}/{reiter}")
        if wer in ("Bildschirm", "Musik"):              # im Reiter Audio heißt es Audio-Aktion
            for reiter, soll in (("ton", tr("Audio-Aktion")), ("video", tr("Video-Aktion"))):
                ins.reiter.set_active_name(reiter)
                if ins.bewegen:
                    assert ins.bewegen[0].get_label() == soll, (wer, reiter, ins.bewegen[0].get_label())
                assert ins.bewegen or reiter == "video", wer
        ins.reiter.set_active_name("text" if wer == "Text" else "hinweis" if wer == "Form" else "video")
        yield 100
        foto(e, f"40-schmal-{wer}")
    print("  abgeschnitten:", knapp)
    ins.offen = offen
    e.waehle(None)
    while p.stand() != stand and p.zurueck:
        e.widerrufen()
    e.gehe(e.p.gesamt * 0.7)
    e.set_default_size(breite, hoehe)
    if gross:
        e.maximize()
    yield 600
    strich_stimmt(e)
    e.gehe(vorher_t)
    assert not knapp, knapp

    # Klicks: Schalter ohne Klickdaten gesperrt, mit Grund
    from liflow.inspektor import Klicks

    def texte(w):
        k = w.get_first_child()
        while k:
            if isinstance(k, (Gtk.Label, Gtk.Button)) and k.get_label():
                yield k.get_label()
            yield from texte(k)
            k = k.get_next_sibling()
    zugang, vorher = Klicks.zugang, (e.zeiger.klicks, e.zeiger.klicks_gesperrt)
    e.waehle(None)
    for klicks, gesperrt, frei, soll in (([], True, False, tr("Maus und Trackpad freigeben …")), ([], True, True, tr("Bei dieser Aufnahme wurden keine Klicks aufgezeichnet. Neue Aufnahmen enthalten sie.")),
                                         ([], False, True, tr("In dieser Aufnahme gibt es keine Klicks.")), ([(1.0, 1)], False, True, None)):
        e.zeiger.klicks, e.zeiger.klicks_gesperrt = klicks, gesperrt
        Klicks.zugang = staticmethod(lambda f=frei: f)
        ins.reiter.set_active_name("zeiger")
        ins.fuelle()
        alle = " ".join(texte(ins.inhalt))
        assert soll in alle if soll else "Klicks fehlen" not in alle and "keine Klicks" not in alle, alle
        if not frei:
            yield 200
            foto(e, "21-klicks-gesperrt")
    Klicks.zugang = zugang
    e.zeiger.klicks, e.zeiger.klicks_gesperrt = vorher
    ins.reiter.set_active_name("video")

    # Keyframes: Raute, Regler, Ziehen in der Vorschau, Rauten in der Zeitachse
    from liflow import bewegung
    stand, n = copy.deepcopy(p.stand()), len(p.zurueck)
    m = clip("bild")
    ab = m["ab"]
    e.waehle(("clip", m["nr"]))
    e.gehe(ab + 0.5)
    feld(tr("Größe")).raute.knopf.emit("clicked")
    assert [k["w"] for k in m["kf"]["groesse"]] == [m["groesse"]] and feld(tr("Größe")).raute.stand[2]
    e.gehe(ab + 1.5)
    assert not feld(tr("Größe")).raute.stand[2] and feld(tr("Größe")).raute.stand[3]
    feld(tr("Größe")).setze(0.8)                                # legt hier den zweiten an
    assert [round(k["t"] - m["von"], 3) for k in m["kf"]["groesse"]] == [0.5, 1.5] and feld(tr("Größe")).raute.stand[2]
    e.gehe(ab + 1.0)
    halb = (m["kf"]["groesse"][0]["w"] + 0.8) / 2
    assert abs(feld(tr("Größe")).feld.wert - halb) < 1e-6 and abs(feld(tr("Größe")).schieber.get_value() - halb) < 0.02
    feld(tr("Größe")).raute.davor.emit("clicked")
    assert abs(e.spieler.t - ab - 0.5) < 1e-6
    feld(tr("Größe")).raute.danach.emit("clicked")
    assert abs(e.spieler.t - ab - 1.5) < 1e-6
    assert set(m["kf"]) == p.beweglich(m) and all(len(k) == 2 for k in m["kf"].values()) and all(r.stand[2] for r in ins.rauten)   # hält alles fest
    e.gehe(ab + 0.5)
    x, y, b, h = lw.rechteck("clip", lw.gewaehlt()[1])
    x0 = p.zur_zeit(m, e.spieler.t)["x"]
    ziehe(lw, (x + b / 2, y + h / 2), 120, 40)              # Ziehen in der Vorschau schreibt den Keyframe an dieser Stelle
    assert len(m["kf"]["x"]) == len(m["kf"]["y"]) == 2 and abs(m["kf"]["x"][0]["w"] - x0 - 120 / lw.kasten()[2]) < 1e-6 and m["kf"]["x"][1]["w"] == x0
    x2 = lw.rechteck("clip", lw.gewaehlt()[1])[0]
    assert abs(x2 - x - 120) < 0.5
    e.gehe(ab + 1.0)
    yield 300
    foto(e, "19-keyframes")
    e.waehle(None)
    yield 200
    pruefe_gleich(ab + 1.0)
    # Zeitachse: anklicken springt, ziehen verschiebt alle Werte dieser Stelle, mehrere, kopieren, löschen
    e.waehle(("clip", m["nr"]))

    def rauten():
        return [(q, x, y) for c, q, x, y in z.rauten() if c is m]
    assert len(rauten()) == 2
    q, x, y = rauten()[0]
    assert z.treffer(x, y) == ("raute", ("clip", m["nr"], q))
    ziehe(z, (x, y), 0, 0)
    assert e.rauten == [q] and abs(e.spieler.t - ab - 0.5) < 1e-6
    e.gehe(ab + 3)
    ziehe(z, (x, y), -0.25 * z.massstab(), 0)
    assert abs(bewegung.zeiten(m)[0] - m["von"] - 0.25) < 0.02 and len(m["kf"]["x"]) == 2, bewegung.zeiten(m)
    e.gehe(ab + 1.1)
    q, x, y = rauten()[1]
    ziehe(z, (x, y), z.x(ab + 1.1) - x - 5, 0)
    assert abs(bewegung.zeiten(m)[1] - m["von"] - 1.1) < 1e-6, bewegung.zeiten(m)               # an der Abspielposition eingerastet
    e.rauten = bewegung.zeiten(m)
    vor = bewegung.zeiten(m)
    q, x, y = rauten()[1]
    ziehe(z, (x, y), 1000, 0)                               # zusammen, höchstens bis zum Ende des Clips
    nach = bewegung.zeiten(m)
    assert abs(nach[1] - m["bis"]) < 1e-6 and abs((nach[1] - nach[0]) - (vor[1] - vor[0])) < 1e-6, nach
    e.widerrufen()
    m = clip("bild")
    e.waehle(("clip", m["nr"]), bewegung.zeiten(m)[:1])
    yield 200
    foto(e, "20-rauten")
    # Kurven: Auswahl, eigene Kurve mit Griffen, je Wert verschieden
    e.waehle(("clip", m["nr"]))
    e.gehe(ab + 0.6)
    ku = ins.kurve
    from liflow.bewegung import KURVEN
    namen = [g[0] for g in ku.gruppen]
    assert ku.get_visible() and namen[0] == tr("Alle Werte") and set(ku.gruppen[0][1]) == set(m["kf"]) and sorted(namen[1:]) == sorted([tr("Größe"), tr("Position")]), namen
    n1 = len(p.zurueck)
    ku.wahl.set_selected(list(KURVEN).index("linear"))
    assert {n: v[0]["k"] for n, v in m["kf"].items()} == dict.fromkeys(m["kf"], "linear") and len(p.zurueck) == n1 + 1, (m["kf"], len(p.zurueck) - n1, e.rauten)
    ku.fuer.set_selected(namen.index(tr("Größe")))
    ku.wahl.set_selected(list(KURVEN).index("federn"))
    assert (m["kf"]["groesse"][0]["k"], m["kf"]["x"][0]["k"]) == ("federn", "linear")
    yield 100
    ku.klappe.set_expanded(True)
    yield 300
    foto(e, "22-federn")
    ku.fuer.set_selected(namen.index(tr("Position")))
    ku.wahl.set_selected(list(KURVEN).index("eigen"))
    assert m["kf"]["x"][0]["k"] == [0.0, 0.0, 1.0, 1.0]
    v = ku.verlauf
    yield 100
    von, nach = v.ort(0, 0), v.ort(0.5, 1.3)
    v.an(None, *von)
    v.zieh(None, nach[0] - von[0], nach[1] - von[1])
    v.aus()
    k1 = m["kf"]["y"][0]["k"]
    assert max(abs(a - b) for a, b in zip(k1, (0.5, 1.3, 1, 1))) < 0.002 and m["kf"]["groesse"][0]["k"] == "federn", k1
    assert ku.wahl.get_selected() == list(KURVEN).index("eigen")
    yield 100
    foto(e, "23-eigene-kurve")
    t0, t1 = (k["t"] for k in m["kf"]["x"][:2])
    a, b = (k["w"] for k in m["kf"]["x"][:2])
    e.gehe(ab + (t0 + t1) / 2 - m["von"])
    e.waehle(None)
    assert abs(p.zur_zeit(m, e.spieler.t)["x"] - a - (b - a) * bewegung.bezier(k1, 0.5)) < 1e-9
    yield 200
    pruefe_gleich(e.spieler.t)
    e.waehle(("clip", m["nr"]), bewegung.zeiten(m)[:1])
    ins.kurve.klappe.set_expanded(False)
    e.rauten_kopieren()
    e.gehe(ab + 0.7)
    e.rauten_einfuegen()
    assert len(bewegung.zeiten(m)) == 3 and len(m["kf"]["x"]) == 3 and abs(e.rauten[0] - m["von"] - 0.7) < 1e-6
    anzahl = len(p.clips)
    e.loeschen()
    assert len(bewegung.zeiten(m)) == 2 and len(p.clips) == anzahl and not e.rauten
    f = clip("film")                                        # am Zoom: Zahl ändern legt am Zoom an
    zoom = p.effekte[0]
    e.waehle(("effekt", zoom["nr"]))
    e.gehe(p.stellen(zoom, zoom["von"] + 0.1)[0])
    ins.rauten[0].knopf.emit("clicked")
    e.gehe(p.stellen(zoom, zoom["von"] + 0.6)[0])
    feld(tr("Größe")).setze(3)
    assert len(zoom["kf"]["faktor"]) == 2 and zoom["kf"]["faktor"][1]["w"] == 3 and len([1 for c, *_r in z.rauten() if c is zoom]) >= 2
    # Widerrufen behält die Auswahl, solange es den Clip gibt
    v = clip("film")
    e.waehle(("clip", v["nr"]))
    e.aendere(v, "kontrast", 1.3)
    e.widerrufen()
    assert e.auswahl == ("clip", v["nr"]) and "kontrast" not in clip("film") and feld(tr("Größe")).schieber.get_value() == 1
    e.werkzeug("text")
    e.widerrufen()
    assert e.auswahl is None
    # Bewegung: Anfang und Ende auf einmal, dann nur das Ziel; danach „Zurück“
    v = clip("film")
    e.waehle(("clip", v["nr"]))
    ins.reiter.set_active_name("video")
    e.gehe(0.4)
    n1 = len(p.zurueck)
    assert not ins.bewegen[1].get_sensitive()
    ins.bewegen[0].emit("clicked")
    assert abs(e.spieler.t - 1.4) < 1e-6 and len(p.zurueck) == n1 + 1 and set(v["kf"]) == p.beweglich(v), v["kf"]
    feld(tr("Größe")).setze(2.0)
    feld(tr("Sättigung")).setze(0.2)
    assert [(round(k["t"] - v["von"], 3), k["w"]) for k in v["kf"]["groesse"]] == [(0.4, 1.0), (1.4, 2.0)], v["kf"]["groesse"]
    assert [(round(k["t"] - v["von"], 3), k["w"]) for k in v["kf"]["saettigung"]] == [(0.4, 1.0), (1.4, 0.2)], v["kf"]["saettigung"]
    yield 200
    foto(e, "24-bewegung")
    assert not ins.kurve.klappe.get_expanded()
    assert ins.kurve.namen()[:2] == ["groesse", "saettigung"] and set(ins.kurve.namen()) == p.beweglich(v) and ins.get_width() <= 350, (ins.kurve.namen(), ins.get_width())
    e.gehe(1.6)
    ins.bewegen[1].emit("clicked")
    assert [k["w"] for k in v["kf"]["groesse"]] == [1, 2, 2, 1] and [k["w"] for k in v["kf"]["saettigung"]] == [1, 0.2, 0.2, 1]
    assert abs(e.spieler.t - 2.6) < 1e-6 and p.zur_zeit(v, 2.0)["groesse"] > 1.2
    for c in [clip("kamera"), clip("text"), clip("ton"), p.effekte[0]]:                 # überall, auch dicht am Ende
        e.waehle(("clip" if "spur" in c else "effekt", c["nr"]))
        e.gehe(p.stellen(c, c["bis"] - 0.05)[0])
        c.pop("kf", None)
        ins.bewegen[0].emit("clicked")
        t = bewegung.zeiten(c)
        assert len(t) == 2 and c["von"] <= t[0] < t[1] <= c["bis"], (c["art"], t)
    clip("text").pop("kf")
    t = clip("text")
    e.waehle(("clip", t["nr"]))
    for r in ins.rauten:                                    # jede Raute lässt sich setzen und wieder löschen, auch Farben
        r.knopf.emit("clicked")
        assert set(r.namen) <= set(t["kf"]), r.namen
        r.knopf.emit("clicked")
    assert "kf" not in t
    for c in list(p.clips):
        for name in ("video", "ton", "text", "hinweis"):
            e.waehle(("clip", c["nr"]))
            ins.reiter.set_active_name(name)
            for r in ins.rauten:
                assert set(r.namen) <= p.beweglich(r.e)
    p._setze(stand)
    del p.zurueck[n:]
    ins.reiter.set_active_name("video")
    e.waehle(None)
    e.geaendert()

    # Text auf eine andere Spur, neue Spur ganz unten
    c = clip("text")
    n = len(p.spuren)
    ziehe(z, mitte(c), 30, z.spur_y(n) + 10 - mitte(c)[1])
    assert p.rang(c) == len(p.spuren) - 1 and c["ab"] > 0, (p.rang(c), c)
    assert len(p.zurueck) == 1
    e.widerrufen()
    c = clip("text")
    assert p.rang(c) == 0 and c["ab"] == 0
    # auf eine vorhandene Spur
    m = clip("bild")
    ziehe(z, mitte(c), 0, mitte(m)[1] - mitte(c)[1])
    assert clip("text")["spur"] == m["spur"]
    yield 200
    foto(e, "2-ueberlappung")
    e.widerrufen()

    # über das Filmende hinaus: der Clip bleibt unter dem Zeiger, danach passt sich der Maßstab an
    c = [c for c in p.clips if c["art"] == "text"][-1]
    x0, y0 = mitte(c)
    fest = z.massstab()
    z.zieh_an(None, x0, y0)
    for dx in (100, 200, 300, 400):
        z.zieh(None, dx, 0)
        assert abs(mitte(c)[0] - x0 - dx) < 9, (dx, mitte(c)[0] - x0)       # höchstens der Fangabstand
    z.zieh_aus()
    assert z.massstab() < fest
    e.widerrufen()

    # Kamera lösen und allein verschieben; Film bleibt stehen
    k = clip("kamera")
    ziehe(z, mitte(k), 40, 0)
    assert abs(clip("film")["ab"] - clip("kamera")["ab"]) < 1e-9 and clip("film")["ab"] > 0      # verbunden: alles wandert
    e.widerrufen()
    k = clip("kamera")
    e.waehle(("clip", k["nr"]))
    p.loesen(k)
    e.geaendert()
    ziehe(z, mitte(k), 60, 0)
    assert k["ab"] > 0 and clip("film")["ab"] == 0
    e.gehe(k["ab"] + 0.5)
    yield 300
    foto(e, "3-kamera-geloest")
    # in der Vorschau verschieben und verkleinern
    x, y, b, h = lw.rechteck("clip", k)
    vor = dict(k)
    ziehe(lw, (x + b / 2, y + h / 2), -150, -100)
    assert k["x"] < vor["x"] and k["y"] < vor["y"], (vor, k)
    x, y, b, h = lw.rechteck("clip", k)
    ziehe(lw, lw.griffe("clip", k, (x, y, b, h))["groesse"], 50, 50)
    x2, y2, b2, h2 = lw.rechteck("clip", k)
    assert abs(x - x2) < 0.01 and abs(b2 - b - 50) < 1, (b, b2)
    # Kürzen am linken Rand
    f = clip("film")
    _c, kx, ky, _b, _h = next(q for q in z.clipkaesten() if q[0] is f)
    ziehe(z, (kx + 2, ky + 20), 50, 0)
    assert f["ab"] > 0 and abs(clip("ton")["von"] - f["von"]) < 1e-9
    e.widerrufen()
    # Teilen, Löschen, neuer Text, Zoom
    e.waehle(None)
    e.gehe(2.0)
    anzahl = len(p.clips)
    e.werkzeug("teilen")
    assert len(p.clips) == anzahl + 3                       # Film, Ton, Mikrofon; die Kamera ist gelöst
    vor = p.laenge
    e.loeschen()
    assert p.laenge < vor
    e.widerrufen()
    e.werkzeug("text")
    assert e.auswahl[0] == "clip" and p.clip(e.auswahl[1])["art"] == "text"
    e.werkzeug("zoom")
    assert e.auswahl[0] == "effekt"
    for c in list(p.clips):                                 # jede Clipart hat ihre Einstellungen
        e.waehle(("clip", c["nr"]))
    e.waehle(None)
    yield 300
    foto(e, "4-am-ende")
    stand = copy.deepcopy(p.stand())
    while p.zurueck:
        e.widerrufen()
    while p.vor:
        e.widerrufen(False)
    assert p.stand() == stand

    # Bildrate der Vorschau
    while p.zurueck:
        e.widerrufen()
    yield from messen(e)
    e.close()
    yield 300


def messen(e):
    """Rechenzeit des Hauptablaufs je Bild beim Abspielen (verlässlich) und Bildrate (hängt davon ab, was der Rechner sonst tut)."""
    e.waehle(None)
    e.zeitleiste.queue_draw()
    for _runde in range(3):
        e.gehe(0)
        yield 300
        uhr, ein = e.get_frame_clock(), []
        nr = uhr.connect("after-paint", lambda *_: ein.append((time.monotonic(), e.spieler.t)))
        e.spielen()
        while not e.spieler.laeuft:
            yield 50
        yield 200
        ein.clear()
        arbeit = time.thread_time()
        yield min(4000, int(e.p.gesamt * 1000) - 500)
        arbeit = time.thread_time() - arbeit
        uhr.disconnect(nr)
        e.halt()
        ab = [(b[0] - a[0], round(b[1], 2)) for a, b in zip(ein, ein[1:])]
        print(f"Abspielen: {arbeit / len(ein) * 1000:.1f} ms je Bild, {len(ab) / (ein[-1][0] - ein[0][0]):.1f} Bilder/s, über 34 ms: "
              f"{[(round(a * 1000), t) for a, t in ab if a > 0.034]}")


def neue_projekte(app):
    """Leeres Projekt: sofort da, nimmt alles an, geht wieder auf, hinterlässt unberührt nichts."""
    from gi.repository import Adw
    from liflow import ausgabe, einstellungen, umgebung
    from liflow.medien import uebernehmen
    ablage = umgebung.ablage()
    assert "lf." in str(ablage), ablage
    da = lambda: sorted(o.name for o in ablage.glob("*")) if ablage.exists() else []
    einstellungen.WERTE["quellen_gefragt"] = True

    def suche(w, gut):
        k = w.get_first_child()
        while k:
            if gut(k):
                return k
            if g := suche(k, gut):
                return g
            k = k.get_next_sibling()
    neu = lambda w: suche(w, lambda k: isinstance(k, Gtk.Button) and k.get_action_name() == "app.neu")
    assert "<Control>n" in app.get_accels_for_action("app.neu")

    app.zeige_start()
    st = app.start
    yield 500
    foto(st, "n1-start")
    assert neu(st), "Knopf im Startfenster fehlt"
    ab = time.monotonic()
    neu(st).emit("clicked")
    print("  neues Projekt nach", round((time.monotonic() - ab) * 1000), "ms")
    e, = app.editoren
    assert app.start is None and len(da()) == 1 and e.p.leer and (e.p.breite, e.p.hoehe, e.p.werte["fps"]) == (1920, 1080, 60)
    yield 900
    foto(e, "n2-leer")
    # nichts davon darf an einem leeren Projekt scheitern
    for art in ("teilen", "zoom", "fokus", "pixel"):
        e.werkzeug(art)
    for tat in (e.spielen, lambda: e.spulen(1), lambda: e.spulen(-1), e.halt, e.einsprechen, e.export_dialog, e.standbild, e.kopieren, e.einfuegen, e.loeschen, e.bewegen, e.nichts,
                e.alles_waehlen, lambda: e.kuerzen(True), lambda: e.markiere(True), lambda: e.markiere(False), lambda: e.gehe(3), lambda: e.gehe(0), e.widerrufen):
        tat()
        yield 30
    assert not e.sprecher and not e.get_visible_dialog() and not e.p.clips
    for reiter in ("video", "ton", "zeiger", "effekte", "text", "hinweis", "medien"):
        e.inspektor.reiter.set_active_name(reiter)
        yield 40
    # Tasten: Strg+N bleibt für die App übrig, Umschalt+Strg+R nimmt auf
    gerufen, echt = [], app.zeige_start
    app.zeige_start = gerufen.append
    strg, um = Gdk.ModifierType.CONTROL_MASK, Gdk.ModifierType.SHIFT_MASK
    assert not e.taste(None, Gdk.KEY_n, 0, strg) and e.taste(None, Gdk.KEY_R, 0, strg | um) and not e.taste(None, Gdk.KEY_r, 0, strg) and gerufen == [e]
    app.zeige_start = echt
    # aus dem Schnittfenster ein zweites; unberührt geschlossen bleibt nichts zurück
    assert neu(e), "Knopf im Schnittfenster fehlt"
    app.do_command_line(type("Zeile", (), {"get_arguments": lambda self: ["liflow", "--neu"]})())      # Rechtsklick aufs Dock-Symbol
    yield 500
    zwei = app.editoren[1]
    assert len(da()) == 2 and zwei.p.ordner != e.p.ordner
    zwei.close()
    e.close()
    yield 500
    assert da() == [] and app.editoren == [], da()

    # Aufnahmefenster zu einem leeren Projekt: Die Aufnahme kommt ohne Zutun dort hinein
    e = app.neues_projekt()
    yield 500
    app.zeige_start(e)
    yield 200
    assert app.start.einfuegen.get_active() and app.start.einfuegen.get_visible()
    app.start.stapel.set_visible_child_name("zahl")             # im Countdown öffnet sich nichts
    assert app.neues_projekt() is None
    app.start.zurueck()
    o = e.p.neuer_aufnahmeordner()
    app.ziel = e, 0.0                                           # während dorthin aufgenommen wird, bleibt der Ordner
    e.close()
    yield 400
    assert len(da()) == 1
    app.ziel = None
    o.mkdir(parents=True)
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=1280x800:r=30:d=2", "-pix_fmt", "yuv420p", o / "aufnahme.mp4"], check=True)
    (o / "aufnahme.json").write_text(json.dumps({"basis": 0, "breite": 1280, "hoehe": 800, "kamera": False, "ton": False, "mikrofon": False, "beginn": 0}))
    e = app.oeffne(o.parent.parent)
    yield 500
    e.weitere_aufnahme(o, 0.0)
    yield 900
    assert (e.p.breite, e.p.hoehe) == (1280, 800) and abs(e.p.laenge - 2) < 0.1
    strich_stimmt(e)
    foto(e, "n3-aufnahme")
    e.close()
    yield 400
    assert len(da()) == 1
    e = app.oeffne(o.parent.parent)
    yield 500
    assert len(e.p.clips) == 1
    e.waehle(("clip", e.p.clips[0]["nr"]))
    e.loeschen()
    yield 300
    assert not e.p.clips and not e.p.unberuehrt()
    e.close()
    yield 400
    assert len(da()) == 1, "gelöschter Inhalt: Der Ordner mit der Aufnahme bleibt"

    # Hochkantvideo als Erstes, dann Text, Bild und Export
    e = app.neues_projekt()
    yield 400
    hoch = e.p.ordner.parent.parent / "hoch.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=1080x1920:r=30:d=2", "-f", "lavfi", "-i", "sine=d=2", "-pix_fmt", "yuv420p", hoch], check=True)
    e.medium_holen(lambda _f: hoch, "hoch")
    yield from warte_auf(lambda: e.p.clips, 20000)
    yield 600
    assert (e.p.breite, e.p.hoehe) == (1080, 1920) and e.p.clips[0]["groesse"] == 1.0
    e.gehe(1.0)
    e.werkzeug("text")
    yield 500
    foto(e, "n4-hochkant")
    ziel = e.p.ordner.parent.parent / "neu.mp4"
    ausgabe.im_eigenen_prozess(e.p, ziel, "720", 30, 25, lambda w: True)
    m = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=width,height,codec_type", "-of", "json", ziel], capture_output=True).stdout)["streams"]
    assert (m[0]["width"], m[0]["height"], len(m)) == (720, 1280, 2), m
    while e.p.zurueck:
        e.widerrufen()
        yield 100
    assert (e.p.breite, e.p.hoehe) == (1920, 1080) and not e.p.clips
    e.widerrufen(False)
    yield 200
    assert (e.p.breite, e.p.hoehe) == (1080, 1920)
    e.close()
    yield 400
    app.zeige_start()
    yield 400
    assert len(app.start.zeilen) == 2, "beide Projekte stehen in der Liste"
    foto(app.start, "n5-liste")


def sichern_und_oeffnen(app):
    """Strg+S, Sichern unter …, Öffnen, Letzte Projekte."""
    from liflow import ablegen, ausgabe, einstellungen, umgebung
    from liflow.projekt import Projekt
    ablage = umgebung.ablage()
    assert "lf." in str(ablage), ablage
    stick = ablage.parent / "stick"
    stick.mkdir(parents=True)
    einstellungen.WERTE["quellen_gefragt"] = True
    strg, um = Gdk.ModifierType.CONTROL_MASK, Gdk.ModifierType.SHIFT_MASK
    gesagt = lambda e: e.meldung.text if e.meldung else None
    assert "<Control>o" in app.get_accels_for_action("app.waehlen")

    # Name von LiFlow: einmal fragen, dann nur noch bestätigen
    e = app.neues_projekt()
    yield 600
    e.werkzeug("text")
    e.p.neue_marke(0.5, "Anfang")
    yield 300
    alt = e.p.ordner
    assert e.taste(None, Gdk.KEY_s, 0, strg)
    d = e.get_visible_dialog()
    yield 500
    assert d and d.name.get_text() == alt.name.removesuffix(".liflow") and d.get_response_enabled("ja")
    foto(e, "s1-frage")
    d.name.set_text(" ")
    assert not d.get_response_enabled("ja")
    d.name.set_text("Mein/Film")
    d.emit("response", "ja")
    d.force_close()
    yield 500
    assert e.p.ordner == ablage / "Mein-Film.liflow" and e.p.ordner.is_dir() and not alt.exists() and e.titel.get_text() == "Mein-Film"
    assert gesagt(e) == tr("Gesichert")
    e.meldung = None
    e.taste(None, Gdk.KEY_s, 0, strg)
    assert not e.get_visible_dialog() and gesagt(e) == tr("Gesichert")

    # Menü
    e.projekt_knopf.popup()
    menue = e.projekt_knopf.get_popover()
    yield from warte_auf(menue.get_mapped, 5000)
    yield 600
    # Kein Foto: GTK gibt von einem offenen Menü nichts zum Zeichnen heraus, auch in einem Programm ohne LiFlow nicht (Karte 5432daea).
    eintraege = [w.get_text() for w in alle(menue) if isinstance(w, Gtk.Label) and w.get_mapped() and w.get_text()]
    assert menue.get_mapped() and menue.get_surface().get_mapped() and menue.get_height() > 100 and tr("Öffnen …") in eintraege, eintraege
    e.projekt_knopf.popdown()
    yield 200

    # Sichern unter …: Kopie auf einem anderen Platz, Original bleibt
    original, daten = e.p.ordner, (e.p.ordner / "projekt.json").read_bytes()
    assert e.taste(None, Gdk.KEY_S, 0, strg | um)
    d = e.get_visible_dialog()
    yield 400
    assert not d.get_response_enabled("ja"), "gleicher Name am gleichen Ort"
    foto(e, "s3-unter")
    d.setze_ort(original)                               # im Projekt selbst: daneben
    assert not d.get_response_enabled("ja")
    d.setze_ort(stick)
    assert d.get_response_enabled("ja")
    d.emit("response", "ja")
    d.force_close()
    yield from warte_auf(lambda: e.p.ordner.parent == stick, 8000)
    yield 400
    assert e.p.ordner == stick / "Mein-Film.liflow" and not e.get_visible_dialog() and gesagt(e) == tr("Gesichert")
    e.p.neue_marke(1.0, "Nur in der Kopie")
    e.geaendert()
    assert (original / "projekt.json").read_bytes() == daten and len(Projekt(e.p.ordner).marken) == 2 and len(Projekt(original).marken) == 1

    # Fehler: Meldung, es geht im bisherigen Projekt weiter
    from unittest import mock
    hier = e.p.ordner
    with mock.patch.object(umgebung, "frei", return_value=5):
        e.lege_ab(stick / "Voll.liflow", True)
        yield 700
    d = e.get_visible_dialog()
    assert d and d.get_heading() == tr("Sichern fehlgeschlagen") and d.get_body() == tr("Dort ist zu wenig Speicherplatz.")
    d.force_close()
    yield 300
    assert e.p.ordner == hier and sorted(o.name for o in stick.iterdir()) == ["Mein-Film.liflow"]

    # Umzug auf einen anderen Datenträger: kopieren, dann das alte in den Papierkorb
    echt = Path.rename
    with mock.patch.object(Path, "rename", lambda a, b: (_ for _ in ()).throw(OSError(18, "")) if a == hier else echt(a, b)), \
            mock.patch("liflow.editor.in_papierkorb", return_value=True) as korb:
        e.lege_ab(ablage / "Umzug.liflow", False)
        yield from warte_auf(lambda: e.p.ordner.parent == ablage, 8000)
        yield 300
        assert korb.call_args.args == (hier,) and len(e.p.marken) == 2

    # Schreibend beschäftigt: nichts bewegt sich
    e.holt = 1
    e.sichern_unter()
    assert not e.get_visible_dialog()
    e.holt = 0

    # Umbenennen: der Export findet die Aufnahme danach noch
    stand = e.p.daten()
    e.close()
    yield 500
    e = app.oeffne_gewaehltes(str(ablage / "Umzug.liflow" / "medien"), None) if (ablage / "Umzug.liflow/medien").exists() else app.oeffne_gewaehltes(str(ablage / "Umzug.liflow"), None)
    yield 500
    assert e and e.p.daten() == stand, "nach dem Öffnen alles wieder da"
    assert app.oeffne_gewaehltes(str(stick.parent), e) is None and gesagt(e) == tr("Das ist kein Projekt von LiFlow.")
    e.fuelle_letzte()
    namen = [e.letzte.get_item_attribute_value(i, "label", None).get_string() for i in range(e.letzte.get_n_items())]
    assert namen == ["Mein-Film", "Mein-Film"], namen
    app.activate_action("oeffnen", GLib.Variant("s", str(hier)))
    yield 500
    assert len(app.editoren) == 2 and app.editoren[1].p.ordner == hier
    for x in list(app.editoren):
        x.close()
    yield 500
    app.zeige_start()
    yield 500
    assert len(app.start.zeilen) == 3 and str(hier) in einstellungen.WERTE["projekte"]
    foto(app.start, "s4-start")
    app.start.close()

    ordner = hilfe.projekt("Lang", schnitt=False)
    e = app.oeffne(ordner)
    yield 800
    e.titel.set_text("Kurz")
    e.umbenennen()
    yield 500
    assert e.p.ordner.name == "Kurz.liflow" and all(a.film.is_file() for a in e.p.aufnahmen.values())
    ziel = ablage.parent / "umbenannt.mp4"
    ausgabe.im_eigenen_prozess(e.p, ziel, "720", 30, 30, lambda w: True)
    assert ziel.stat().st_size > 10000
    e.close()
    yield 400


def medien(app):
    """Medienfenster: Quellenzeichen, Quellen einzeln abschalten, Laden abbrechen."""
    from unittest import mock
    from liflow import einstellungen, frei, quellen, umgebung
    from liflow.medienfenster import Einstellungen, Medienfenster
    e = app.oeffne(hilfe.projekt("Medien", schnitt=False))
    yield 800
    e.set_default_size(1280, 820)
    einstellungen.setze("direkt_gefragt", 2)
    farben = iter(("red", "green", "blue", "orange", "purple", "teal"))
    bilder = []
    for i, f in enumerate(farben):
        bilder.append(e.p.ordner.parent.parent / f"b{i}.png")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color={f}:s=320x180", "-frames:v", "1", bilder[-1]], check=True)
    namen = ("PeerTube (ein.sehr.langer.server.example)", "NASA", "Internet Archive", "Wikimedia Commons", "Openverse (flickr)", "Cleveland Museum of Art")
    liste = [quellen._treffer(f"t{i}", f"Titel {i}", "Urheber", "CC BY 4.0", n, f"https://x/{i}.mp4", str(bilder[i]), "mp4", 12) for i, n in enumerate(namen)]
    with mock.patch.object(frei, "suche", side_effect=lambda *a, **k: [dict(t) for t in liste]) as s, mock.patch.object(frei, "vorschau", side_effect=lambda t: t["vorschau"]):
        m = Medienfenster(e)
        m.present(e)
        m.feld.set_text("meer")
        m.feld.emit("activate")
        yield 1200
        foto(e, "m1-quellen")
        text = lambda w: (([w.get_label()] if isinstance(w, Gtk.Label) else []) + [x for k in kinder(w) for x in text(k)])
        assert {"PeerTube", "NASA", "Flickr"} <= set(text(m.ergebnis)), text(m.ergebnis)
        m.arten.set_active_name("musik")
        m.feld.emit("activate")
        yield 600
        foto(e, "m2-musik")
        n, d = s.call_count, Einstellungen()
        d.present(e)
        d.quellen.set_expanded(True)
        yield 900
        foto(e, "m3-schalter")
        zeile = next(w for w in alle(d.quellen) if isinstance(w, Adw.SwitchRow) and w.get_title() == "PeerTube")
        zeile.set_active(False)
        yield 400
        assert einstellungen.WERTE["quellen_aus"] == ["peertube"] and s.call_count == n + 1 and "PeerTube," not in d.netz.get_subtitle()
        zeile.set_active(True)
        yield 300
        assert einstellungen.WERTE["quellen_aus"] == []
        d.force_close()
        m.force_close()
        yield 300

    def langsam(fortschritt):
        for i in range(200):
            fortschritt(i / 200, 200_000_000)
            time.sleep(0.02)
        return bilder[0]
    ordner = e.p.ordner / "medien"
    n, vorher = len(e.p.clips), list(ordner.glob("*"))
    e.medium_holen(langsam, "Groß")
    yield 700
    foto(e, "m4-laden")
    next(w for w in alle(e) if isinstance(w, Gtk.Button) and w.get_label() == tr("Abbrechen") and w.get_mapped()).emit("clicked")
    yield 800
    assert (e.holt, len(e.p.clips), [x for x in ordner.glob("*") if x not in vorher]) == (0, n, []), (e.holt, len(e.p.clips), n, list(ordner.glob("*")))
    e.medium_holen(lambda _f: bilder[0], "Klein")
    yield from warte_auf(lambda: len(e.p.clips) == n + 1, 10000)

    # Umwandeln zeigt den Fortschritt und lässt sich abbrechen; passendes H.264 ist gleich da und wird im Hintergrund schnittfreundlich
    gross, weit = e.p.ordner.parent.parent / "gross.mp4", e.p.ordner.parent.parent / "weit.mp4"
    x264 = ("-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p")
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=2560x1440:r=30:d=25", *x264, gross], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=1280x720:r=30:d=10", *x264, "-g", "400", "-sc_threshold", "0", weit], check=True)
    n, vorher = len(e.p.clips), set(ordner.glob("*"))
    e.medium_holen(lambda _f: gross, "Groß")
    steht = lambda: next((t for t in map(str, text(e)) if t.startswith("„Groß“ wird vorbereitet: ")), None)
    yield from warte_auf(steht, 8000)
    print("Anzeige:", steht())
    foto(e, "m5-vorbereiten")
    ab = time.monotonic()
    next(w for w in alle(e) if isinstance(w, Gtk.Button) and w.get_label() == tr("Abbrechen") and w.get_mapped()).emit("clicked")
    yield from warte_auf(lambda: not e.holt, 3000)
    print(f"Abbrechen: {time.monotonic() - ab:.2f} s")
    assert (len(e.p.clips), set(ordner.glob("*")), umgebung.kinder()) == (n, vorher, []), (n, umgebung.kinder(), list(ordner.glob("*")))
    ab = time.monotonic()
    e.medium_holen(lambda _f: weit, "Weit")
    yield from warte_auf(lambda: len(e.p.clips) == n + 1, 10000)
    datei = ordner / e.p.clip(e.auswahl[1])["datei"]
    erst = datei.stat().st_ino
    print(f"Im Projekt nach {time.monotonic() - ab:.2f} s")
    yield from warte_auf(lambda: datei.stat().st_ino != erst, 15000)
    print(f"Schnittfreundlich nach {time.monotonic() - ab:.2f} s")
    e.gehe(e.spieler.t + 1)
    yield 500
    foto(e, "m6-getauscht")
    assert not list(ordner.glob("*.neu"))
    # Fenster zu, während noch gearbeitet wird
    e.medium_holen(lambda _f: weit, "Weit")
    yield from warte_auf(lambda: list(ordner.glob("*.neu")), 10000)
    e.medium_holen(lambda _f: gross, "Groß")
    yield from warte_auf(steht, 8000)
    da = len(set(ordner.glob("*.mp4"))) - 1
    e.close()
    yield 400
    assert (len(set(ordner.glob("*.mp4"))), list(ordner.glob("*.neu")), umgebung.kinder()) == (da, [], []), (da, list(ordner.glob("*")), umgebung.kinder())

    # Beim nächsten Öffnen geht es weiter; Umbenennen und „Sichern unter …“ währenddessen lassen nichts liegen
    rest = lambda o, *arten: sorted(d.name for a in arten for d in (o / "medien").glob("*." + a))
    alt = e.p.ordner
    assert len(rest(alt, "traege")) == 1, rest(alt, "*")
    # Die neue Fassung wird hier festgehalten, bis beides geprüft ist: Auf einem schnellen Rechner oder nach einer Pause wäre sie sonst
    # schon getauscht, und die Marke zu Recht weg (5432daea).
    from liflow import editor as ed
    from liflow import medien as med
    echt, darf = ed.reiche_nach, threading.Event()

    def als_kopie(name):
        e.sichern_unter()
        yield 400
        e.dialog.name.set_text(name)
        e.dialog.emit("response", "ja")
        yield from warte_auf(lambda: e.p.ordner.name == name + ".liflow", 15000)

    def video(o):
        """(noch zu erledigen, schnittfreundlich) – und in jedem Fall ganz."""
        d = max((o / "medien").glob("m*.mp4"), key=lambda x: x.stat().st_mtime)
        assert med.pruefe(d)[1] > 9.9, (d, med.pruefe(d))
        return d.with_name(d.name + ".traege").exists(), med._abstand(d, lambda _p: None) <= 30 * 1280 * 720

    def gehalten(datei, fortschritt):
        neu = echt(datei, fortschritt)
        try:
            while not darf.wait(0.05):
                fortschritt(1)
        except BaseException:
            neu.unlink(missing_ok=True)
            raise
        return neu
    ed.reiche_nach = gehalten
    e = app.oeffne(alt)
    yield from warte_auf(lambda: rest(alt, "neu"), 10000)
    e.titel.set_text("Umbenannt")
    e.titel.start_editing()
    e.titel.get_delegate() and e.titel.get_delegate().set_text("Umbenannt")
    e.titel.stop_editing(True)
    yield from warte_auf(lambda: e.p.ordner != alt, 5000)
    umbenannt = e.p.ordner
    assert not alt.exists() and rest(umbenannt, "traege")
    yield from warte_auf(lambda: rest(umbenannt, "neu") and e.reicht_nach, 5000)
    yield from als_kopie("Kopie")
    assert rest(umbenannt, "traege") and rest(e.p.ordner, "traege"), ("Original", rest(umbenannt, "*"), "Kopie", rest(e.p.ordner, "*"))
    darf.set()
    ed.reiche_nach = echt
    yield from warte_auf(lambda: not rest(e.p.ordner, "traege", "neu"), 20000)
    yield 500
    assert not rest(umbenannt, "neu") and not e.reicht_nach, rest(umbenannt, "*")
    assert video(e.p.ordner) == (False, True), video(e.p.ordner)
    e.close()
    yield 400
    # Die Umwandlung wird fertig, während kopiert wird: Beide Videos sind ganz und als unerledigt gemerkt, getauscht wird mittendrin nichts
    darf.clear()
    ed.reiche_nach = gehalten
    e = app.oeffne(umbenannt)
    yield from warte_auf(lambda: rest(umbenannt, "neu") and e.reicht_nach, 10000)
    kopiere, mitten = ed.ablegen.kopiere, []

    def langsam(von, nach, fortschritt, ab):
        def zwischen():
            if not mitten:
                darf.set()
                ende = time.monotonic() + 15
                while e.wandelt and time.monotonic() < ende:
                    time.sleep(0.05)
                time.sleep(1.5)                             # Zeit genug für einen falschen Tausch
                mitten.append((not e.wandelt, rest(von, "neu"), rest(von, "traege")))
            return ab()
        return kopiere(von, nach, fortschritt, zwischen)
    ed.ablegen.kopiere = langsam
    yield from als_kopie("Mittendrin")
    ed.ablegen.kopiere, ed.reiche_nach = kopiere, echt
    assert len(mitten) == 1 and mitten[0][0] and mitten[0][1] and mitten[0][2], mitten
    assert e.p.ordner.name == "Mittendrin.liflow" and video(umbenannt) == (True, False), (e.p.ordner, video(umbenannt))
    yield from warte_auf(lambda: not rest(e.p.ordner, "traege", "neu"), 20000)
    assert video(e.p.ordner) == (False, True), video(e.p.ordner)
    e.close()
    yield 400
    # Auch das Original holt es beim Öffnen nach. Danach kopiert: keine Marke mehr, und in beiden liegt die fertige Fassung
    e = app.oeffne(umbenannt)
    yield from warte_auf(lambda: not rest(umbenannt, "traege", "neu"), 20000)
    yield from als_kopie("Danach")
    assert video(umbenannt) == video(e.p.ordner) == (False, True) and e.p.ordner.name == "Danach.liflow", (video(umbenannt), video(e.p.ordner))
    e.close()
    yield 400


def eigene_server(app):
    """Medienserver: eintragen, Quelle wählen, Gruppen, Ausschnitt einsetzen, entfernen. Alles gegen den Nachbau."""
    from unittest import mock
    import medienserver_nachbau as nb
    from liflow import einstellungen, frei, medienserver, quellen
    from liflow.medienfenster import Einstellungen, Medienfenster
    e = app.oeffne(hilfe.projekt("Server", schnitt=False))
    yield 800
    e.set_default_size(1280, 860)
    einstellungen.setze("direkt_gefragt", 2)
    n, bund = nb.Nachbau(e.p.ordner.parent.parent / "emby", film=90), {}
    frei_treffer = [quellen._treffer(f"t{i}", f"Frei {i}", "Urheber", "CC BY 4.0", "NASA", f"https://x/{i}.mp4", str(n.foto), "mp4", 12) for i in range(20)]
    text = lambda w: (([w.get_label()] if isinstance(w, Gtk.Label) and w.get_mapped() else []) + [x for k in kinder(w) for x in text(k)])
    with mock.patch.object(einstellungen, "geheim", bund.get), mock.patch.object(einstellungen, "setze_geheim", lambda k, w, t="": bund.update({k: w}) if w else bund.pop(k, None)), \
            mock.patch.object(frei, "suche", side_effect=lambda *a, **k: [dict(t) for t in frei_treffer]) as s, mock.patch.object(frei, "vorschau", side_effect=lambda t: t["vorschau"]):
        m = Medienfenster(e)
        m.present(e)
        yield 400
        assert not m.wahlknoepfe.get_mapped(), "ohne eigenen Server keine Auswahl"
        m.force_close()
        d = Einstellungen()
        d.present(e)
        yield 400
        d.trage_ein()
        k = d.maske
        assert not k.knopf.get_sensitive()
        k.adresse.set_text(n.ort)
        k.benutzer.set_text("erika.mustermann")
        k.passwort.set_text("falsch")
        k.los()
        yield from warte_auf(lambda: k.knopf.get_sensitive(), 5000)
        assert "Passwort" in k.meldung.get_label() and k.ergebnis is None or SPRACHE != "de"
        yield 300
        foto(e, "e1-falsch")
        k.passwort.set_text(nb.PASSWORT)
        k.los()
        yield from warte_auf(lambda: k.ergebnis, 5000)
        yield 300
        foto(e, "e2-verbunden")
        k.los()
        yield 500
        assert [x["name"] for x in medienserver.liste()] == ["Emby"] and nb.ZEICHEN in bund.values()
        d.trage_ein()                               # zweiter Weg: API-Schlüssel, dann doch nicht
        k = d.maske
        k.adresse.set_text(n.ort)
        k.weg.set_active_name("schluessel")
        k.schluessel.set_text(nb.SCHLUESSEL)
        k.los()
        yield from warte_auf(lambda: k.ergebnis, 5000)
        yield 300
        assert k.auswahl.get_visible()
        foto(e, "e3-schluessel")
        k.force_close()
        yield 300
        assert len(medienserver.liste()) == 1
        rollen = next(w for w in alle(d) if isinstance(w, Gtk.ScrolledWindow))
        rollen.get_vadjustment().set_value(1e6)
        yield 300
        foto(e, "e4-einstellungen")
        d.force_close()

        # Medienfenster: Gruppen, dann nur der eigene Server
        n.langsam = 0.25
        m = Medienfenster(e)
        m.present(e)
        yield 150
        gruppen = [g for g in kinder(m.ergebnis)]
        oben = lambda: gruppen[1].compute_bounds(m.ergebnis)[1].get_y()
        vorher = oben()
        yield 3000
        n.langsam = 0.0
        assert len(gruppen) == 2 and abs(oben() - vorher) < 1 and len(gruppen[0].gesehen) == 4 and not s.called, (len(gruppen), vorher, oben(), gruppen[0].gesehen)
        m.feld.set_text("wald")
        m.feld.emit("activate")
        yield 1200
        foto(e, "e5-alle")
        gruppen = [g for g in kinder(m.ergebnis)]
        assert s.call_count == 1 and gruppen[0].gesehen and len(gruppen[1].gesehen) == 12
        m.wahlknoepfe.set_active_name(medienserver.liste()[0]["id"])
        yield 1500
        assert s.call_count == 1, "nur der eigene Server gewählt: nichts geht ins Internet"
        assert {a.get_name() for i in range(m.arten.get_n_toggles()) for a in [m.arten.get_toggle(i)]} == {"video", "bild", "musik"}
        m.feld.set_text("")
        m.feld.emit("activate")
        yield 1500
        foto(e, "e6-emby")
        g = m.ergebnis.get_first_child()
        assert len(g.gesehen) == 30 and g.knopf and "Filme" in [k.get_label() for k in kinder(m.themen)]
        g.knopf.emit("clicked")
        yield 1200
        assert len(g.gesehen) == 42 and not g.knopf and s.call_count == 1 and n.hoechstens == 1, (len(g.gesehen), n.hoechstens)
        m.arten.set_active_name("musik")
        yield 700
        foto(e, "e7-musik")
        z = next(k for k in alle(m.ergebnis) if isinstance(k, Gtk.Button) and k.get_tooltip_text() == tr("Anhören"))
        z.emit("clicked")
        yield 900
        assert m.spieler and m.bruecke and m.bruecke.bytes
        m.arten.set_active_name("video")
        yield 900
        assert not m.spieler and not m.bruecke

        # Ausschnitt
        clips = len(e.p.clips)
        next(k for k in alle(m.ergebnis) if isinstance(k, Gtk.Button) and k.has_css_class("kachel")).emit("clicked")
        yield from warte_auf(lambda: m.ausschnitt.dauer, 5000)
        x = m.ausschnitt
        x.felder[0].set_text("0:40")
        x.lies(0)
        x.felder[1].set_text("43,5")
        x.lies(1)
        assert x.zeiten == [40.0, 43.5], x.zeiten
        x.felder[1].set_text("quatsch")
        x.lies(1)
        assert x.zeiten == [40.0, 43.5]
        yield from warte_auf(lambda: x.stand == [40.0, 43.5], 8000)
        yield 300
        foto(e, "e8-ausschnitt")
        x.nimm()
        yield from warte_auf(lambda: len(e.p.clips) == clips + 1, 20000)
        yield 500
        c = e.p.clips[-1]
        assert abs(c["dauer"] - 3.5) < 0.1 and c["herkunft"] == "Emby" and "quelle" not in c and not e.p.quellen(), c
        foto(e, "e9-eingesetzt")
        n.zu()                                      # Server weg: verständliche Meldung, freie Medien trotzdem da
        einstellungen.setze("medienquelle", "alle")
        medienserver.server(medienserver.liste()[0]["id"]).zu()
        m = Medienfenster(e)
        m.present(e)
        m.feld.set_text("wald")
        m.feld.emit("activate")
        yield 1500
        assert tr("Der Server antwortet nicht.") in text(m.ergebnis) and len(list(kinder(m.ergebnis))[1].gesehen) == 12
        foto(e, "e10-ausfall")
        d = Einstellungen()
        d.present(e)
        d.entferne(medienserver.liste()[0])
        yield 300
        d.frage.emit("response", "ja")
        d.frage.force_close()
        yield 500
        assert not medienserver.liste() and not bund and not m.wahlknoepfe.get_mapped()
        d.force_close()
        m.force_close()
    e.close()
    yield 400


def rettung_ablauf(app):
    """Liegen gebliebene Aufnahmen: in der Liste erkennbar, beim Öffnen hergestellt; Absturz mitten in der Aufnahme; Unlesbares nennt den Ort."""
    from liflow import ablegen, rettung, umgebung
    offen = {"basis": 0, "breite": 0, "hoehe": 0, "kamera": False, "ton": True, "mikrofon": False, "beginn": 0, "offen": {"fenster": False, "pausen": []}}

    def roh(ordner, mit=True, ganz=0.8):
        """Eine abgeschnittene Matroska-Datei, wie sie nach einem Absturz daliegt."""
        ordner.mkdir(parents=True)
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=640x480:r=30:d=4", "-f", "lavfi", "-i", "sine=d=4", "-pix_fmt", "yuv420p", "-g", "30", "-c:a", "aac", "-cluster_time_limit", "250",
                        ordner / "x.mkv"], check=True)
        daten = (ordner / "x.mkv").read_bytes()
        (ordner / "x.mkv").unlink()
        (ordner / rettung.ROH).write_bytes(daten[:int(len(daten) * ganz)])
        if mit:
            (ordner / "aufnahme.json").write_text(json.dumps(offen))
    wo = umgebung.ablage()
    a, b, c = wo / "Abgestürzt.liflow", wo / "Ohne Angaben.liflow", wo / "Unlesbar.liflow"
    roh(a)
    roh(b, False)
    c.mkdir()
    (c / rettung.ROH).write_bytes(b"nichts" * 1000)
    assert set(ablegen.letzte()) >= {a, b, c}
    app.zeige_start()
    yield 900
    foto(app.start, "r1-liste")
    texte = {z.get_title(): z.get_subtitle() for z in app.start.zeilen}
    assert all(texte[n].startswith(tr("Unterbrochen, beim Öffnen wiederhergestellt")) for n in ("Abgestürzt", "Ohne Angaben")), texte
    for ordner in (a, b):
        assert app.oeffne(ordner, fragen=False) is None
        yield from warte_auf(lambda: app.editor_fuer(ordner), 15000)
        yield 700
        e = app.editor_fuer(ordner)
        assert 2.2 < e.p.laenge < 4 and not rettung.noetig(ordner) and not (ordner / rettung.ROH).exists(), (e.p.laenge, list(ordner.iterdir()))
        assert e.get_visible_dialog() is not None
        if ordner == a:
            foto(e, "r2-hergestellt")
        e.get_visible_dialog().force_close()
        yield 300
    # nicht zu retten: nichts wird gelöscht, die Meldung nennt den Ort
    assert app.oeffne(c, fragen=False) is None
    yield from warte_auf(lambda: app.start and app.start.get_visible_dialog(), 15000)
    yield 500
    foto(app.start, "r3-unlesbar")
    assert str(c / rettung.ROH) in app.start.get_visible_dialog().get_body() and "Errno" not in app.start.get_visible_dialog().get_body() and (c / rettung.ROH).stat().st_size == 6000
    app.start.get_visible_dialog().force_close()
    yield 600
    print("weitere Aufnahme")
    # weitere Aufnahme in einem offenen Projekt, der Aufnahmeprozess stürzt ab: Sie kommt trotzdem an ihre Stelle
    e = app.editor_fuer(a)
    lang = e.p.laenge
    app.ziel, app.ordner = (e, 1.0), e.p.neuer_aufnahmeordner()
    roh(app.ordner)
    (app.ordner / rettung.WARTET).touch()
    app.halte()
    app.fertig({"art": "fehler", "fehler": "abgestürzt"})
    yield from warte_auf(lambda: e.p.laenge > lang + 2, 15000)
    yield 500
    assert not (e.p.ordner / "weitere/1" / rettung.WARTET).exists() and any(abs(x["ab"] - 1.0) < 1e-6 and x["art"] == "film" and x["von"] >= 1e5 for x in e.p.clips)
    foto(e, "r4-weitere")
    if e.get_visible_dialog():
        e.get_visible_dialog().force_close()
    # LiFlow selbst war weg, bevor die Aufnahme in den Film kam: beim nächsten Öffnen kommt sie ans Ende
    lang = e.p.laenge
    e.close()
    yield 500
    n = a / "weitere/2"
    roh(n)
    (n / rettung.WARTET).touch()
    app.oeffne(a, fragen=False)
    yield from warte_auf(lambda: app.editor_fuer(a), 15000)
    yield 700
    e = app.editor_fuer(a)
    assert e.p.laenge > lang + 2 and not (n / rettung.WARTET).exists(), (e.p.laenge, lang)
    e.close()
    yield 400
    # noch einmal geöffnet: nichts kommt doppelt
    assert app.oeffne(a, fragen=False)
    yield 500
    assert abs(app.editor_fuer(a).p.laenge - e.p.laenge) < 1e-6
    yield 300


def immich(app):
    """Immich neben Emby: Maske, Alben, Live-Foto. Alles gegen den Nachbau."""
    from unittest import mock
    import medienserver_nachbau as nb
    from liflow import einstellungen, frei, medienserver
    from liflow.medienfenster import Einstellungen, Medienfenster
    e = app.oeffne(hilfe.projekt("Immich", schnitt=False))
    yield 800
    e.set_default_size(1280, 860)
    n, bund = nb.ImmichNachbau(e.p.ordner.parent.parent / "immich", rechte=("asset.read", "asset.view", "asset.download")), {}
    with mock.patch.object(einstellungen, "geheim", bund.get), mock.patch.object(einstellungen, "setze_geheim", lambda k, w, t="": bund.update({k: w}) if w else bund.pop(k, None)), \
            mock.patch.object(frei, "suche", return_value=[]) as s:
        d = Einstellungen()
        d.present(e)
        d.trage_ein()
        k = d.maske
        yield 400
        k.adresse.set_text(n.ort)
        k.name.set_text("Meine Fotos")
        k.weg.set_active_name("schluessel")
        yield 300
        foto(e, "i1-maske")
        k.schluessel.set_text(nb.IMMICH)
        k.los()
        yield from warte_auf(lambda: k.ergebnis, 5000)
        yield 300
        assert "album.read" in k.meldung.get_label() and not k.auswahl.get_visible()
        foto(e, "i2-verbunden")
        n.rechte = ("all",)
        k.los()
        yield 500
        assert [x["name"] for x in medienserver.liste()] == ["Meine Fotos"] and "hinweis" not in medienserver.liste()[0]
        d.force_close()
        einstellungen.setze("medienquelle", medienserver.liste()[0]["id"])
        m = Medienfenster(e)
        m.present(e)
        m.arten.set_active_name("bild")
        yield 1800
        foto(e, "i3-fotos")
        g = m.ergebnis.get_first_child()
        assert len(g.gesehen) >= 25 and g.knopf and not s.called
        alben = next(w for w in kinder(m.themen) if isinstance(w, Gtk.MenuButton) and w.get_label() == tr("Alben"))
        alben.popup()
        yield 600
        foto(e, "i4-alben")
        next(w for w in alle(alben.get_popover()) if isinstance(w, Gtk.ListBoxRow)).activate()
        yield 900
        assert len(m.ergebnis.get_first_child().gesehen) == 1
        m.feld.set_text("live")
        next(w for w in kinder(m.themen) if isinstance(w, Gtk.Button) and w.get_label() == tr("Neueste")).emit("clicked")
        m.feld.set_text("live")
        m.feld.emit("activate")
        yield 1000
        clips = len(e.p.clips)
        next(w for w in alle(m.ergebnis) if isinstance(w, Gtk.Button) and w.has_css_class("kachel")).emit("clicked")
        yield 500
        foto(e, "i5-live")
        m.frage.emit("response", "bewegung")
        m.frage.force_close()
        yield from warte_auf(lambda: len(e.p.clips) == clips + 1, 20000)
        assert e.p.clips[-1]["art"] == "video" and e.p.clips[-1]["herkunft"] == "Meine Fotos" and not s.called
        yield 400
        foto(e, "i6-eingesetzt")
        medienserver.entfernen(medienserver.liste()[0]["id"])
        assert not bund
    n.zu()
    e.close()
    yield 400


def kinder(w):
    k = w.get_first_child()
    while k:
        yield k
        k = k.get_next_sibling()


def alle(w):
    yield w
    for k in kinder(w):
        yield from alle(k)


def zeilen(w, titel):
    """Die sichtbaren Zeilen mit diesen Titeln."""
    return [z for z in alle(w) if isinstance(z, Adw.ActionRow) and z.get_title() in titel and z.get_mapped()]


def volle_platte(app):
    """9227e31f: Hinweis, solange nichts gesichert ist, Nachfrage beim Schließen, letzter guter Stand."""
    import errno
    from unittest import mock
    from liflow import editor
    from liflow.projekt import Projekt
    editor.Editor.NOCHMAL = 1
    voll = lambda: mock.patch("liflow.projekt.os.fsync", side_effect=OSError(errno.ENOSPC, "voll"))
    ordner = hilfe.projekt(tr("Urlaub"), schnitt=False)
    marken = lambda: [m["name"] for m in Projekt(ordner).marken]
    e = app.oeffne(ordner)
    yield 900
    assert not e.hinweisleiste.get_revealed()
    with voll():
        e.p.neue_marke(0.5, "Eins")
        e.geaendert()
        yield 1700                      # auch der zweite Versuch scheitert
        assert e.hinweisleiste.get_revealed() and "voll" in e.hinweisleiste.get_title() and not e.hinweisleiste.get_button_label()
        foto(e, "v1-voll")
        e.close()
        yield 600
        d = e.dialog
        assert e in app.editoren and e.get_visible() and d.get_default_response() == d.get_close_response() == "offen"
        foto(e, "v2-nachfrage")
        d.emit("response", "offen")
        d.force_close()
        yield 400
        assert e in app.editoren and not e.geschlossen
    yield 1600                          # Platz da: von selbst gesichert
    assert not e.hinweisleiste.get_revealed() and not e.nochmal and marken() == ["Eins"], marken()

    e.p.neue_marke(1.0, "Zwei")
    with mock.patch("liflow.projekt.os.fsync", side_effect=OSError(errno.EIO, "kaputt")):
        e.p.neue_marke(1.5, "Drei")
        yield 300
        assert e.hinweisleiste.get_button_label() == tr("Noch einmal")
        foto(e, "v3-anders")
        e.close()
        yield 400
        d = e.dialog
        d.emit("response", "zu")
        d.force_close()
        yield 900
        assert e not in app.editoren and e.geschlossen and not e.nochmal
    assert marken() == ["Eins", "Zwei"], marken()

    (ordner / "projekt.json").write_text("")
    e = app.oeffne(ordner)
    yield 900
    d = e.get_visible_dialog()
    assert d and "Urlaub" in d.get_heading() and time.strftime("%H:%M", time.localtime((ordner / "projekt.vorige.json").stat().st_mtime)) in d.get_body()
    assert [m["name"] for m in e.p.marken] == ["Eins"]
    foto(e, "v4-letzter-stand")
    d.force_close()
    e.close()
    yield 900
    assert e not in app.editoren

    for n in ("projekt.json", "projekt.vorige.json"):
        (ordner / n).write_text("x")
    assert app.oeffne(ordner) is None
    yield 700
    foto(app.start, "v5-unlesbar")
    assert app.frage and "beschädigt" in app.frage.get_body() and (ordner / "projekt.json").read_text() == "x"


def doppelt(app):
    """Karte 4910434a: Während die erste Aufnahme gesichert wird, beginnt in keiner Art eine zweite; die erste öffnet sich, danach geht wieder jede."""
    from liflow import aufnahme, einstellungen, umgebung
    from liflow.rettung import ROH
    laeuft = "import json,sys\ndef sag(a): print(json.dumps({'art': a}), flush=True)\nsag('laeuft')\nfor z in sys.stdin:\n    if z.strip() == 'stopp': sag('sichert')\n    if z.strip() == 'ende': break\nprint(json.dumps({'art': 'fehler', 'fehler': 'Abbruch'}), flush=True)"
    begonnen, bilder = [], []

    def starte(ordner, *_, **__):
        ordner.mkdir(parents=True, exist_ok=True)
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=640x480:r=30:d=2", "-pix_fmt", "yuv420p", "-g", "30", "-f", "matroska", ordner / ROH], check=True)
        begonnen.append((subprocess.Popen([sys.executable, "-c", laeuft], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True), ordner))
        return begonnen[-1][0]
    aufnahme.starte_prozess, aufnahme.standbild = starte, lambda g, zeige: bilder.append(g) or zeige(0)
    einstellungen.WERTE["mikrofon"] = einstellungen.WERTE["kamera"] = False
    umgebung.frei = lambda *_: 10 * umgebung.MIN_FREI                          # die unsichtbare Sitzung liegt im Arbeitsspeicher
    arten = ("bildschirm", "fenster", "bereich")
    for erste in arten:
        einstellungen.WERTE["quelle"] = erste
        app.zeige_start()
        yield 500
        bilder.clear()
        app.start.aufnehmen()
        if erste == "bereich":                  # die Auswahl selbst braucht einen echten Bildschirm: Danach geht es genauso weiter
            yield from warte_auf(lambda: bilder)
            app.nimm_auf((0, 0, 200, 100))
        yield from warte_auf(lambda: app.prozess, 8000)
        prozess, ordner = begonnen[-1]
        anzahl = len(begonnen)
        app.stopp()
        yield from warte_auf(lambda: app.sichert and app.start and app.start.get_visible(), 8000)
        bilder.clear()
        for zweite in arten:
            einstellungen.WERTE["quelle"] = zweite
            app.start.knopf.emit("clicked")
            yield 400
            assert app.start.stapel.get_visible_child_name() == "start" and not bilder, (erste, zweite, "Countdown oder Auswahl begonnen")
            app.nimm_auf()                      # ein Countdown oder eine Auswahl von vorher
            assert len(begonnen) == anzahl and app.prozess is prozess and app.ordner == ordner, (erste, zweite, "zweite Aufnahme begonnen")
        foto(app.start, f"d-{erste}")
        prozess.stdin.write("ende\n")
        prozess.stdin.flush()
        yield from warte_auf(lambda: app.editor_fuer(ordner), 15000)
        yield 1500
        e = app.editor_fuer(ordner)
        assert app.prozess is None and not app.sichert and e.p.laenge > 1 and app.arbeit == 1, (app.prozess, app.sichert, app.arbeit)
        if e.get_visible_dialog():
            e.get_visible_dialog().force_close()
        e.close()
        yield 500
    assert len(begonnen) == 3


def main():
    if os.environ.get("ABLAUF") == "doppelt":
        laufe(doppelt)
    if os.environ.get("ABLAUF") == "voll":
        laufe(volle_platte)
    if os.environ.get("ABLAUF") == "rettung":
        laufe(rettung_ablauf)
    if os.environ.get("ABLAUF") == "immich":
        laufe(immich)
    if os.environ.get("ABLAUF") == "server":
        laufe(eigene_server)
    if os.environ.get("ABLAUF") == "medien":
        laufe(medien)
    if os.environ.get("ABLAUF") == "neu":
        laufe(neue_projekte)
    if os.environ.get("ABLAUF") == "ablage":
        laufe(sichern_und_oeffnen)
    ordner = Path(os.environ["PROJEKT"]) if os.environ.get("PROJEKT") else hilfe.projekt(tr("Fenster"))
    laufe(lambda app: ablauf(app, ordner))


def laufe(was):
    app = App()
    app.register(None)
    app.halte()
    ergebnis = [1]
    gang = was(app)

    def weiter():
        try:
            GLib.timeout_add(next(gang), weiter)
        except StopIteration:
            ergebnis[0] = 0
            app.quit()
        except Exception:
            traceback.print_exc()
            app.quit()
        return False
    GLib.idle_add(weiter)
    GLib.timeout_add_seconds(110, app.quit)
    app.connect("command-line", lambda *_: 0)
    app.run([])
    print("bestanden" if not ergebnis[0] else "NICHT bestanden")
    os._exit(ergebnis[0])


main()
