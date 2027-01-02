"""Spurenmodell ohne Oberfläche:  python3 -m unittest discover -s tests"""
import copy
import errno
import json
import shutil
import subprocess
import sys
import time
import unittest
from unittest import mock
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent.parent)]
import hilfe  # noqa: E402

from liflow import ausgabe, bewegung  # noqa: E402
from liflow.projekt import Projekt, wert  # noqa: E402

ALT = hilfe.projekt("Alt")
NEU = hilfe.projekt("Neu", schnitt=False)
ALTE_DATEI = (ALT / "projekt.json").read_text()


def frisch(ordner=NEU):
    for name in ("projekt.json", "projekt.vorige.json"):           # fehlt nur die erste, gilt die Fassung davor
        (ordner / name).unlink(missing_ok=True)
    if ordner == ALT:
        (ordner / "projekt.json").write_text(ALTE_DATEI)
    return Projekt(ordner)


class Sichern(unittest.TestCase):
    """9227e31f: Eine volle Platte oder eine beschädigte Datei kostet keinen Schnitt."""
    def setUp(self):
        self.p = frisch()
        self.datei, self.davor = NEU / "projekt.json", NEU / "projekt.vorige.json"
        self.addCleanup(lambda: [d.unlink() for d in NEU.glob("projekt.*")])

    def schneide(self, t, p=None):
        (p or self.p).neue_marke(t, f"Marke {t}")

    def marken(self):
        return [m["name"] for m in Projekt(NEU).marken]

    def voll(self, nr=errno.ENOSPC):
        return mock.patch("liflow.projekt.os.fsync", side_effect=OSError(nr, "voll"))

    def test_volle_platte(self):
        gesagt = []
        self.p.bei_sichern = lambda: gesagt.append(self.p.ungesichert)
        self.schneide(1)
        vorher = self.datei.read_text()
        with self.voll():
            self.schneide(2)
            self.assertEqual((self.p.ungesichert, self.datei.read_text(), (NEU / "projekt.json.neu").exists()), ("voll", vorher, False))
            self.assertFalse(self.p.sichern())
            self.assertRaises(OSError, self.p.sichern, streng=True)
        with self.voll(errno.EIO):
            self.p.sichern()
        self.assertTrue(self.p.sichern())
        self.assertEqual((gesagt, self.marken()), (["voll", "anders", None], ["Marke 1", "Marke 2"]))

    def test_ordner_weg(self):
        weg = NEU.with_name("Weg.liflow")
        NEU.rename(weg)
        try:
            self.schneide(1)
            self.assertEqual((self.p.ungesichert, NEU.exists()), ("ordner", False))
        finally:
            weg.rename(NEU)
        self.assertTrue(self.p.sichern())

    def test_beschaedigt(self):
        for kaputt in ("", '{"fassung": 2, "da', "[]"):
            self.p = frisch()
            self.schneide(1)
            self.schneide(2)
            self.datei.write_text(kaputt)
            p = Projekt(NEU)
            self.assertEqual(([m["name"] for m in p.marken], p.geholt, self.datei.read_text()), (["Marke 1"], self.davor.stat().st_mtime, kaputt))
            self.schneide(3, p)
            self.assertEqual(self.marken(), ["Marke 1", "Marke 3"])
            self.assertIn(kaputt, [d.read_text() for d in NEU.glob("projekt.beschaedigt-*")])
            self.assertIsNone(Projekt(NEU).geholt)

    def test_abbruch_vor_dem_letzten_schritt(self):
        """Danach liegt noch eine projekt.json da; und fehlt sie aus anderem Grund, gilt die Fassung davor."""
        self.schneide(1)
        self.schneide(2)
        self.datei.write_text("kaputt")
        p, ersetze = Projekt(NEU), Path.replace
        with mock.patch.object(Path, "replace", lambda d, ziel: (_ for _ in ()).throw(KeyboardInterrupt) if Path(ziel) == self.datei else ersetze(d, ziel)):
            self.assertRaises(KeyboardInterrupt, self.schneide, 3, p)
        self.assertEqual((self.datei.read_text(), self.marken()), ("kaputt", ["Marke 1"]))
        self.datei.unlink()
        p = Projekt(NEU)
        self.assertEqual(([m["name"] for m in p.marken], p.geholt), (["Marke 1"], self.davor.stat().st_mtime))
        self.schneide(4, p)
        self.assertEqual((self.marken(), [m["name"] for m in json.loads(self.davor.read_text())["marken"]]), (["Marke 1", "Marke 4"], ["Marke 1"]))

    def test_beide_unlesbar(self):
        self.schneide(1)
        self.datei.write_text("x")
        self.davor.write_text("y")
        self.assertRaisesRegex(ValueError, "nichts daran geändert", Projekt, NEU)
        self.assertEqual((self.datei.read_text(), self.davor.read_text(), list(NEU.glob("projekt.beschaedigt-*"))), ("x", "y", []))

    def test_ohne_verknuepfung(self):
        with mock.patch("liflow.projekt.os.link", side_effect=PermissionError(errno.EPERM, "FAT")):
            self.schneide(1)
            self.schneide(2)
        self.assertEqual([m["name"] for m in json.loads(self.davor.read_text())["marken"]], ["Marke 1"])

    def test_unberuehrtes_verschwindet_ganz(self):
        p = Projekt.neu(NEU.with_name("Leer.liflow"))
        p.neue_marke(1, "x")
        p.widerrufen()
        self.assertTrue((p.ordner / "projekt.vorige.json").exists())
        self.assertTrue(p.entferne_unberuehrtes())
        self.assertFalse(p.ordner.exists())


class Spuren(unittest.TestCase):
    def arten(self, p):
        return [next(c["art"] for c in p.clips if c["spur"] == s["nr"]) for s in p.spuren]

    def finde(self, p, art):
        return next(c for c in p.clips if c["art"] == art)

    def test_umzug(self):
        p = frisch(ALT)
        self.assertEqual(self.arten(p), ["text", "kamera", "bild", "film", "ton", "mikrofon", "musik"])
        self.assertEqual((ALT / "projekt-fassung1.json").read_text(), ALTE_DATEI)
        self.assertAlmostEqual(p.laenge, 4.5)
        self.assertAlmostEqual(p.gesamt, 8.5)
        self.assertEqual([(round(c["ab"], 3), round(p.ende(c), 3)) for c in p.clips if c["art"] == "text"], [(0, 1), (4, 4.5)])
        v = self.finde(p, "video")
        self.assertEqual([round(v[k], 3) for k in ("ab", "von", "bis", "tempo")], [3.25, 0.5, 2.5, 2])
        self.assertEqual(self.finde(p, "mikrofon")["laut"], 0.5)
        k = self.finde(p, "kamera")                     # am Rand festgehalten wie früher
        self.assertAlmostEqual(k["x"], 1 - 0.24 * 768 * 1.25 / 2 / 1366)
        stand = copy.deepcopy(p.stand())
        self.assertEqual(Projekt(ALT).stand(), stand)   # zweites Öffnen ändert nichts
        self.assertEqual(len({c["nr"] for c in p.clips}), len(p.clips))

    def test_neuere_fassung_bleibt_unberuehrt(self):
        frisch()
        d = json.loads((NEU / "projekt.json").read_text())
        (NEU / "projekt.json").write_text(json.dumps({**d, "fassung": 99}))
        with self.assertRaises(ValueError):
            Projekt(NEU)
        self.assertEqual(json.loads((NEU / "projekt.json").read_text())["fassung"], 99)

    def test_teilen_verbunden_und_widerrufen(self):
        p = frisch()
        vorher = p.stand()
        rechts = p.teilen(self.finde(p, "film"), 2.0)
        self.assertEqual(len(p.clips), 8)
        self.assertEqual({c["art"] for c in p.verbunden(rechts)}, {"film", "kamera", "ton", "mikrofon"})
        self.assertTrue(all(c["ab"] == 2 and c["von"] == 2 for c in p.verbunden(rechts)))
        self.assertIsNone(p.teilen(rechts, 2.05))
        p.widerrufen()
        self.assertEqual(p.stand(), vorher)
        p.wiederholen()
        self.assertEqual(len(p.clips), 8)

    def test_loeschen_rueckt_nach(self):
        for luecke, ab in ((False, 1.0), (True, 2.0)):
            p = frisch()
            mitte = p.teilen(self.finde(p, "film"), 1.0)
            ende = p.teilen(mitte, 2.0)
            self.assertTrue(p.loeschen(mitte, luecke))
            self.assertAlmostEqual(ende["ab"], ab)
            self.assertAlmostEqual(p.laenge, 5.0 if not luecke else 6.0)
            self.assertEqual(len(p.luecken()), int(luecke))
        p.luecken_schliessen()
        self.assertAlmostEqual(p.laenge, 5.0)

    def test_verbundener_ton_wirkt_wie_die_aufnahme(self):
        p = frisch()
        r = p.teilen(self.finde(p, "film"), 2.0)
        p.tempo_roh(self.finde(p, "ton"), 2.0)
        self.assertAlmostEqual(r["ab"], 1.0)
        p.loeschen(self.finde(p, "ton"))
        self.assertEqual((r["ab"], len(p.clips)), (0.0, 4))

    def test_letzter_bleibt(self):
        p = frisch()
        self.assertFalse(p.loeschen(p.clips[0]))

    def test_loesen_verschieben_verbinden(self):
        p = frisch()
        k, f = self.finde(p, "kamera"), self.finde(p, "film")
        self.assertIsNone(p.partner(k))
        p.loesen(k)
        p.verschieben_roh({k["nr"]: dict(k)}, 2.0)
        self.assertEqual((k["ab"], f["ab"]), (2.0, 0.0))
        p.verschieben_roh({k["nr"]: dict(k)}, -9)
        self.assertEqual(k["ab"], 0)
        p.verbinden(k)
        self.assertEqual(len(p.verbunden(f)), 4)

    def test_kuerzen_grenzen(self):
        p = frisch()
        f = self.finde(p, "film")
        alle = {c["nr"]: dict(c) for c in p.kante(f, True)}
        self.assertEqual(len(alle), 4)
        p.kuerzen_roh(alle, 1.5, True)
        self.assertEqual([(c["ab"], c["von"]) for c in p.clips], [(1.5, 1.5)] * 4)
        p.kuerzen_roh({c["nr"]: dict(c) for c in p.clips}, -9, True)
        self.assertEqual([(c["ab"], c["von"]) for c in p.clips], [(0, 0)] * 4)
        p.kuerzen_roh({c["nr"]: dict(c) for c in p.clips}, 9, False)
        self.assertTrue(all(abs(c["bis"] - p.dauer) < 1e-9 for c in p.clips))
        t = p.neuer_text(1.0)
        p.kuerzen_roh({t["nr"]: dict(t)}, 9, False)     # Text hat kein Ende
        self.assertAlmostEqual(p.ende(t), 13)

    def test_reihenfolge_im_bild(self):
        p = frisch()
        t = p.neuer_text(0)
        m = p.neues_medium(0, {"typ": "bild", "datei": "b.png", "seite": 4 / 3, "titel": "B"})
        self.assertEqual([c["art"] for c in p.sichtbare(1)], ["film", "bild", "kamera", "text"])
        f = self.finde(p, "film")
        f["spur"] = p.neue_spur_roh(0)
        self.assertEqual(p.sichtbare(1)[-1]["art"], "film")
        self.assertEqual(p.neuer_text(0)["spur"], p.spuren[0]["nr"])        # neuer Text liegt nie hinter dem Film
        m2 = {**m, "nr": p.neue_nr(), "ab": 0.5}
        p.clips.insert(0, m2)                           # gleiche Spur: der spätere liegt vorn
        reihe = [c["nr"] for c in p.sichtbare(1)]
        self.assertGreater(reihe.index(m2["nr"]), reihe.index(m["nr"]))
        self.assertTrue(t["spur"])

    def test_spur_ausgeblendet_oder_stumm(self):
        p = frisch()
        spur = {c["art"]: s for c in p.clips for s in p.spuren if s["nr"] == c["spur"]}
        spur["kamera"]["aus"] = True
        self.assertEqual([c["art"] for c in p.sichtbare(1)], ["film"])
        t = p.neuer_text(0)
        next(s for s in p.spuren if s["nr"] == t["spur"])["aus"] = True
        self.assertNotEqual(p.neuer_text(4)["spur"], t["spur"])             # Neues landet nie auf einer ausgeblendeten Spur
        spur["ton"]["stumm"] = spur["mikrofon"]["stumm"] = True
        self.assertIsNone(ausgabe.mische_ton(p, hilfe.ORT / "still.wav"))

    def test_text_teilen_blendet_nicht(self):
        p = frisch()
        t = p.neuer_text(0)
        n = p.teilen(t, 1.0)
        self.assertEqual((t["aus"], n["ein"], n["von"], round(n["bis"], 3)), (0, 0, 0, 2))

    def test_tempo_rueckt_nach(self):
        p = frisch()
        f = self.finde(p, "film")
        r = p.teilen(f, 2.0)
        p.tempo_roh(f, 2.0)
        self.assertAlmostEqual(r["ab"], 1.0)
        self.assertAlmostEqual(p.laenge, 5.0)
        self.assertTrue(all(c["tempo"] == 2 for c in p.verbunden(f)))

    def test_ton_in_voller_laenge(self):
        p = frisch(ALT)
        ziel = hilfe.ORT / "t.wav"
        self.assertEqual(ausgabe.mische_ton(p, ziel).wait(), 0)
        self.assertAlmostEqual((ziel.stat().st_size - 78) / 4 / 48000, p.gesamt, places=2)

    def test_bildwerte(self):
        """Rotes Bild, mittig: Farbe, Deckkraft, Zuschnitt und Drehung ergeben genau die erwarteten Punkte."""
        from liflow.medien import Bildquellen
        from liflow.szene import Zeichner
        p = frisch()
        p.clips = [next(c for c in p.clips if c["art"] == "ton")]           # sonst schwarz
        m = p.neues_medium(0, {"typ": "bild", "datei": "b.png", "seite": 4 / 3, "titel": "B"})
        m.update(ein=0, aus=0, groesse=0.5)
        z, q = Zeichner(400, 224), Bildquellen(p)
        self.addCleanup(lambda: (z.zu(), q.zu()))

        def punkte(*orte, **werte):
            vorher = dict(m)
            m.update(werte)
            d = z.bild(p, None, 1.0, q)
            m.clear()
            m.update(vorher)
            return [tuple(d[(y * 400 + x) * 4 + k] for k in (2, 1, 0)) for x, y in orte]

        def nah(a, b):
            self.assertTrue(all(abs(v - w) <= 3 for p, r in zip(a, b) for v, w in zip(p, r)), (a, b))
        mitte, links, ecke = (200, 112), (135, 112), (128, 59)              # Bild: 149 × 112 Punkte
        nah(punkte(mitte, links, ecke), [(254, 0, 0)] * 3)
        nah(punkte(mitte, helligkeit=0.5), [(127, 0, 0)])
        nah(punkte(mitte, saettigung=0), [(54, 54, 54)])
        nah(punkte(mitte, kontrast=0.5), [(191, 64, 64)])
        nah(punkte(mitte, deckkraft=0.5), [(127, 0, 0)])
        nah(punkte(mitte, links, zl=0.2), [(254, 0, 0), (0, 0, 0)])
        nah(punkte(mitte, links, dreh=90), [(254, 0, 0), (0, 0, 0)])
        nah(punkte(mitte, ecke, ecken=1), [(254, 0, 0), (0, 0, 0)])

    def test_ausgabe_im_eigenen_prozess(self):
        p = frisch(ALT)
        ziel, werte = hilfe.ORT / "prozess.mp4", []
        ausgabe.im_eigenen_prozess(p, ziel, "720", 30, 25, lambda w: werte.append(w))
        self.assertTrue(ziel.exists() and werte[-1] == 1.0)
        with self.assertRaises(ausgabe.Abbruch):
            ausgabe.im_eigenen_prozess(p, hilfe.ORT / "ab.mp4", "720", 30, 25, lambda w: w < 0.1)
        self.assertEqual(list(hilfe.ORT.glob("*ab.mp4*")), [])
        with self.assertRaises(RuntimeError):
            ausgabe.im_eigenen_prozess(p, hilfe.ORT / "fehlt/x.mp4", "720", 30, 25, lambda w: None)

    # ---- Keyframes ----
    def bewegt(self, p):
        """Rotes Bild von 0 bis 5 s mit drei Keyframes je Wert und verschiedenen Kurven."""
        m = p.neues_medium(0, {"typ": "bild", "datei": "b.png", "seite": 4 / 3, "titel": "B"})
        m.update(ein=0, aus=0)
        for n, werte in {"x": (0.2, 0.8, 0.5), "groesse": (0.2, 0.6, 0.3), "dreh": (0, 90, -45), "deckkraft": (0.2, 1, 0.5)}.items():
            for (t, k), w in zip(((0.5, "linear"), (1.5, "sanft"), (3.5, "ende")), werte):
                bewegung.setze(m, n, t, w, k)
        return m

    def test_kurven(self):
        k = bewegung.kurve
        for name in ("linear", "start", "ende", "sanft", "federn", (0.2, -0.5, 0.8, 1.5)):
            self.assertAlmostEqual(k(name, 0), 0)
            self.assertAlmostEqual(k(name, 1), 1)
            self.assertAlmostEqual(k(name, 0.99999), 1, 2)
        self.assertAlmostEqual(k("sanft", 0.5), 0.5, 5)
        # Vergleichswerte der gleichnamigen CSS-Kurven: ease-in, ease-out, ease-in-out bei einem Viertel
        self.assertAlmostEqual(k("start", 0.25), 0.0935, 3)
        self.assertAlmostEqual(k("ende", 0.25), 0.3781, 3)
        self.assertAlmostEqual(k("sanft", 0.25), 0.1292, 3)
        self.assertEqual((k("halten", 0.99), k("halten", 1)), (0, 1))
        self.assertGreater(max(k("federn", i / 100) for i in range(100)), 1.05)

    def test_keyframes_werte(self):
        p = frisch()
        m = self.bewegt(p)
        w = lambda t, n: p.zur_zeit(m, t)[n]
        self.assertEqual((w(0, "x"), w(0.5, "x"), w(1.5, "x"), w(3.5, "x"), w(4.9, "x")), (0.2, 0.2, 0.8, 0.5, 0.5))
        self.assertAlmostEqual(w(1.0, "x"), 0.5)
        self.assertAlmostEqual(w(1.0, "dreh"), 45)
        self.assertAlmostEqual(w(2.5, "groesse"), 0.45, 5)
        self.assertAlmostEqual(w(2.0, "dreh"), 90 - 135 * bewegung.kurve("sanft", 0.25), 9)
        bewegung.setze(m, "deckkraft", 1.5, 1, "federn")
        bewegung.setze(m, "deckkraft", 3.5, 1)
        self.assertTrue(all(0 <= w(t / 50, "deckkraft") <= 1 for t in range(250)))          # Federn sprengt keine Grenze
        bewegung.setze(m, "farbe", 0, "#000000", "linear")
        bewegung.setze(m, "farbe", 2, "#ff8000")
        self.assertEqual(w(1, "farbe"), "#804000")
        for t in (0, 2):
            bewegung.loesche(m, "farbe", t)
        self.assertEqual((m["farbe"], "farbe" in m["kf"]), ("#ff8000", False))

    def test_keyframes_ueberstehen_das_schneiden(self):
        """Teilen, Kürzen, Verschieben, Tempo, Format und Widerrufen lassen die Bewegung, wo sie im Bild ist."""
        p = frisch()
        m, f = self.bewegt(p), self.finde(p, "film")
        for n, liste in ((("dreh"), (0, 40, 10)), ("x", (0.5, 0.7, 0.4))):
            for t, w in zip((1, 2, 4), liste):
                bewegung.setze(f, n, t, w)
        e = p.neuer_effekt("zoom", 1)
        for t, w in ((1, 1.5), (3, 3)):
            bewegung.setze(e, "faktor", t, w)
        zeiten = [i / 10 + 0.03 for i in range(48)]

        def verlauf(ab=0.0, mal=1.0):
            aus = []
            for t in zeiten:
                for art in ("bild", "film"):
                    c = next((c for c in p.sichtbare(ab + t / mal) if c["art"] == art), None)
                    d = c and p.zur_zeit(c, ab + t / mal)
                    aus.append(d and [round(d[n], 6) for n in ("x", "groesse", "dreh") if n in d])
                aus.append(round(p.effekte_bei(p.film_bei(ab + t / mal)[1])[0]["faktor"], 6))
            return aus
        soll, stand = verlauf(), p.stand()
        p.teilen(m, 2)
        p.teilen(f, 2.5)
        self.assertEqual(verlauf(), soll)
        p.widerrufen()
        p.widerrufen()
        self.assertEqual(p.stand(), stand)
        m, f = self.finde(p, "bild"), self.finde(p, "film")
        p.kuerzen_roh({m["nr"]: dict(m)}, 1.0, True)
        self.assertEqual(verlauf()[30:], soll[30:])
        p.kuerzen_roh({m["nr"]: dict(m)}, -1.0, True)
        self.assertEqual(verlauf(), soll)
        p.verschieben_roh({c["nr"]: dict(c) for c in p.clips}, 1.5)
        self.assertEqual(verlauf(1.5), soll)
        p.verschieben_roh({c["nr"]: dict(c) for c in p.clips}, -1.5)
        for c in (m, f):
            p.tempo_roh(c, 2)
        self.assertEqual(verlauf(mal=2), soll)
        for c in (m, f):
            p.tempo_roh(c, 1)
        p.zuschneiden_roh([100, 20, 440, 300])
        x = p.zur_zeit(m, 1.0)["x"] * 440 + 100
        self.assertAlmostEqual(x, 0.5 * p.aufnahme_b)
        p.zuschneiden_roh(None)
        self.assertEqual(verlauf(), soll)

    def test_keyframe_haelt_alles(self):
        """Ein Keyframe gilt für alle beweglichen Werte; das Auffüllen ändert den Verlauf nicht, auch nicht mitten in einer Kurve."""
        p = frisch()
        m = self.finde(p, "film")
        p.schreibe(m, "kontrast", 1.2, 1.0)                 # ohne Keyframes weiter der ganze Clip
        self.assertEqual((m["kontrast"], "kf" in m), (1.2, False))
        # Der gemeldete Fall: Raute bei 1 s, dann bei 3 s Größe und Position ändern
        p.halte(m, 1.0)
        self.assertEqual(set(m["kf"]), p.beweglich(m))
        p.schreibe(m, "groesse", 0.9, 3.0)
        p.schreibe(m, "x", 0.8, 3.0)
        w = lambda t, n: p.zur_zeit(m, t)[n]
        self.assertEqual([(w(t, "x"), w(t, "groesse"), w(t, "kontrast")) for t in (0, 1, 3, 5)], [(0.5, 1.0, 1.2)] * 2 + [(0.8, 0.9, 1.2)] * 2)
        self.assertTrue(0.5 < w(2, "x") < 0.8 and {len(k) for k in m["kf"].values()} == {2})
        # altes Projekt: jeder Wert hat andere Stellen und Kurven, manche gar keine
        eigen = [0.2, -0.5, 0.8, 1.5]
        for k in (*bewegung.KURVEN, eigen):
            if k == "eigen":
                continue
            m = p.neues_medium(0, {"typ": "bild", "datei": "b.png", "seite": 4 / 3, "titel": "B"})
            for n, a, b, c in (("x", 0.2, 0.8, 0.5), ("deckkraft", 0.0, 1.0, 0.3), ("groesse", 0.4, 0.4, 0.9)):
                for t, v in zip({"x": (0.5, 2.5, 4), "deckkraft": (1, 3, 3.5), "groesse": (0.2, 1.7, 4.4)}[n], (a, b, c)):
                    bewegung.setze(m, n, t, v, k)
            zeiten = [i / 40 for i in range(200)]

            def verlauf():
                return [[wert(p.zur_zeit(m, t), n) for n in sorted(p.beweglich(m))] for t in zeiten]

            def gleich(a, b):
                self.assertLess(max(abs(u - v) for x, y in zip(a, b) for u, v in zip(x, y)), 1e-9, k)
            soll, alt = verlauf(), copy.deepcopy(m)
            p.halte(m)
            p.halte(m, 2.1, 2.2, 2.15)
            gleich(verlauf(), soll)
            self.assertEqual({len(v) for v in m["kf"].values()}, {12})
            for t in (2.2, 2.1, 2.15):                      # wieder löschen setzt die Teile zusammen
                for n in list(m["kf"]):
                    bewegung.loesche(m, n, t)
            gleich(verlauf(), soll)
            json.dumps(m)
            # Kopieren samt Verlauf
            kopie = bewegung.kopiere(m, bewegung.zeiten(m), 1.0)
            z = {**alt, "kf": {}}
            for n, liste in kopie.items():
                bewegung.fuege_ein(z, n, [(0.2 + d, v, c) for d, v, c in liste])
            m, z = z, m
            gleich(verlauf(), soll)
            # ein anderer Wert mitten in der Bewegung lässt die übrigen in Ruhe
            m.clear()
            m.update(copy.deepcopy(alt))
            p.schreibe(m, "dreh", 30, 2.0)
            i = sorted(p.beweglich(m)).index("dreh")
            gleich([x[:i] + x[i + 1:] for x in verlauf()], [x[:i] + x[i + 1:] for x in soll])
            self.assertEqual(p.zur_zeit(m, 2.0)["dreh"], 30)
            # verschieben nimmt alle Werte mit
            stelle = min(bewegung.zeiten(m), key=lambda t: abs(t - 2))
            bewegung.verschiebe(m, dict(m), [stelle], 0.2)
            self.assertTrue(all(bewegung.bei(m, n, stelle + 0.2) and not bewegung.bei(m, n, stelle) for n in m["kf"]))
        # der letzte Keyframe hinterlässt seinen Stand
        for t in bewegung.zeiten(m):
            stand = p.zur_zeit(m, t)
            for n in list(m["kf"]):
                bewegung.loesche(m, n, t)
        self.assertEqual(("kf" in m, m["x"], m["dreh"]), (False, stand["x"], stand["dreh"]))
        # Effekt und Farbe
        e = p.neuer_effekt("zoom", 1)
        p.halte(e, e["von"])
        p.schreibe(e, "faktor", 3, p.stellen(e, e["bis"])[0])
        self.assertEqual({n: len(v) for n, v in e["kf"].items()}, {"faktor": 2, "x": 2, "y": 2})
        t = p.neuer_untertitel(0.5)
        p.halte(t, 0.0)
        self.assertNotIn("grundfarbe", t["kf"])             # richtet sich weiter nach der Schrift
        p.schreibe(t, "grundfarbe", "#ff0000", 1.5)
        self.assertEqual([k["w"] for k in t["kf"]["grundfarbe"]], ["#000000", "#ff0000"])

    def test_keyframes_im_bild(self):
        """Position, Deckkraft und Drehung im gezeichneten Bild gleich einem Clip mit festen Werten."""
        from liflow.medien import Bildquellen
        from liflow.szene import Zeichner
        p = frisch()
        m = self.bewegt(p)
        z, q = Zeichner(400, 224), Bildquellen(p)
        self.addCleanup(lambda: (z.zu(), q.zu()))
        vorher = None
        for t in (0.2, 1.0, 2.2, 3.0, 4.5):
            a = z.bild(p, None, t, q)
            bewegt, fest = dict(m), {k: v for k, v in p.zur_zeit(m, t).items() if k != "kf"}
            m.clear()
            m.update(fest)
            b = z.bild(p, None, t, q)
            m.clear()
            m.update(bewegt)
            for k in range(3):                              # nur Blau, Grün, Rot: das vierte Byte ist Füllung mit Zufallswerten
                self.assertLessEqual(max(abs(v - w) for v, w in zip(a[k::4], b[k::4])), 2, (t, k))
            self.assertNotEqual(a[1::4], vorher)
            vorher = a[1::4]

    def test_keyframes_lautstaerke(self):
        """Gemessene Lautstärke folgt der Kurve, auch bei doppeltem Tempo."""
        import array
        p = frisch()
        c = self.finde(p, "ton")
        p.clips = [c]
        c["gruppe"] = None
        for tempo in (1, 2):
            c.update(tempo=tempo, laut=1.0)
            c.pop("kf", None)

            def messe():
                ziel = hilfe.ORT / "laut.wav"
                self.assertEqual(ausgabe.mische_ton(p, ziel).wait(), 0)
                d = ziel.read_bytes()
                return array.array("h", d[d.find(b"data") + 8:])
            eins = messe()
            for t, w, k in ((1, 0.0, "linear"), (2, 1.0, "sanft"), (4, 0.2, "halten"), (5, 0.8, "linear")):
                bewegung.setze(c, "laut", t, w, k)
            kurve = messe()
            for t in (0.5, 1.5, 2.5, 3, 3.5, 4.5, 5.5):
                i, n = int(t / tempo * 48000) * 2 - 960, 1920
                ist = (sum(v * v for v in kurve[i:i + n]) / max(1, sum(v * v for v in eins[i:i + n]))) ** 0.5
                self.assertAlmostEqual(ist, p.zur_zeit(c, t / tempo)["laut"], 1, (tempo, t))
                self.assertLess(abs(ist - p.zur_zeit(c, t / tempo)["laut"]), 0.03, (tempo, t))

    # ---- Bereich, Kopieren, Übertragen ----
    def test_bereich_loeschen(self):
        """Auf jeder Spur zeigt der Film danach genau das, was vorher außerhalb des Bereichs lag."""
        def bild(p, t):
            return sorted((c["art"], round(p.quellzeit(c, t) if c["art"] not in ("bild", "text") else 0, 3)) for c in p.clips
                          if c["ab"] <= t < p.ende(c))
        for luecke in (False, True):
            p = frisch()
            m = self.bewegt(p)
            m["ab"] = 0.5
            a, b, laenge = 1.0, 2.5, p.laenge
            zeiten = [i / 10 + 0.05 for i in range(int(laenge * 10))]
            vorher, stand = {t: bild(p, t) for t in zeiten}, p.stand()
            x = p.zur_zeit(m, 3.0)["x"]
            self.assertTrue(p.bereich_loeschen(a, b, luecke))
            d = 0 if luecke else b - a
            for t in zeiten:
                if t < a:
                    self.assertEqual(bild(p, t), vorher[t], t)
                elif t > b:
                    self.assertEqual(bild(p, t - d), vorher[t], t)
                elif luecke:
                    self.assertEqual(bild(p, t), [])
            self.assertAlmostEqual(p.laenge, laenge - d)
            r = next(c for c in p.sichtbare(3.0 - d) if c["art"] == "bild")
            self.assertAlmostEqual(p.zur_zeit(r, 3.0 - d)["x"], x)                         # auch die Bewegung bleibt an ihrer Stelle
            self.assertEqual(len({c["nr"] for c in p.clips}), len(p.clips))
            film = sorted((c for c in p.clips if c["art"] == "film"), key=lambda c: c["ab"])
            self.assertNotEqual(film[0]["gruppe"], film[1]["gruppe"])
            self.assertIn("ton", [c["art"] for c in p.verbunden(film[1])])
            p.widerrufen()
            self.assertEqual(p.stand(), stand)
        self.assertFalse(p.bereich_loeschen(0, p.laenge + 5))

    def test_kopieren_und_uebertragen(self):
        p = frisch()
        m, f = self.bewegt(p), self.finde(p, "film")
        stand = p.stand()
        kopie = p.kopiere([f, m])
        self.assertEqual(p.stand(), stand)
        neu = p.einfuegen(kopie, 1.0)
        self.assertEqual(sorted(c["art"] for c in neu), sorted(["bild"] + [c["art"] for c in p.verbunden(f)]))
        self.assertEqual(min(c["ab"] for c in neu), 1.0)
        self.assertEqual(len({c["nr"] for c in p.clips}), len(p.clips))
        nf = next(c for c in neu if c["art"] == "film")
        self.assertTrue(nf["gruppe"] != f["gruppe"] and len(p.verbunden(nf)) == len(p.verbunden(f)))
        self.assertLess(p.rang(nf), p.rang(f))                                             # kein Platz auf der Spur: neue davor
        for c in p.clips:
            self.assertFalse(any(d is not c and d["spur"] == c["spur"] and p.trifft(c, d) for d in p.clips))
        p.widerrufen()
        n = len(p.spuren)
        p.einfuegen(p.kopiere([self.finde(p, "bild")]), 20.0)
        self.assertEqual(len(p.spuren), n)                                                # Platz: dieselbe Spur
        p.widerrufen()
        m, f = self.finde(p, "bild"), self.finde(p, "film")
        zwei = p.neues_medium(6, {"typ": "bild", "datei": "b.png", "seite": 4 / 3, "titel": "C"})
        m.update(saettigung=0.2, schatten=True)
        p.uebertragen(m, [zwei, f])
        self.assertEqual((zwei["schatten"], zwei["saettigung"], f["saettigung"]), (True, 0.2, 0.2))
        self.assertAlmostEqual(p.zur_zeit(zwei, 7.2)["x"], p.zur_zeit(m, 1.2)["x"])
        self.assertTrue("x" not in f.get("kf", {}) and "groesse" not in f.get("kf", {}) and "dreh" in f["kf"])

    # ---- Übergänge ----
    def test_uebergang_am_schnitt(self):
        """Am Schnitt überlappen sich beide Hälften samt Ton, der Film bleibt gleich lang; „Ohne“ stellt den Schnitt wieder her."""
        p = frisch()
        f = self.finde(p, "film")
        r = p.teilen(f, 2.5)
        laenge, stand = p.laenge, p.stand()
        self.assertTrue(p.uebergang_setzen(r, True, "schieben", 1.0))
        self.assertAlmostEqual(p.laenge, laenge)
        art, d, nachbar = p.uebergang(r, True)
        self.assertEqual((art, round(d, 6), nachbar), ("schieben", 1.0, f))
        self.assertEqual(p.uebergang(f, False)[::2], ("schieben", r))
        self.assertAlmostEqual(r["ab"], 2.0)
        for c in p.verbunden(r):                                                          # Ton und Kamera genauso
            self.assertAlmostEqual(c["ab"], 2.0)
            self.assertAlmostEqual(p.uebergang(c, True)[1], 1.0)
        for t in (1.9, 2.4, 3.1):                                                          # am Inhalt hat sich nichts verschoben
            for c in p.sichtbare(t):
                if c["art"] == "film":
                    self.assertAlmostEqual(p.quellzeit(c, t) - c["von"], (t - c["ab"]) * c["tempo"])
        self.assertTrue(p.uebergang_setzen(r, True, "blende", 0.4))
        self.assertAlmostEqual(p.uebergang(r, True)[1], 0.4)
        self.assertTrue(p.uebergang_setzen(r, True, None))
        self.assertAlmostEqual(p.ende(f), 2.5)
        self.assertAlmostEqual(r["ab"], 2.5)
        self.assertEqual(p.uebergang(r, True)[1], 0)
        for _i in range(3):
            p.widerrufen()
        self.assertEqual(p.stand(), stand)
        # ohne Material zum Überlappen blendet nur der Clip
        f, r = sorted((c for c in p.clips if c["art"] == "film"), key=lambda c: c["ab"])
        for c in p.clips:
            if c["art"] in ("film", "kamera", "ton", "mikrofon"):
                (c.update(dauer=c["bis"]) if c["ab"] < 2.5 else c.update(von=0.0, bis=c["bis"] - c["von"]))
        self.assertFalse(p.uebergang_setzen(r, True, "wischen", 0.5))
        self.assertEqual(p.uebergang(r, True), ("wischen", 0.5, None))
        p.widerrufen()
        # Löschen eines Clips mit Übergang: der Rest rückt ohne Lücke nach
        f, r = sorted((c for c in p.clips if c["art"] == "film"), key=lambda c: c["ab"])
        p.uebergang_setzen(r, True, "blende", 1.0)
        n = p.neues_medium(8, {"typ": "bild", "datei": "b.png", "seite": 1.0, "titel": "B"})
        ende = p.ende(r)
        p.loeschen(r)
        self.assertAlmostEqual(n["ab"], 8 - (ende - p.ende(f)))

    def test_uebergang_im_bild(self):
        """Rotes und blaues Bild auf einer Spur: Farbe an festen Stellen in der Mitte und am Rand jedes Übergangs."""
        from PIL import Image
        from liflow.medien import Bildquellen
        from liflow.szene import Zeichner
        p = frisch()
        for n, f in (("r", (255, 0, 0)), ("u", (0, 0, 255))):
            Image.new("RGB", (160, 90), f).save(p.ordner / f"medien/{n}.png")
        p.clips = []
        a = p.neues_medium(0, {"typ": "bild", "datei": "r.png", "seite": p.breite / p.hoehe, "titel": "R"})
        b = p.neues_medium(5, {"typ": "bild", "datei": "u.png", "seite": p.breite / p.hoehe, "titel": "U"})
        for c in (a, b):
            c.update(groesse=1.0, x=0.5, y=0.5, ein=0.0, aus=0.0)
        self.assertEqual(a["spur"], b["spur"])
        p.uebergang_setzen(b, True, "blende", 2.0)
        self.assertEqual((b["ab"], p.ende(a)), (4.0, 6.0))
        z, q = Zeichner(160, 90), Bildquellen(p)
        self.addCleanup(lambda: (z.zu(), q.zu()))

        def farben(t):
            d = z.bild(p, None, t, q)
            return [tuple(d[(45 * 160 + x) * 4 + k] for k in (2, 1, 0)) for x in (20, 140)]
        rot, blau, schwarz = (255, 0, 0), (0, 0, 255), (0, 0, 0)

        def pruefe(t, *soll):
            for ist, s in zip(farben(t), soll):
                self.assertTrue(all(abs(i - j) <= 3 for i, j in zip(ist, s)), (b.get("ein_art"), t, ist, s))
        for art, mitte in (("blende", ((128, 0, 128), (128, 0, 128))), ("schieben", (rot, blau)), ("wischen", (blau, rot)), ("schwarz", (schwarz, schwarz))):
            p.uebergang_setzen(b, True, art, 2.0)
            pruefe(3.9, rot, rot)
            pruefe(5.0, *mitte)
            pruefe(6.1, blau, blau)
        p.clips = [b]
        for art, mitte in (("blende", ((0, 0, 128),) * 2), ("schieben", (schwarz, blau)), ("wischen", (blau, schwarz)), ("schwarz", ((0, 0, 128),) * 2)):
            p.uebergang_setzen(b, True, art, 1.0)
            pruefe(b["ab"] + 0.5, *mitte)
            pruefe(b["ab"] + 1.1, blau, blau)
            p.uebergang_setzen(b, True, None)
        for art, mitte in (("schieben", (blau, schwarz)), ("wischen", (schwarz, blau))):
            p.uebergang_setzen(b, False, art, 1.0)
            pruefe(p.ende(b) - 0.5, *mitte)

    def test_schieben_ohne_naht(self):
        from PIL import Image
        from liflow.medien import Bildquellen
        from liflow.szene import Zeichner
        p = frisch()
        for n, f in (("r", (255, 0, 0)), ("g", (0, 255, 0))):
            Image.new("RGB", (160, 90), f).save(p.ordner / f"medien/{n}.png")
        p.clips = []
        for t, n in ((0, "r"), (5, "g")):
            b = p.neues_medium(t, {"typ": "bild", "datei": f"{n}.png", "seite": p.breite / p.hoehe, "titel": n})
            b.update(groesse=1.0, x=0.5, y=0.5, ein=0.0, aus=0.0)
        p.uebergang_setzen(b, True, "schieben", 2.0)
        z, q = Zeichner(333, 187), Bildquellen(p)
        self.addCleanup(lambda: (z.zu(), q.zu()))
        for i in range(1, 40):
            d = z.bild(p, None, b["ab"] + i * 0.05, q)
            zeile = [d[(93 * 333 + x) * 4 + 1] + d[(93 * 333 + x) * 4 + 2] for x in range(2, 331)]
            self.assertGreater(min(zeile), 240, i)

    def test_uebergang_im_ton(self):
        import array
        p = frisch()
        f = self.finde(p, "film")
        r = p.teilen(f, 2.5)
        p.uebergang_setzen(r, True, "blende", 1.0)
        a, b = (next(c for c in p.verbunden(x) if c["art"] == "ton") for x in (f, r))

        def laut(clips):
            p.clips = clips
            ziel = hilfe.ORT / "blende.wav"
            self.assertEqual(ausgabe.mische_ton(p, ziel).wait(), 0)
            d = ziel.read_bytes()
            w = array.array("h", d[d.find(b"data") + 8:])
            return lambda t: (sum(v * v for v in w[int(t * 48000) * 2 - 960:int(t * 48000) * 2 + 960]) / 1920) ** 0.5
        a["gruppe"] = b["gruppe"] = None
        beide = p.clips = [a, b]
        self.assertEqual(p.uebergang(b, True)[:2], ("blende", 1.0))
        misch = laut(beide)
        voll = misch(1.0)
        self.assertGreater(misch(2.5), 0.5 * voll)
        self.assertLess(misch(2.5), 1.6 * voll)
        b.update(laut=0.0)
        leise = laut(beide)
        self.assertAlmostEqual(leise(2.5) / voll, 0.707, 1)
        self.assertLess(leise(3.1), 0.01 * voll)

    # ---- Lesen ----
    def test_sprung_bei_ruhigem_bildschirm(self):
        """Bildschirm mit einem einzigen Schlüsselbild, Kamera mit dichten (und umgekehrt): jeder Sprung ist schnell und trifft das richtige Bild."""
        import time
        from liflow.leser import Leser, andere_spuren
        datei = hilfe.ORT / "ruhig.mp4"
        hilfe.ff("-f", "lavfi", "-i", "testsrc=s=640x360:r=2:d=180", "-f", "lavfi", "-i", "testsrc2=s=640x480:r=30:d=180", "-f", "lavfi", "-i",
                 "sine=d=180", "-map", 0, "-map", 1, "-map", 2, "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-g:v:0", 9999,
                 "-g:v:1", 30, "-sc_threshold", 0, "-c:a", "aac", datei)
        self.assertEqual([len(andere_spuren(datei, n)) for n in (0, 1, 2)], [2, 2, 0])
        for spur, bilder in ((0, 2), (1, 30)):
            r = Leser(datei, spur)
            self.addCleanup(r.zu)
            for t in (170.3, 20.7, 100.1, 0.0, 179.2):
                a = time.monotonic()
                r.ruecke(t)
                dauer = time.monotonic() - a
                self.assertAlmostEqual(r.jetzt[0], int(t * bilder + 1e-6) / bilder, 2)
                print(f"Spur {spur}, Sprung nach {t} s: {dauer * 1000:.0f} ms")
                if spur:
                    self.assertLess(dauer, 0.3 if __import__("os").getloadavg()[0] < 4 else 1.5)      # vom Anfang gelesen wären es 3 s und mehr
    # ---- Standbild, rückwärts, Ton abtrennen, sperren ----
    def test_standbild(self):
        p = frisch()
        f = self.finde(p, "film")
        for t, w in ((0.5, 0.4), (2.5, 0.6)):
            bewegung.setze(f, "x", f["von"] + t, w)
        stand, laenge, x = p.stand(), p.laenge, p.zur_zeit(f, 1.5)["x"]
        q = p.quellzeit(f, 1.5)
        s = p.standbild(f, 1.5)
        self.assertAlmostEqual(p.laenge, laenge + 2)
        self.assertEqual((s["ab"], p.laenge_von(s), round(s["x"], 6)), (1.5, 2.0, round(x, 6)))
        for t in (1.5, 2.5, 3.49):
            self.assertEqual(p.film_bei(t), (s, q))
        self.assertAlmostEqual(p.film_bei(3.6)[1], q + 0.1)
        self.assertAlmostEqual(p.film_bei(1.4)[1], q - 0.1)
        self.assertEqual({c["art"] for c in p.verbunden(s)}, {"film", "kamera"})
        self.assertFalse(any(c["ab"] < 2.5 < p.ende(c) for c in p.clips if c["art"] in ("ton", "mikrofon")))
        p.kuerzen_roh({s["nr"]: dict(s)}, 20, False)                                      # beliebig dehnbar
        self.assertAlmostEqual(p.laenge_von(s), 22)
        r = p.teilen(s, 5)
        self.assertEqual((r["still"], r["von"]), (q, 0))
        p.widerrufen()
        p.widerrufen()
        self.assertEqual(p.stand(), stand)

    def test_rueckwaerts(self):
        """Bild an Zwischenzeiten gleich dem gespiegelten Vorwärtslauf; Kürzen, Teilen, Tempo lassen Bild und Bewegung an ihrer Stelle."""
        from liflow.medien import Bildquellen
        from liflow.szene import Zeichner
        p = frisch()
        f = self.finde(p, "film")
        von, bis = f["von"], f["bis"]
        for t, w in ((0.5, 0.4), (2.5, 0.6)):
            bewegung.setze(f, "x", von + t, w)
        vor = {t: p.quellzeit(f, t) for t in (0.2, 1.0, 2.0)}
        x = {t: p.zur_zeit(f, t)["x"] for t in (0.2, 0.7, 1.0, 2.0)}
        p.rueckwaerts_roh(f, True)
        for t, q in vor.items():
            self.assertAlmostEqual(p.quellzeit(f, t), von + bis - q, 2)
        soll = {t: (p.quellzeit(f, t), x[t]) for t in x}

        def pruefe(d=0.0, mal=1.0, ab=0.0):
            for t, (q, w) in soll.items():
                if t >= ab:
                    c = p.film_bei(t / mal + d)[0]
                    self.assertAlmostEqual(p.quellzeit(c, t / mal + d), q, 2, t)
                    self.assertAlmostEqual(p.zur_zeit(c, t / mal + d)["x"], w, 6, t)
        pruefe()
        p.teilen(f, 0.8)
        pruefe()
        p.widerrufen()
        f = self.finde(p, "film")
        p.kuerzen_roh({f["nr"]: dict(f)}, 0.6, True)
        self.assertEqual((f["von"], round(f["bis"], 6)), (von, round(bis - 0.6, 6)))
        pruefe(ab=0.6)
        p.kuerzen_roh({f["nr"]: dict(f)}, -0.6, True)
        p.kuerzen_roh({f["nr"]: dict(f)}, -0.5, False)
        self.assertAlmostEqual(f["von"], von + 0.5)
        pruefe()
        p.kuerzen_roh({f["nr"]: dict(f)}, 0.5, False)
        p.tempo_roh(f, 2)
        pruefe(mal=2)
        p.tempo_roh(f, 1)
        e = p.neuer_effekt("zoom", 1.0)
        (_c, a, b), = p.abschnitte(e["von"], e["bis"])[:1]
        self.assertTrue(any(a <= t <= b for t in p.stellen(e, e["von"] + 0.1)))
        # Export liest rückwärts am Stück: dieselben Bilder wie einzeln gesucht
        z = Zeichner(200, 112)
        einzeln, stueck = Bildquellen(p), Bildquellen(p)
        stueck.export = True
        self.addCleanup(lambda: (z.zu(), einzeln.zu(), stueck.zu()))
        for i in range(0, 80, 7):
            a, b = (z.bild(p, None, i / 30, q) for q in (einzeln, stueck))
            for k in range(3):
                self.assertLessEqual(max(abs(v - w) for v, w in zip(a[k::4], b[k::4])), 2, (i, k))

    def test_ton_rueckwaerts_und_abgetrennt(self):
        import array

        def misch(p):
            ziel = hilfe.ORT / "rueck.wav"
            self.assertEqual(ausgabe.mische_ton(p, ziel).wait(), 0)
            d = ziel.read_bytes()
            return array.array("h", d[d.find(b"data") + 8:])[::2]
        p = frisch()
        v = p.neues_medium(0, {"typ": "video", "datei": "v.mp4", "seite": 16 / 9, "dauer": 4.0, "hat_ton": True, "titel": "V"})
        p.clips = [v]
        bewegung.setze(v, "laut", v["von"], 1.0, "linear")
        bewegung.setze(v, "laut", v["bis"], 0.2)
        eins = misch(p)
        m = p.ton_abtrennen(v)
        self.assertFalse(v["hat_ton"])
        self.assertNotIn("kf", v)
        self.assertEqual((m["ab"], m["bis"], m["gruppe"]), (v["ab"], v["bis"], v["gruppe"]))
        zwei = misch(p)
        n = min(len(eins), len(zwei)) - 480
        self.assertLess(max(abs(a - b) for a, b in zip(eins[480:n:7], zwei[480:n:7])), 40)      # klingt wie zuvor
        m.pop("kf")
        vor = misch(p)
        p.rueckwaerts_roh(v, True)
        self.assertTrue(m["rueck"])
        zur = misch(p)
        n = round(p.laenge_von(m) * 48000)
        self.assertLess(min(max(abs(vor[i] - zur[n - 1 - i + d]) for i in range(2000, n - 2000, 97)) for d in range(-4, 5)), 250)      # von 4096

    def test_gesperrt(self):
        p = frisch()
        t = p.neuer_text(4)
        t["fest"] = True
        ab = t["ab"]
        p.loeschen(self.finde(p, "film"))
        self.assertEqual(t["ab"], ab)
        p.widerrufen()
        t = next(c for c in p.clips if c.get("fest"))
        p.bereich_loeschen(0.2, ab + 0.1)
        self.assertEqual(next(c for c in p.clips if c.get("fest"))["ab"], ab)

    # ---- Untertitel ----
    def test_srt(self):
        from liflow import untertitel as U
        srt = "\ufeff1\r\n00:00:00,500 --> 00:00:02,000\r\n<i>Hallo</i> Ärger\r\nzweite Zeile\r\n\r\n2\r\n00:00:01,800 --> 00:00:03,250\r\n1984\r\n\r\n3\r\n01:00:00,000 --> 01:00:01,000\r\nspät\r\n"
        soll = [(0.5, 1.8, "Hallo Ärger\nzweite Zeile"), (1.8, 3.25, "1984"), (3600.0, 3601.0, "spät")]
        self.assertEqual(U.lies(srt.encode()), soll)
        self.assertEqual(U.lies(U.schreibe(soll).encode()), soll)
        self.assertEqual(U.lies("WEBVTT\n\n00:01.000 --> 00:02.500 align:start\nGrüße\n".encode("cp1252")), [(1.0, 2.5, "Grüße")])
        self.assertEqual(U.lies(b"kein srt"), [])
        vtt = "WEBVTT\n\nNOTE Anfang\n\neins\n00:01.000 --> 00:02.000\nHallo\n\nzwei\n00:03.000 --> 00:04.000\n<v Tom>Tom &amp; Jerry&nbsp;&lt;3\n\nNOTE Ende\nmehr\n"
        self.assertEqual(U.lies(vtt.encode()), [(1.0, 2.0, "Hallo"), (3.0, 4.0, "Tom & Jerry <3")])

    def test_untertitel(self):
        import subprocess
        from liflow import untertitel as U
        p = frisch()
        laenge, stand = p.laenge, p.stand()
        a = p.neuer_untertitel(0.5)
        b = p.neuer_untertitel(1.0)                         # dort steht schon einer: dahinter
        self.assertEqual((a["ab"], b["ab"], a["spur"] == b["spur"]), (0.5, 3.5, True))
        self.assertEqual(p.laenge, laenge)
        p.schreibe(a, "groesse", 0.06, 1.0)
        p.schreibe(a, "text", "A\nzwei", 1.0)
        self.assertEqual((b["groesse"], b["text"]), (0.06, "Untertitel"))
        self.assertEqual(p.untertitel_laden([(0.2, 1.0, "Eins"), (1.5, 99.0, "Zwei"), (500.0, 501.0, "weg")]), 2)
        self.assertEqual((p.untertitel(), p.laenge), ([(0.2, 1.0, "Eins"), (1.5, laenge, "Zwei")], laenge))
        self.assertEqual({(c["groesse"], c["spur"]) for c in p.clips if c.get("untertitel")}, {(0.06, a["spur"])})
        self.assertEqual(len(p.spuren), len(stand["spuren"]) + 1)
        p.widerrufen()
        self.assertEqual([t for *_x, t in p.untertitel()], ["A\nzwei", "Untertitel"])
        p.untertitel_laden([(0.2, 1.0, "Eins"), (1.5, 2.5, "Zwei")])
        for wie, spuren in (("bild", 0), ("spur", 1), ("ohne", 0)):
            ziel = hilfe.ORT / f"ut-{wie}.mp4"
            ausgabe.im_eigenen_prozess(p, ziel, "720", 24, 27, lambda w: None, {"untertitel": wie})
            srt = subprocess.run(["ffmpeg", "-v", "error", "-i", ziel, "-map", "0:s?", "-f", "srt", "-"], capture_output=True).stdout
            self.assertEqual(len(U.lies(srt)), 2 * spuren, wie)
            if spuren:
                for (x, y, t), (x1, y1, t1) in zip(U.lies(srt), p.untertitel()):
                    self.assertTrue(abs(x - x1) < 0.01 and abs(y - y1) < 0.01 and t == t1, (x, y, t))
            hilfe.ff("-ss", "0.6", "-i", ziel, "-frames:v", 1, hilfe.ORT / f"ut-{wie}.png")
        from PIL import Image, ImageChops
        bild, spur, ohne = (Image.open(hilfe.ORT / f"ut-{w}.png").convert("RGB") for w in ("bild", "spur", "ohne"))
        self.assertLess(max(x[1] for x in ImageChops.difference(spur, ohne).getextrema()), 12)
        kasten = ImageChops.difference(bild, ohne).convert("L").point(lambda v: 255 * (v > 60)).getbbox()
        self.assertTrue(kasten and kasten[1] > 0.85 * bild.height and kasten[3] <= 0.97 * bild.height, kasten)
        while p.stand() != stand and p.zurueck:
            p.widerrufen()
        self.assertEqual(p.stand(), stand)

    # ---- Text in Stücken ----
    def test_textbewegung(self):
        import time
        from PIL import Image, ImageChops
        from liflow import bild
        from liflow.medien import Bildquellen
        from liflow.szene import Zeichner
        from liflow.zeiger import Zeiger
        p = frisch()
        for s in p.spuren:
            s["bild"] = s.get("bild", True)
        c = p.neuer_text(0)
        c.update(text="Äpfel für alle\nfi 👨‍👩‍👧 Tee", groesse=0.12, y=0.5, ein=0.0, aus=0.0, zweite=0.8, linie=True)
        p.zeitraum_roh(c, dict(c), 0.0, 4.0)
        ohne = [d for d in p.clips if d["art"] == "text"]
        p.clips = [d for d in p.clips if d["art"] != "film" and d["art"] != "kamera"]
        layout = bild.textkasten(bild.MESSEN, c, 1280, 720)[0]
        roh = layout.get_text().encode()
        stuecke = lambda art: [roh[a:b].decode() for a, b in bild.textstuecke(layout, art)]
        self.assertEqual(stuecke("wort"), ["Äpfel", "für", "alle", "fi", "👨‍👩‍👧", "Tee"])
        self.assertEqual(stuecke("zeile"), ["Äpfel für alle", "fi 👨‍👩‍👧 Tee"])
        self.assertEqual("".join(stuecke("zeichen")), "ÄpfelfürallefiTee".replace("fiTee", "fi👨‍👩‍👧Tee"))
        self.assertIn("👨‍👩‍👧", stuecke("zeichen"))
        B, H = ausgabe.masse(p, "720")
        q, zeiger, z = Bildquellen(p), Zeiger.fuer(p), Zeichner(B, H)
        self.addCleanup(q.zu)
        self.addCleanup(z.zu)
        male = lambda t: Image.frombytes("RGB", (B, H), bytes(z.bild(p, zeiger, t, q)), "raw", "BGRX")
        fertig = male(2.0)
        self.assertGreater(sum(fertig.convert("L").histogram()[200:]), 3000)
        gleich = lambda a, b: max(x[1] for x in ImageChops.difference(a, b).getextrema())
        for art in ("zeichen", "wort", "zeile", "ganz"):
            for richtung in ("unten", "rechts", "keine"):
                c.update(tb_ein=art, tb_ein_dauer=1.0, tb_ein_richtung=richtung, tb_aus=art, tb_aus_dauer=1.0, tb_aus_richtung=richtung)
                self.assertLess(gleich(male(0.0), Image.new("RGB", (B, H))), 3, art)
                self.assertEqual(gleich(male(2.0), fertig), 0, art)
                self.assertLess(gleich(male(0.9999), fertig), 8, art)               # springt am Ende nicht
                self.assertLess(gleich(male(3.0001), fertig), 8, art)
                mitte, ende = male(0.5), male(3.5)
                hell = lambda b: sum(b.convert("L").histogram()[60:])
                self.assertTrue(200 < hell(mitte) and gleich(mitte, fertig) > 60 and gleich(ende, fertig) > 60, (art, richtung))
        c.update(tb_ein="zeichen", tb_ein_blass=False, tb_ein_richtung="keine", tb_ein_ueber=0.0, tb_aus=None, linie=False, grund=False)
        self.assertIsNone(ImageChops.difference(male(0.55).crop((B // 2 - 80, H // 2 + 6, B, H)), Image.new("RGB", (B - B // 2 + 80, H - H // 2 - 6))).point(
            lambda v: 255 if v > 8 else 0).getbbox())       # die zweite Zeile samt Emoji ist noch nicht dran
        voll, halb = male(2.0), male(0.5)                   # was schon steht, steht genau an seinem Platz
        rechts = ImageChops.difference(voll, halb).getbbox()
        self.assertGreater(rechts[1], voll.getbbox()[1] - 1)
        self.assertEqual(gleich(ImageChops.lighter(voll, halb), voll), 0)
        c["text"], c["tb_ein_ueber"], c["tb_ein_blass"] = "Langer Text mit vielen Buchstaben " * 6, 0.9, True
        male(0.4)
        ab = time.process_time()
        for i in range(20):
            male(0.3 + i / 60)
        bewegt, ab = (time.process_time() - ab) * 50, time.process_time()
        for i in range(20):
            male(2.3 + i / 60)
        print(f"langer Text zeichenweise: {bewegt:.1f} ms je Bild, stehend {(time.process_time() - ab) * 50:.1f} ms")
        links = p.teilen(c, 2.0) and [d for d in p.clips if d["art"] == "text"]
        self.assertEqual(sorted("tb_ein" in d for d in links), [False, True])
        c = links[0]
        p.zeitraum_roh(c, dict(c), 0.0, 0.4)                # kürzer als die Bewegung: sie wird schneller, statt zu springen
        c.update(tb_ein="wort", tb_ein_dauer=1.0, tb_aus="wort", tb_aus_dauer=1.0)
        self.assertAlmostEqual(bild.textlauf(p, c, 0.1)[2], 0.2)
        self.assertTrue(ohne)

    # ---- Spiegeln, Weichzeichnen, Greenscreen ----
    def test_bildfilter(self):
        from PIL import Image, ImageChops, ImageDraw
        from gi.repository import Gsk
        from liflow.medien import Bildquellen
        from liflow.szene import Zeichner
        from liflow.zeiger import Zeiger
        p = frisch()
        BUNT = {"haut": (224, 172, 140), "weiss": (245, 245, 245), "rot": (200, 30, 30), "gelb": (230, 210, 40), "blau": (40, 60, 200)}

        def vorlage(grund, name):
            b = Image.new("RGB", (1280, 720))
            for x in range(1280):                           # ungleich beleuchtet
                b.paste(tuple(round(k * (0.75 + 0.25 * x / 1280)) for k in grund), (x, 0, x + 1, 720))
            z = ImageDraw.Draw(b)
            for i, f in enumerate(BUNT.values()):
                z.rectangle((200 + i * 180, 300, 320 + i * 180, 500), fill=f)
            b.save(p.ordner / "medien" / name)
        (p.ordner / "medien").mkdir(exist_ok=True)
        vorlage((20, 190, 60), "gruen.png")
        vorlage((255, 255, 255), "hell.png")
        c = p.neues_medium(0, {"typ": "bild", "datei": "gruen.png", "seite": 16 / 9, "titel": "G"})
        c.update(x=0.5, y=0.5, groesse=1.0, ein=0.0, aus=0.0)
        p.clips = [c]
        B, H = ausgabe.masse(p, "720")
        q, zeiger, z = Bildquellen(p), Zeiger.fuer(p), Zeichner(B, H)
        self.addCleanup(q.zu)
        self.addCleanup(z.zu)
        male = lambda t=1.0, z=z: Image.frombytes("RGB", (B, H), bytes(z.bild(p, zeiger, t, q)), "raw", "BGRX")
        gleich = lambda a, b: max(x[1] for x in ImageChops.difference(a, b).getextrema())
        ort = lambda i: (round((260 + i * 180) / 1280 * B), round(400 / 720 * H))
        roh = male()
        stand = p.stand()
        # Spiegeln samt Zuschnitt: genau das gespiegelte Bild
        c["zl"], c["zo"] = 0.2, 0.1
        zu = male()
        p.spiegeln(c, True)
        self.assertLess(gleich(male(), zu.transpose(Image.FLIP_LEFT_RIGHT)), 12)
        p.spiegeln(c, False)
        self.assertLess(gleich(male(), zu.transpose(Image.ROTATE_180)), 12)
        self.assertEqual((c.get("zl", 0), c["zr"], c.get("zo", 0), c["zu"]), (0, 0.2, 0, 0.1))
        p.widerrufen()
        p.widerrufen()
        p._setze(stand)
        c = p.clips[0]
        # Weichzeichnen: Kanten weich, Rand bleibt deckend
        c["unscharf"] = 0.02
        weich = male()
        self.assertLess(gleich(weich.crop((0, 0, B, 40)).resize((8, 1), Image.BOX), roh.crop((0, 0, B, 40)).resize((8, 1), Image.BOX)), 8)
        self.assertGreater(weich.getpixel((1, 1))[1], roh.getpixel((1, 1))[1] - 12)
        kante = [abs(weich.getpixel((x + 1, ort(1)[1]))[0] - weich.getpixel((x, ort(1)[1]))[0]) for x in range(ort(1)[0] - 80, ort(1)[0])]
        self.assertLess(max(kante), 40)
        c.pop("unscharf")
        # Greenscreen: Farbe von selbst gefunden, Hintergrund ganz weg, Vordergrund unverändert
        c["gs_farbe"] = q.hintergrund(c, 1.0)
        r, g, b = (int(c["gs_farbe"][i:i + 2], 16) for i in (1, 3, 5))
        self.assertTrue(g > 130 > 80 > max(r, b), c["gs_farbe"])
        frei = male()
        for x in (5, B // 3, B - 5):
            self.assertLess(max(frei.getpixel((x, 20))), 6)
        for i, name in enumerate(BUNT):
            self.assertLess(max(abs(u - v) for u, v in zip(frei.getpixel(ort(i)), roh.getpixel(ort(i)))), 6, name)
        cairo = Gsk.CairoRenderer()                         # ohne Grafikkarte dasselbe
        cairo.realize(None)
        alt, z.renderer = z.renderer, cairo
        self.assertLess(gleich(male().resize((64, 36), Image.BOX), frei.resize((64, 36), Image.BOX)), 10)
        z.renderer = alt
        cairo.unrealize()
        self.assertNotIn("gs_kante", c)                     # alles bisher mit der Vorgabe
        c.update(datei="hell.png", gs_farbe="#ffffff")
        self.assertLess(max(male().getpixel((B - 5, 20))), 6)
        self.assertLess(max(abs(u - v) for u, v in zip(male().getpixel(ort(0)), BUNT["haut"])), 6)
        c.update(datei="gruen.png", gs_farbe=q.hintergrund({**c, "datei": "gruen.png"}, 1.0))
        c["schatten"] = True
        self.assertLess(max(male().getpixel((5, 20))), 6)
        q.roh = c["nr"]                                     # beim Aussuchen der Farbe unbearbeitet
        self.assertLess(gleich(male(), roh), 3)
        q.roh = None
        c.update(gs_toleranz=0.0, gs_saum=False)
        self.assertGreater(male().getpixel((5, 20))[1], 60)
        # Weißer Hintergrund
        c.update(datei="hell.png", gs_farbe="#ffffff", gs_toleranz=0.8, gs_kante=0.05)
        hell = male()
        self.assertLess(max(hell.getpixel((B - 5, 20))), 6)
        self.assertLess(max(abs(u - v) for u, v in zip(hell.getpixel(ort(0)), BUNT["haut"])), 6)
        # Film und Kamera mit allem zusammen, Vorschau gegen Export
        p = frisch()
        f = self.finde(p, "film")
        f.update(spiegel_h=True, unscharf=0.01)
        self.finde(p, "kamera").update(spiegel_v=True, gs_farbe="#00ff00")
        q2, z2 = Bildquellen(p), Zeichner(B, H)
        self.addCleanup(q2.zu)
        self.addCleanup(z2.zu)
        soll = Image.frombytes("RGB", (B, H), bytes(z2.bild(p, Zeiger.fuer(p), 1.0, q2)), "raw", "BGRX")
        ausgabe.im_eigenen_prozess(p, hilfe.ORT / "filter.png", "720", 60, 16, lambda w: None, {"zeit": 1.0})
        self.assertLess(gleich(Image.open(hilfe.ORT / "filter.png").convert("RGB").resize((64, 36), Image.BOX), soll.resize((64, 36), Image.BOX)), 8)

    # ---- Übersetzungen ----
    def test_bestandteile(self):
        """Die Liste in den Einstellungen nennt genau die Pakete, die README und install.sh verlangen."""
        import re
        from liflow import bestandteile, i18n
        genannt = {p for _n, _z, pakete in bestandteile.liste() for p in pakete}
        wurzel = i18n.ORDNER.parent.parent
        verlangt = set(re.search(r"^sudo apt install (.+)$", (wurzel / "README.md").read_text(), re.M)[1].split())
        self.assertEqual(genannt - {"python3"}, verlangt)
        skript = (wurzel / "install.sh").read_text()
        self.assertEqual(set(re.findall(r'"(gir1\.2-[\w.-]+|gstreamer1\.0-[\w-]+)"', skript)) - genannt, set())
        self.assertIsNone(bestandteile.lizenztext("gibt-es-nicht"))

    def test_sprachen(self):
        """Jeder Text hat eine englische und französische Fassung mit denselben Platzhaltern, und keine ist übrig."""
        import ast
        import json
        import re
        import string
        from pathlib import Path
        from liflow import i18n
        texte = set(re.findall(r'(?:sag |tr\()"([^"]+)"', (i18n.ORDNER.parent.parent / "install.sh").read_text()))
        for datei in i18n.ORDNER.parent.glob("*.py"):
            for k in ast.walk(ast.parse(datei.read_text())):
                if isinstance(k, ast.Call) and isinstance(k.func, ast.Name) and k.func.id == "tr" and datei.name != "i18n.py":
                    self.assertIsInstance(k.args[0], ast.Constant, f"{datei.name}:{k.lineno}")
                    texte.add(k.args[0].value)
        platz = lambda t: {x[1] for x in string.Formatter().parse(t) if x[1]} if re.search(r"{\w", t) else set()
        for s in ("en", "fr"):
            katalog = json.loads((i18n.ORDNER / f"{s}.json").read_text())
            self.assertEqual(texte ^ set(katalog), set(), s)
            for t, neu in katalog.items():
                for n in neu.values() if isinstance(neu, dict) else [neu]:
                    self.assertEqual(platz(t), platz(n), t)
                    self.assertEqual((t[:1] == " ", t[-1:] in " \n", t.count("%d")), (n[:1] == " ", n[-1:] in " \n", n.count("%d")), t)
        self.assertTrue(Path(i18n.ORDNER).is_dir())

    # ---- Filme mit B-Bildern ----
    def test_b_bilder(self):
        """Der Blitz bei genau 1 s kommt bei 1 s, auch wenn die Zählung der Datei später beginnt, und auch nach einem Sprung."""
        from unittest import mock
        from liflow import medien
        from liflow.leser import Leser
        p = frisch()
        for bf in (0, 2, 3):
            d = hilfe.ORT / f"blitz{bf}.mp4"
            hilfe.ff("-f", "lavfi", "-i", "color=black:s=320x180:r=30:d=3,drawbox=c=white:t=fill:enable='between(t,0.99,1.09)'", "-c:v", "libx264", "-bf", bf,
                     "-g", 30, "-pix_fmt", "yuv420p", d)
            dateien = [d]
            if bf == 3:
                with mock.patch.object(ausgabe, "hardware_da", lambda _e: False):
                    dateien.append(p.ordner / "medien" / medien.uebernehmen(p, d)["datei"])
            for datei in dateien:
                hell = lambda leser, t: bytes(leser.bild(t).get_data()[:1])[0] > 128
                for zeiten in ([i / 60 for i in range(120)], [2.5, 1.05, 0.95, 1.0, 0.5, 1.09, 1.12]):
                    leser = Leser(datei)
                    try:
                        for t in zeiten:
                            self.assertEqual(hell(leser, t + 0.002), 0.999 <= t + 0.002 < 1.1, (datei.name, t))
                    finally:
                        leser.zu()

    # ---- Medien übernehmen ----
    def test_uebernehmen(self):
        """Passendes H.264 kommt unverändert ins Projekt, alles andere wird umgewandelt; beides mit Fortschritt."""
        import subprocess
        from liflow import medien
        p = frisch()
        bild = lambda *arg, s="640x360", d=6: ("-f", "lavfi", "-i", f"testsrc2=s={s}:r=30:d={d}", "-f", "lavfi", "-i", f"sine=d={d}", "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "ultrafast", *arg)
        summe = lambda d: subprocess.run(["ffmpeg", "-v", "error", "-i", d, "-map", "0:v", "-f", "framemd5", "-"], capture_output=True, text=True, check=True).stdout.split("\n#dimensions")[1]
        faelle = {"kurz.mp4": (bild("-g", 60), True, False), "bbilder.mkv": (bild("-g", 60, "-bf", 3), True, False),
                  "weit.mp4": (bild("-g", 400, "-keyint_min", 400, "-sc_threshold", 0, s="1280x720"), True, True), "offen.mp4": (bild("-g", 30, "-bf", 3, "-x264-params", "open-gop=1"), False, False),
                  "breit.mp4": (bild("-g", 30, s="2560x1440", d=2), False, False), "pixel.mp4": (bild("-g", 30, "-vf", "setsar=4/3"), False, False),
                  "zuschnitt.mp4": (bild("-g", 30, "-bsf:v", "h264_metadata=crop_left=20"), False, False), "mpeg4.mp4": (bild("-c:v", "mpeg4"), False, False)}
        for name, (arg, gleich, traege) in faelle.items():
            with self.subTest(name):
                d = hilfe.ORT / name
                hilfe.ff(*arg, d)
                werte = []
                e = medien.uebernehmen(p, d, werte.append)
                neu = p.ordner / "medien" / e["datei"]
                self.assertEqual((e["traege"], e["hat_ton"], e["typ"]), (traege, True, "video"))
                self.assertEqual(summe(d) == summe(neu), gleich)
                self.assertAlmostEqual(e["dauer"], medien.pruefe(d)[1], delta=0.1)
                self.assertTrue(werte and max(werte) <= 1 and max(werte) > 0.5, werte)
                if traege:
                    ton = lambda x: subprocess.run(["ffmpeg", "-v", "error", "-i", x, "-map", "0:a", "-f", "md5", "-"], capture_output=True).stdout
                    fassung = medien.reiche_nach(neu, werte.append)
                    self.assertEqual((medien.pruefe(fassung)[2:], ton(fassung)), (medien.pruefe(neu)[2:], ton(neu)))
                    self.assertLessEqual(medien._abstand(fassung, werte.append), 30 * 1280 * 720)
                    fassung.unlink()

    def test_keine_angaben(self):
        """Titel, Ort, Gerät und im Bildstrom eingebettete Angaben kommen auch bei unverändert übernommenen Videos nicht ins Projekt."""
        import re
        from unittest import mock
        from liflow import medien
        p = frisch()
        for name in ("angaben.mp4", "angaben.mkv"):
            d = hilfe.ORT / name
            hilfe.ff("-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=2", "-f", "lavfi", "-i", "sine=d=2", "-pix_fmt", "yuv420p", "-c:v", "libx264", "-g", 30, "-bf", 2,
                     "-bsf:v", "h264_metadata=sei_user_data=086f3693-b7b3-4f2c-9653-21492feee5b8+GEHEIMSEI", "-c:a", "aac", "-ar", 48000, "-ac", 2, "-metadata", "title=GEHEIMTITEL",
                     "-metadata", "location=+54.1+009.9/", "-metadata", "make=GEHEIMGERAET", "-metadata:s:v:0", "title=GEHEIMSPUR", "-metadata:s:a:0", "title=GEHEIMTON", d)
            finde = lambda x: set(re.findall(rb"GEHEIM[A-Z]+|\+54\.1|x264 - core", x.read_bytes()))
            self.assertIn(b"GEHEIMSEI", finde(d))
            with mock.patch.object(medien, "_bild_neu", side_effect=AssertionError("wurde neu kodiert")):
                neu = p.ordner / "medien" / medien.uebernehmen(p, d)["datei"]
            self.assertEqual(finde(neu), set(), name)

    def test_ton_kopieren(self):
        """AAC mit 48 kHz in Stereo wird kopiert, anderes umgerechnet; ein Piepton bleibt in jedem Fall an seiner Stelle, auch bei später beginnendem Ton."""
        import array
        import subprocess
        from unittest import mock
        from liflow import medien
        p = frisch()

        def piep(d):
            roh = array.array("h", subprocess.run(["ffmpeg", "-v", "error", "-i", d, "-map", "0:a", "-af", "aresample=async=1:first_pts=0", "-ac", "1", "-ar", "48000", "-f", "s16le", "-"],
                                                  capture_output=True, check=True).stdout)
            bild = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=start_time", "-of", "csv=p=0", d], capture_output=True, text=True).stdout
            return next(i for i, w in enumerate(roh) if abs(w) > 3000) / 48000 - float(bild)       # gegenüber dem ersten Bild
        pakete = lambda d: subprocess.run(["ffmpeg", "-v", "error", "-i", d, "-map", "0:a", "-c", "copy", "-f", "adts", "-"], capture_output=True).stdout
        for name, rate, kanaele, versatz, gleich in (("a.mp4", 48000, 2, 0, True), ("b.mkv", 48000, 2, 0, True), ("c.mp4", 48000, 2, 0.7, True), ("d.mkv", 48000, 2, 0.7, True),
                                                     ("e.mp4", 44100, 2, 0, False), ("f.mp4", 48000, 1, 0, False)):
            with self.subTest(name):
                d = hilfe.ORT / f"ton-{name}"
                hilfe.ff("-f", "lavfi", "-i", "testsrc2=s=320x180:r=30:d=4", "-itsoffset", versatz, "-f", "lavfi", "-i", "sine=f=1000:d=3,volume=8:enable='gte(t,1)',volume=0:enable='lt(t,1)'", "-pix_fmt", "yuv420p",
                         "-c:v", "libx264", "-g", 30, "-bf", 2, "-c:a", "aac", "-ar", rate, "-ac", kanaele, d)
                neu = p.ordner / "medien" / medien.uebernehmen(p, d)["datei"]
                self.assertEqual(pakete(d) == pakete(neu), gleich)
                with mock.patch.object(medien, "_ton_passt", lambda _d: False):
                    kodiert = p.ordner / "medien" / medien.uebernehmen(p, d)["datei"]
                self.assertAlmostEqual(piep(neu), 1 + versatz, delta=0.03)
                self.assertAlmostEqual(piep(neu), piep(kodiert), delta=0.002)

    def test_uebernehmen_abbrechen(self):
        """Abbrechen beendet ffmpeg sofort und lässt nichts zurück."""
        import time
        from liflow import medien, umgebung
        p = frisch()
        ordner = p.ordner / "medien"
        d = hilfe.ORT / "lang.mp4"
        hilfe.ff("-f", "lavfi", "-i", "testsrc2=s=2560x1440:r=30:d=20", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", d)
        weit = hilfe.ORT / "lang-weit.mp4"
        hilfe.ff("-f", "lavfi", "-i", "testsrc2=s=1920x1080:r=30:d=20", "-c:v", "libx264", "-preset", "ultrafast", "-g", 600, "-pix_fmt", "yuv420p", weit)
        vorher = set(ordner.glob("*"))

        class Ab(Exception):
            pass
        for tat in (lambda f: medien.uebernehmen(p, d, f), lambda f: medien.reiche_nach(weit, f)):
            zeit = []

            def fortschritt(w):
                if w > 0.02:
                    zeit.append(time.monotonic())
                    raise Ab
            with self.assertRaises(Ab):
                tat(fortschritt)
            self.assertLess(time.monotonic() - zeit[0], 0.5)
            self.assertEqual((set(ordner.glob("*")), umgebung.kinder(), list(hilfe.ORT.glob("*.neu"))), (vorher, [], []))

    # ---- Marken ----
    def test_marken(self):
        import json
        import subprocess
        p = frisch()
        stand = p.stand()
        f = self.finde(p, "film")
        for t, n in ((1.0, "Erstes = 1; #ä"), (3.0, "Zweites"), (2.0, "")):
            p.neue_marke(t, n)
        zeiten = lambda: [round(m["t"], 4) for m in p.marken]
        self.assertEqual(zeiten(), [1, 2, 3])
        p.standbild(f, 1.5)
        self.assertEqual(zeiten(), [1, 4, 5])
        p.widerrufen()
        f = self.finde(p, "film")
        p.tempo_roh(f, 2)
        self.assertEqual(zeiten(), [0.5, 1, 1.5])
        p.tempo_roh(f, 1)
        self.assertEqual(zeiten(), [1, 2, 3])
        p.bereich_loeschen(1.5, 2.5)
        self.assertEqual(zeiten(), [1, 1.5, 2])
        p.widerrufen()
        self.assertEqual(p.kapitel(0, 6), [(0.0, 1.0, "Anfang"), (1.0, 3.0, "Erstes = 1; #ä"), (3.0, 6, "Zweites")])
        self.assertEqual(p.kapitel(1.0, 2.5), [(0.0, 1.5, "Erstes = 1; #ä")])
        for wahl, soll in (({}, p.kapitel(0, p.gesamt)), ({"bereich": [1.0, 4.0]}, p.kapitel(1.0, 4.0))):
            for ohne_ton in (False, True):
                for s in p.spuren:
                    s["stumm"] = ohne_ton
                d = hilfe.ORT / "kapitel.mp4"
                ausgabe.im_eigenen_prozess(p, d, "360", 24, 27, lambda w: None, wahl)
                da = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_chapters", "-show_streams", "-of", "json", d], capture_output=True).stdout)
                self.assertEqual([(round(float(k["start_time"]), 2), k["tags"]["title"]) for k in da["chapters"]], [(round(a, 2), n) for a, _b, n in soll])
                self.assertEqual("audio" in {s["codec_type"] for s in da["streams"]}, not ohne_ton)
        while p.zurueck:
            p.widerrufen()
        self.assertEqual(p.stand(), stand)
        (p.ordner / "marken.txt").write_text(f"{p.info['basis'] + 1500000}\n")
        self.addCleanup((p.ordner / "marken.txt").unlink)
        self.assertEqual([m["t"] for m in frisch().marken], [1.5])

    # ---- Exportarten ----
    def test_exportarten(self):
        import json
        import subprocess
        from PIL import Image, ImageChops
        from liflow.medien import Bildquellen
        from liflow.szene import Zeichner
        from liflow.zeiger import Zeiger
        p = frisch()
        q, zeiger = Bildquellen(p), Zeiger.fuer(p)
        self.addCleanup(q.zu)

        def soll(t, wie):
            z = Zeichner(*ausgabe.masse(p, wie))
            try:
                return Image.frombytes("RGB", ausgabe.masse(p, wie), bytes(z.bild(p, zeiger, t, q)), "raw", "BGRX")
            finally:
                z.zu()

        def anders(a, b):
            d = ImageChops.difference(a.convert("RGB"), b).resize((64, 36), Image.BOX)
            return max(x[1] for x in d.getextrema())

        def dauer(d):
            return {s["codec_type"]: float(s["duration"]) for s in json.loads(subprocess.run(
                ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,duration", "-of", "json", d], capture_output=True, text=True).stdout)["streams"]}
        los = lambda name, wie, fps, wahl: ausgabe.im_eigenen_prozess(p, hilfe.ORT / name, wie, fps, 16, lambda w: None, wahl) or hilfe.ORT / name
        p.neuer_text(0)["text"] = "Sichtbar"
        self.assertLess(anders(Image.open(los("a.png", "720", 60, {"zeit": 2.3})), soll(2.3, "720")), 6)
        d = los("a.mp4", "720", 30, {"bereich": [1.0, 2.5]})
        self.assertTrue(all(abs(x - 1.5) < 0.05 for x in dauer(d).values()) and len(dauer(d)) == 2, dauer(d))
        hilfe.ff("-ss", "1.0", "-i", d, "-frames:v", 1, hilfe.ORT / "b.png")
        self.assertLess(anders(Image.open(hilfe.ORT / "b.png"), soll(2.0, "720")), 24)
        g = Image.open(los("a.gif", "360", 10, {"bereich": [1.0, 2.5]}))
        self.assertEqual((g.size, g.n_frames, g.info.get("loop")), (ausgabe.masse(p, "360"), 15, 0))
        g.seek(10)
        self.assertLess(anders(g, soll(2.0, "360")), 50)               # 256 Farben, gerastert
        import array
        ganz = lambda d, *a: array.array("h", subprocess.run(["ffmpeg", "-v", "error", *a, "-i", d, "-ac", "1", "-f", "s16le", "-"], capture_output=True).stdout)
        voll, stueck = ganz(los("a.wav", "720", 30, {})), ganz(los("b.wav", "720", 30, {"bereich": [1.0, 2.5]}))
        self.assertAlmostEqual(len(stueck), 72000, delta=2)
        self.assertLess(max(abs(voll[48000 + i] - stueck[i]) for i in range(0, 71000, 37)), 40)
        for name in ("a.m4a", "a.mp3"):
            self.assertAlmostEqual(dauer(los(name, "720", 30, {"bereich": [1.0, 2.5]}))["audio"], 1.5, delta=0.06)
        self.assertEqual([x for x in hilfe.ORT.iterdir() if ".teil" in x.name], [])
        for s in p.spuren:
            s["stumm"] = True
        with self.assertRaisesRegex(RuntimeError, "kein Audio"):
            los("c.wav", "720", 30, {})
        with self.assertRaises(ausgabe.Abbruch):
            ausgabe.im_eigenen_prozess(p, hilfe.ORT / "x.gif", "360", 25, 16, lambda w: w < 0.3)
        self.assertEqual([x for x in hilfe.ORT.iterdir() if ".teil" in x.name or x.name == "x.gif"], [])

    # ---- Einsprechen ----
    def test_musik_leiser_bei_sprache(self):
        import array
        p = frisch()
        for name, f, d in (("s.wav", 1000, 1.5), ("u.wav", 200, 6)):
            hilfe.ff("-f", "lavfi", "-i", f"sine=f={f}:d={d}:r=48000", "-af", "volume=2", p.ordner / "medien" / name)
        text = p.neuer_text(0)
        p.clips = [text]
        p.kuerzen_roh({text["nr"]: dict(text)}, 6 - p.laenge, False)
        m = p.neues_medium(0, {"typ": "musik", "datei": "u.wav", "titel": "U", "dauer": 6.0})
        s = p.neue_sprache("s.wav", 2.0, 0.0, 1.5, 1.5)
        self.assertTrue(p.trifft(m, s) and m["spur"] != s["spur"])
        self.assertAlmostEqual(p.laenge, 6)

        def musik():
            """Lautstärke der 200 Hz vor, während und nach der Sprache"""
            aus = hilfe.ORT / "leiser.wav"
            self.assertEqual(ausgabe.mische_ton(p, aus).wait(), 0)
            hilfe.ff("-i", aus, "-af", "lowpass=f=300,lowpass=f=300,lowpass=f=300", hilfe.ORT / "tief.wav")
            b = (hilfe.ORT / "tief.wav").read_bytes()
            d = array.array("h", b[b.find(b"data") + 8:])[::2]
            self.assertAlmostEqual(len(d) / 48000, 6, 1)
            return [max(d[int(t * 48000):int((t + 0.1) * 48000)]) for t in (1.5, 3.0, 4.8)]
        gleich = musik()
        self.assertLess(max(gleich) - min(gleich), 0.15 * max(gleich))
        p.werte["leiser"] = True
        vor, bei, nach = musik()
        self.assertTrue(0.2 * vor < bei < 0.5 * vor and nach > 0.85 * vor, (vor, bei, nach))
        p.werte["leiser_um"] = 0.3
        self.assertTrue(0.6 * vor < musik()[1] < 0.85 * vor)
        spur = p.spuren[p.rang(s)]
        spur["stumm"] = True                        # stumme Sprache senkt nichts ab
        self.assertGreater(musik()[1], 0.9 * vor)

    # ---- Pause und weitere Aufnahmen ----
    def test_pause_im_ton(self):
        """1,5 s Aufnahme, 2 s Pause, 1,5 s Aufnahme: Ton ohne Lücke und ohne Knacken, Bild und Ton gleich lang."""
        import array
        import json
        from gi.repository import GLib, Gst
        from liflow import aufnahme as A
        datei = hilfe.ORT / "pause.mp4"
        a = A.Aufnahme.__new__(A.Aufnahme)
        a.pausen, a.laeuft, a.merke = [], True, lambda: None
        a.pipeline = Gst.parse_launch(
            "videotestsrc is-live=true name=bildschirm ! video/x-raw,width=320,height=240,framerate=30/1 ! openh264enc ! h264parse ! queue ! mux.video_0 "
            "audiotestsrc is-live=true samplesperbuffer=480 freq=500 volume=0.5 ! audioconvert ! "
            f"{A.BLENDFORM} ! identity name=blende0 ! audioconvert ! avenc_aac bitrate=256000 ! aacparse ! queue ! mux.audio_0 mp4mux name=mux ! filesink location={datei}")
        a.tore()
        schleife, ende = GLib.MainLoop(), []
        bus = a.pipeline.get_bus()
        bus.add_signal_watch()
        bus.connect("message::eos", lambda *_: schleife.quit())
        bus.connect("message::error", lambda _b, m: (print(m.parse_error()), schleife.quit()))
        schritte = [(1500, a.pause), (2000, a.pause), (1500, lambda: (ende.append(a.laufzeit()), a.pipeline.send_event(Gst.Event.new_eos())))]

        def naechster():                                    # nacheinander: auf einem vollen Rechner fielen feste Zeiten zusammen
            if schritte:
                ms, tat = schritte.pop(0)
                GLib.timeout_add(ms, lambda: (tat(), naechster()) and False)
        bus.connect("message::state-changed", lambda _b, m: m.src == a.pipeline and m.parse_state_changed()[1] == Gst.State.PLAYING and naechster())
        a.pipeline.set_state(Gst.State.PLAYING)
        schleife.run()
        a.pipeline.set_state(Gst.State.NULL)
        import subprocess
        dauer = [float(s["duration"]) for s in json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=duration", "-of", "json", datei],
                                                                       capture_output=True, text=True).stdout)["streams"]]
        self.assertAlmostEqual(dauer[0], dauer[1], delta=0.08)
        ab, bis = a.pausen[0]                               # auf einem vollen Rechner kommen die Zeitgeber später
        self.assertAlmostEqual(dauer[1], (ende[0] - (bis - ab)) / Gst.SECOND, delta=0.25)
        d = array.array("h", subprocess.run(["ffmpeg", "-v", "error", "-i", datei, "-ac", "1", "-f", "s16le", "-"], capture_output=True).stdout)
        spitzen = [max(map(abs, d[i:i + 480])) for i in range(4800, len(d) - 4800, 480)]
        leise = [n for n, x in enumerate(spitzen) if x < 0.5 * max(spitzen)]
        self.assertTrue(1 <= len(leise) <= 6 and leise[-1] - leise[0] < 7, (leise, a.pausen, dauer))       # nur die weiche Blende am Schnitt
        sprung = max(abs(d[i + 1] - d[i]) for i in range(4800, len(d) - 4800))
        self.assertLess(sprung, 0.09 * max(spitzen))                                    # 500 Hz: höchstens 6,5 % je Wert

    def test_echte_beschreibung(self):
        """Die Kette der echten Aufnahme mit Ton und Mikrofon lässt sich bauen, und ihr Tonteil läuft (hier mit Testton)."""
        from gi.repository import Gst
        from liflow import aufnahme as A
        a = A.Aufnahme.__new__(A.Aufnahme)
        a.fd, a.kamera, a.ton, a.mikrofon, a.ordner, a.pausen = None, None, True, True, hilfe.ORT, []
        text = a.beschreibung(1, False)
        a.pipeline = Gst.parse_launch(text)
        a.tore()
        for teil in [z for z in text.split("  ") if z.startswith("pulsesrc")]:
            kette = "audiotestsrc num-buffers=20 ! " + teil.split(" ! ", 1)[1].rsplit(" ! ", 1)[0] + " ! fakesink"
            p = Gst.parse_launch(kette)
            p.set_state(Gst.State.PLAYING)
            m = p.get_bus().timed_pop_filtered(20 * Gst.SECOND, Gst.MessageType.EOS | Gst.MessageType.ERROR)
            p.set_state(Gst.State.NULL)
            self.assertEqual(m and m.type, Gst.MessageType.EOS, kette)

    def test_zeiten_ohne_pausen(self):
        from liflow import rettung
        neu = lambda name, text: rettung.ohne_pausen(name, text.splitlines(), [[1_000_000_000, 3_000_000_000], [5_000_000_000, None]], 500)
        self.assertEqual(neu("zeiger.txt", "P 500 1 1\nP 1000700 2 2\nB 2000500 1 2 3 4 5 6\nP 3500500 3 3\nP 6000500 4 4\n"),
                         ["P 500 1 1", "P 1000500 2 2", "B 1000500 1 2 3 4 5 6", "P 1500500 3 3", "P 3000500 4 4"])
        self.assertEqual(neu("klicks.txt", "900500 1 ab\n2000500 1 ab\n4000500 1 ab\n"), ["900500 1 ab", "2000500 1 ab"])

    # ---- Keine Aufnahme geht verloren ----
    ABBRUCH = """
import gi, os, sys, time
gi.require_version("Gst", "1.0")
from gi.repository import Gst
Gst.init(None)
p = Gst.parse_launch(sys.argv[1])
p.set_state(Gst.State.PLAYING)
time.sleep(float(sys.argv[2]))
os.kill(os.getpid(), 9)
"""

    def abgebrochen(self, ordner, sekunden=8):
        """Zwei gleiche Aufnahmen mit stillem Computerton und hörbarem Mikrofon, mitten darin getötet: alt.mp4 wie in LiFlow 1.2 und aufnahme.mkv wie jetzt."""
        import subprocess
        import sys
        from liflow import aufnahme as A
        a = A.Aufnahme.__new__(A.Aufnahme)
        a.fd, a.kamera, a.ton, a.mikrofon, a.ordner = None, None, True, True, ordner
        ordner.mkdir(parents=True, exist_ok=True)
        ende = a.beschreibung(1, False).split("  ")[-1].replace("name=mux", "name=k")
        self.assertIn("matroskamux", ende)
        teile = ["videotestsrc is-live=true pattern=ball ! video/x-raw,width=320,height=240,framerate=60/1 ! openh264enc gop-size=30 ! h264parse ! tee name=v"]
        for n, wie in enumerate(("wave=silence", "freq=500")):
            teile.append(f"audiotestsrc is-live=true {wie} ! audio/x-raw,rate=48000,channels=2 ! audioconvert ! avenc_aac bitrate=256000 ! aacparse ! tee name=a{n}")
        for z in "mk":
            teile += [f"v. ! queue ! {z}.video_0", *(f"a{n}. ! queue ! {z}.audio_{n}" for n in (0, 1))]
        teile += [f"mp4mux name=m fragment-duration=1000 fragment-mode=first-moov-then-finalise ! filesink location=\"{ordner}/alt.mp4\"", ende]
        subprocess.run([sys.executable, "-c", self.ABBRUCH, "  ".join(teile), str(sekunden)], stderr=subprocess.DEVNULL)

    @staticmethod
    def pakete(datei, spur):
        import subprocess
        aus = subprocess.run(["ffprobe", "-v", "error", "-select_streams", spur, "-show_entries", "packet=pts_time,data_hash", "-show_data_hash", "md5", "-of", "csv=p=0", str(datei)],
                             capture_output=True, text=True)
        return aus.returncode, [(float(z.split(",")[0]), z.split(",")[1]) for z in aus.stdout.split()]

    def test_abbruch(self):
        """Mitten in der Aufnahme getötet, der Computerton still: Es bleibt fast alles da, bildgenau; auch die MP4 aus LiFlow 1.2 lässt sich retten."""
        import json
        import shutil
        from liflow import ablegen, rettung
        from liflow.projekt import Projekt
        o = hilfe.ORT / "Abbruch.liflow"
        self.abgebrochen(o)
        alt, roh = o / "alt.mp4", o / "aufnahme.mkv"
        self.assertNotEqual(self.pakete(alt, "v:0")[0], 0)              # genau der Fehler, um den es geht
        self.assertFalse(rettung.heil(alt))
        zeiger, info = "P 1000000 5 5\nP 3000000 9 9\n", {"basis": 1000000, "breite": 0, "hoehe": 0, "kamera": False, "ton": True, "mikrofon": True, "beginn": 0,
                                                         "offen": {"fenster": False, "pausen": [[1_000_000_000, 1_500_000_000]]}}
        (o / "zeiger.txt").write_text(zeiger)
        (o / "aufnahme.json").write_text(json.dumps(info))
        vorher = {s: self.pakete(roh, s)[1] for s in ("v:0", "a:0", "a:1")}
        self.assertGreater(vorher["v:0"][-1][0], 6.5)
        self.assertTrue(rettung.noetig(o) and ablegen.ist_projekt(o) and rettung.offene(o) == [o])

        # abgeschnitten an vielen Stellen, wie nach einem Stromausfall: jedes Mal ein lesbarer Film
        ganz = roh.read_bytes()
        for teil in (0.3, 0.5001, 0.77, 0.9):
            t = hilfe.ORT / f"Teil {teil}.liflow"
            t.mkdir()
            (t / "aufnahme.mkv").write_bytes(ganz[:int(len(ganz) * teil)])
            shutil.copy(o / "aufnahme.json", t)
            rettung.fertigstellen(t)
            self.assertGreater(Projekt(t).laenge, teil * 7 - 0.8, teil)

        # der erste Versuch bricht mittendrin ab, der zweite beginnt von vorn; der Zeiger wird nicht zweimal umgerechnet
        echt, zahl = rettung.schreibe, []

        def bricht(datei, text):
            zahl.append(datei)
            if datei.name == "aufnahme.json":
                raise OSError(28, "voll")
            echt(datei, text)
        with mock.patch.object(rettung, "schreibe", bricht), self.assertRaises(OSError):
            rettung.fertigstellen(o)
        self.assertTrue(roh.exists() and rettung.noetig(o))
        rettung.fertigstellen(o)
        self.assertEqual((o / "zeiger.txt").read_text(), "P 1000000 5 5\nP 2500000 9 9\n")
        self.assertEqual(sorted(d.name for d in o.iterdir()), ["alt.mp4", "aufnahme.json", "aufnahme.mp4", "zeiger.txt"])
        self.assertFalse(rettung.noetig(o))
        for s, soll in vorher.items():
            ist = self.pakete(o / "aufnahme.mp4", s)[1]
            self.assertEqual([p[1] for p in ist], [p[1] for p in soll], s)
            self.assertLess(max(abs(a[0] - b[0]) for a, b in zip(ist, soll)), 0.0011, s)
        p = Projekt(o)
        self.assertEqual((p.info["breite"], "offen" in p.info), (320, False))

        # die abgebrochene MP4 aus LiFlow 1.2, einmal mit und einmal ohne aufnahme.json
        for mit in (True, False):
            a = hilfe.ORT / f"Alt {mit}.liflow"
            a.mkdir()
            shutil.copy(alt, a / "aufnahme.mp4")
            (a / "zeiger.txt").write_text(zeiger)
            if mit:
                shutil.copy(o / "aufnahme.json", a)
            self.assertTrue(rettung.noetig(a) and ablegen.ist_projekt(a))
            rettung.fertigstellen(a)
            self.assertFalse(rettung.noetig(a))
            for s, soll in vorher.items():
                ist = self.pakete(a / "aufnahme.mp4", s)[1]
                self.assertEqual([p[1] for p in ist], [p[1] for p in soll][:len(ist)], s)
                self.assertGreater(ist[-1][0], 5.4)
                self.assertLess(max(abs(x[0] - y[0]) for x, y in zip(ist, soll)), 0.002, s)
            q = Projekt(a)
            self.assertEqual((q.info["ton"], q.info["mikrofon"], q.info["breite"]), (True, True, 320))
            if not mit:
                self.assertAlmostEqual(q.info["basis"], 1000000, delta=20000)

    def test_ohne_platz(self):
        """Kein Platz zum Umwandeln: Das Projekt öffnet sich mit der aufgenommenen Datei, und beim nächsten Mal mit Platz entsteht die MP4."""
        import json
        from liflow import rettung, umgebung
        from liflow.projekt import Projekt
        o = hilfe.ORT / "Voll.liflow"
        self.abgebrochen(o, 2.5)
        (o / "aufnahme.json").write_text(json.dumps({"basis": 0, "breite": 0, "hoehe": 0, "kamera": False, "ton": True, "mikrofon": True, "beginn": 0, "offen": {"fenster": False, "pausen": []}}))
        with mock.patch.object(umgebung, "frei", return_value=1000):
            rettung.fertigstellen(o)
            self.assertFalse(rettung.noetig(o))
            p = Projekt(o)
            self.assertEqual(p.film.name, "aufnahme.mkv")
            self.assertGreater(p.laenge, 1.5)
        self.assertTrue(rettung.noetig(o))
        rettung.fertigstellen(o)
        self.assertEqual((rettung.film(o).name, (o / "aufnahme.mkv").exists()), ("aufnahme.mp4", False))
        # ein Film, bei dem ein Stück fehlt, ersetzt nie die Aufnahme
        (o / "aufnahme.mp4").rename(o / "aufnahme.mkv")
        with mock.patch.object(rettung, "_ffprobe", return_value={"streams": [{"nb_frames": "3"}]}):
            self.assertFalse(rettung._wandle(o / "aufnahme.mkv", o / "x.mp4"))

    def test_fenster_zuschnitt(self):
        """Fensteraufnahme: ohne Neukodieren auf das Fenster zugeschnitten, der Zeiger zählt ab der neuen Ecke; auch nach einem Absturz mit Pause."""
        import json
        import subprocess
        from liflow import rettung
        o = hilfe.ORT / "Fenster.liflow"
        o.mkdir()
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=black:s=640x480:r=30:d=3", "-f", "lavfi", "-i", "sine=d=5", "-vf", "drawbox=10:12:300:200:white:fill,drawbox=10:12:40:40:red:fill",
                        "-pix_fmt", "yuv420p", "-bf", "0", "-c:a", "aac", o / "aufnahme.mkv"], check=True)
        (o / "zeiger.txt").write_text("G 1000500 0 0 320 224\nP 1000500 30 40\nP 3500000 50 60\n")
        (o / "aufnahme.json").write_text(json.dumps({"basis": 1000000, "breite": 0, "hoehe": 0, "kamera": False, "ton": True, "mikrofon": False, "beginn": 0,
                                                     "offen": {"fenster": True, "pausen": [[1_000_000_000, 2_000_000_000]]}}))
        rettung.fertigstellen(o)
        info = json.loads((o / "aufnahme.json").read_text())
        self.assertEqual((info["breite"], info["hoehe"]), (300, 200))
        self.assertEqual((o / "zeiger.txt").read_text().splitlines(), ["G 1000500 0 0 320 224", "P 1000500 20 28", "P 2500000 40 48"])
        s = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=width,height,duration", "-of", "json", o / "aufnahme.mp4"], capture_output=True, text=True).stdout)["streams"]
        self.assertEqual((s[0]["width"], s[0]["height"]), (300, 200))
        self.assertAlmostEqual(float(s[0]["duration"]), 5, delta=0.1)       # das letzte Bild steht bis zum Ende des Tons
        ecke = subprocess.run(["ffmpeg", "-v", "error", "-i", o / "aufnahme.mp4", "-frames:v", "1", "-vf", "crop=2:2:0:0,format=rgb24", "-f", "rawvideo", "-"], capture_output=True).stdout
        self.assertTrue(ecke[0] > 200 and ecke[1] < 60, ecke[:3])

    def test_beende_kinder(self):
        """Beim Ende von LiFlow bleibt kein Hilfsprozess zurück; nur der Aufnahmeprozess darf noch sichern."""
        import subprocess
        import sys
        from liflow import umgebung
        warte = [sys.executable, "-c", "import time; time.sleep(60)"]
        helfer, rekorder = subprocess.Popen(warte), subprocess.Popen([*warte, "-m", "liflow.aufnahme"])
        try:
            time.sleep(0.3)
            self.assertIn(helfer.pid, umgebung.kinder())
            self.assertNotIn(rekorder.pid, umgebung.kinder())
            umgebung.beende_kinder(1)
            self.assertIsNotNone(helfer.poll())
            self.assertIsNone(rekorder.poll())
        finally:
            for p in (helfer, rekorder):
                p.kill()
                p.wait()

    def test_laeuft_noch(self):
        """Was gerade aufgenommen wird, steht nicht in der Liste und wird nicht angefasst."""
        from liflow import ablegen, rettung
        o = hilfe.ORT / "Jetzt.liflow"
        o.mkdir()
        (o / "aufnahme.json").write_text('{"offen": {}}')
        (o / "aufnahme.mkv").write_bytes(b"x" * 100)
        with rettung.sperre(o):
            self.assertIsNone(rettung.sperre(o))
            self.assertFalse(rettung.noetig(o) or ablegen.ist_projekt(o))
            with self.assertRaises(OSError):
                rettung.fertigstellen(o)
        self.assertTrue(rettung.noetig(o) and ablegen.ist_projekt(o))
        self.assertFalse(rettung.hat_bild(o))
        with self.assertRaises(rettung.Verloren):
            rettung.fertigstellen(o)
        self.assertTrue((o / "aufnahme.mkv").exists())

    def test_weitere_aufnahme(self):
        """Andere Größe, ohne Computerton: Bild, Zeiger, Ton und Zoom kommen aus der richtigen Aufnahme; Vorhandenes bleibt, wie es war."""
        import json
        from liflow.medien import Bildquellen
        from liflow.szene import Zeichner
        from liflow.zeiger import Zeiger
        p = frisch()
        f, laenge = self.finde(p, "film"), p.laenge
        e1 = p.neuer_effekt("zoom", 2.0)
        bilder = lambda t, z, q, zeiger: [bytes(z.bild(p, zeiger, t, q)[k::4]) for k in range(3)]
        z, q = Zeichner(200, 112), Bildquellen(p)
        self.addCleanup(lambda: (z.zu(), q.zu()))
        vor = {t: bilder(t, z, q, Zeiger.fuer(p)) for t in (0.5, 2.5)}
        stand = p.stand()
        o = p.neuer_aufnahmeordner()
        self.assertEqual(o.name, "1")
        o.mkdir(parents=True)
        self.addCleanup(lambda: __import__("shutil").rmtree(p.ordner / "weitere"))
        hilfe.ff("-f", "lavfi", "-i", "color=0x00ff00:s=640x480:r=30:d=2", "-f", "lavfi", "-i", "sine=f=700:d=2", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                 "-c:a", "aac", o / "aufnahme.mp4")
        (o / "aufnahme.json").write_text(json.dumps({"basis": 1000, "breite": 640, "hoehe": 480, "kamera": False, "ton": False, "mikrofon": True, "beginn": 0}))
        (o / "zeiger.txt").write_text("P 1000 320 240\n")
        (o / "klicks.txt").write_text("1001000 1 ab\n")
        c = p.aufnahme_einfuegen(o, 1.0)
        self.assertAlmostEqual(p.laenge, laenge + 2, 1)
        self.assertEqual(p.film_bei(1.5)[0], c)
        self.assertEqual({d["art"] for d in p.verbunden(c)}, {"film", "mikrofon"})
        self.assertEqual(c["spur"], f["spur"])
        self.assertEqual(p.neuer_aufnahmeordner().name, "2")
        zeiger = Zeiger.fuer(p)
        self.assertEqual(bilder(0.5, z, q, zeiger), vor[0.5])
        self.assertEqual(bilder(2.5 + p.laenge_von(c), z, q, zeiger), vor[2.5])
        r, g, b = (x[56 * 200 + 60] for x in bilder(1.5, z, q, zeiger)[::-1])
        self.assertTrue(g > 200 and r < 40 and b < 40, (r, g, b))
        quelle = p.film_bei(1.5)[1]
        self.assertEqual(zeiger.ort(quelle), (320, 240))
        self.assertAlmostEqual(zeiger.klick(c["von"] + 1.1)[1], c["von"] + 1.0)
        self.assertEqual(ausgabe.tonquelle(p, next(d for d in p.verbunden(c) if d["art"] == "mikrofon")), (o / "aufnahme.mp4", 0))
        self.assertEqual(ausgabe.mische_ton(p, hilfe.ORT / "w.wav").wait(), 0)
        e2 = p.neuer_effekt("zoom", 1.5)
        self.assertEqual([x[0] for x in p.abschnitte(e2["von"], e2["bis"])], [c])
        self.assertNotIn(c, [x[0] for x in p.abschnitte(e1["von"], e1["bis"])])
        m = {c["nr"]: dict(c)}
        p.kuerzen_roh(m, -0.5, False)
        p.kuerzen_roh({c["nr"]: dict(c)}, 9, False)
        self.assertAlmostEqual(p.laenge_von(c), c["dauer"] - c["von"])
        p.kuerzen_roh({c["nr"]: dict(c)}, -9, True)
        self.assertAlmostEqual(c["von"], p.aufnahme_von(c).ab)
        while p.zurueck:
            p.widerrufen()
            if p.stand() == stand:
                break
        self.assertEqual(p.stand(), stand)

    # ---- Klicks ----
    def test_klickgeraete(self):
        from liflow.aufnahme import Klicks
        liste = """N: Name="bcm5974"
S: Sysfs=/devices/pci0000:00/usb1/input/input7
H: Handlers=mouse1 event7

N: Name="XWayKeyz (virtual) Keyboard"
S: Sysfs=/devices/virtual/input/input12
H: Handlers=sysrq rfkill kbd mouse0 event12

N: Name="AT Keyboard"
S: Sysfs=/devices/platform/i8042/input/input1
H: Handlers=sysrq kbd event1

N: Name="Logitech M720"
S: Sysfs=/devices/pci0000:00/usb1/input/input9
H: Handlers=sysrq kbd mouse2 event9

N: Name="Bluetooth-Maus"
S: Sysfs=/devices/virtual/misc/uhid/0005/input/input20
H: Handlers=mouse3 event20
"""
        self.assertEqual(list(Klicks.maeuse(liste)), ["/dev/input/event7", "/dev/input/event9", "/dev/input/event20"])

    def test_klicks_ohne_zugang(self):
        """Ohne lesbare Maus entsteht keine klicks.txt; daran erkennt das Schnittfenster die Sperre."""
        from unittest import mock
        from liflow.aufnahme import Klicks
        from liflow.zeiger import Zeiger
        ordner = hilfe.ORT / "gesperrt"
        ordner.mkdir()
        with mock.patch.object(Klicks, "maeuse", return_value=["/dev/input/gibt-es-nicht"]):
            self.assertFalse(Klicks.zugang())
            k = Klicks(ordner / "klicks.txt")
            k.start()
            k.join(5)
        self.assertFalse(k.is_alive())
        self.assertTrue(Zeiger(ordner, 0).klicks_gesperrt)
        (ordner / "klicks.txt").write_text("1000000 1 ab\n1100000 1 auf\n")
        z = Zeiger(ordner, 0)
        self.assertEqual((z.klicks_gesperrt, z.klicks), (False, [(1.0, 1)]))

    def test_klickfilter(self):
        """Eigenes virtuelles Gerät: Der Kernel liefert nur, was erlaubt ist. Die Codes haben nirgends eine Wirkung."""
        import fcntl
        import os
        import struct
        import time
        from liflow.aufnahme import Klicks
        try:
            u = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
        except OSError:
            self.skipTest("kein Zugriff auf /dev/uinput")
        self.addCleanup(os.close, u)
        ja, nein = 0x2C0, 0x2C1
        fcntl.ioctl(u, 0x40045564, 1)                       # UI_SET_EVBIT EV_KEY
        for code in (ja, nein):
            fcntl.ioctl(u, 0x40045565, code)                # UI_SET_KEYBIT
        os.write(u, struct.pack("80sHHHHi", b"LiFlow-Test", 6, 1, 1, 1, 0) + bytes(4 * 64 * 4))
        fcntl.ioctl(u, 0x5501)                              # UI_DEV_CREATE
        for _i in range(100):
            time.sleep(0.02)
            block = next((b for b in Path("/proc/bus/input/devices").read_text().split("\n\n") if "LiFlow-Test" in b), "")
            wo = next((w for w in block.split() if w.replace("Handlers=", "").startswith("event")), "").replace("Handlers=", "")
            if wo and os.access(f"/dev/input/{wo}", os.R_OK):
                break
        else:
            self.skipTest("kein Zugriff auf /dev/input")
        offen, gefiltert = (os.open(f"/dev/input/{wo}", os.O_RDONLY | os.O_NONBLOCK) for _i in range(2))
        self.addCleanup(lambda: (os.close(offen), os.close(gefiltert)))
        Klicks.filtere(gefiltert, {1: (ja,)})
        for code in (nein, ja, nein):
            for wert in (1, 0):
                os.write(u, struct.pack("llHHi", 0, 0, 1, code, wert) + struct.pack("llHHi", 0, 0, 0, 0, 0))
        time.sleep(0.1)

        def codes(fd):
            return [c for *_z, art, c, _w in struct.iter_unpack("llHHi", os.read(fd, 24 * 64)) if art == 1]
        self.assertEqual(codes(offen), [nein, nein, ja, ja, nein, nein])
        self.assertEqual(codes(gefiltert), [ja, ja])

    def test_serveradresse(self):
        from liflow import einstellungen, frei
        self.assertEqual(einstellungen.WERTE["server"], "")
        for ein, aus in (("server.local", "https://server.local:8796"), (" https://a.b:99/ ", "https://a.b:99"), ("[fd00::1]", "https://[fd00::1]:8796")):
            self.assertEqual(frei.adresse(ein), aus)
        for falsch in ("", "http://a", "a b", "a:xyz"):
            with self.assertRaises(frei.NetzFehler):
                frei.adresse(falsch)
        with self.assertRaisesRegex(frei.NetzFehler, "Adresse"):
            frei._anfrage("/", anmelden=False)

    def test_direkte_quellen(self):
        """Ohne Heimserver direkt suchen: Lizenzregeln, Ausfall einer Quelle, Abschalten; ein gestörter Heimserver wird nicht umgangen."""
        from unittest import mock
        from liflow import einstellungen, frei, quellen
        ov = {"results": [{"id": str(i), "title": "a_b", "creator": "X", "license": lz, "license_version": "4.0", "url": u, "thumbnail": None, "source": "flickr"}
                          for i, (lz, u) in enumerate((("by", "https://x/1.jpg"), ("by-nc", "https://x/2.jpg"), ("by-nd", "https://x/3.jpg"), ("cc0", "http://x/4.jpg"), ("", "https://x/5.jpg")))]}
        def seite(lz):
            return {"imageinfo": [{"url": "https://x/9.webm?u=1", "extmetadata": {"LicenseShortName": {"value": lz}} if lz else {}}], "pageid": 9, "title": "File:Wald.webm",
                    "videoinfo": [{"derivatives": [{"src": f"https://x/{h}.webm", "type": "video/webm; codecs=vp9", "height": h} for h in (240, 720, 1080)]}]}
        co = {"query": {"pages": {str(i): seite(lz) for i, lz in enumerate(("CC BY-SA 4.0", "CC BY-NC 4.0", ""))}}}
        antwort = lambda url: ov if "openverse" in url else co
        with mock.patch.dict(einstellungen.WERTE, server="", netz=True), mock.patch.object(quellen, "_json", side_effect=antwort) as j:
            self.assertEqual([(t["titel"], t["lizenz"], t["quelle"]) for t in frei.suche("t1", "bild") if t["id"][0] == "o"], [("a b", "CC BY 4.0", "Flickr")])
            v, = frei.suche("t2", "video")
            self.assertEqual((v["datei"], v["titel"], v["urheber"], v["endung"]), ("https://x/720.webm", "Wald", "unbekannt", "webm"))
            def halb(url):
                if "openverse" in url:
                    raise OSError("weg")
                return co
            j.side_effect = halb
            self.assertEqual(len(frei.suche("t3", "bild")), 1)
            j.side_effect = OSError("cirrussearch-too-busy-error")
            with self.assertRaisesRegex(frei.NetzFehler, "überlastet"):
                frei.suche("t4", "video")
            n = j.call_count
            einstellungen.WERTE["netz"] = False
            with self.assertRaisesRegex(frei.NetzFehler, "ausgeschaltet"):
                frei.suche("t5", "video")
            einstellungen.WERTE.update(netz=True, server="https://127.0.0.1:9")
            with mock.patch.object(einstellungen, "zeichen", return_value="z"), self.assertRaisesRegex(frei.NetzFehler, "Heimserver"):
                frei.suche("t6", "video")
            self.assertEqual(j.call_count, n)
        with self.assertRaises(ValueError):
            quellen.abruf("file:///etc/hostname")

    def test_ablegen(self):
        """Kopie vollständig und unabhängig, Original unberührt; Fehler und Abbruch hinterlassen nichts; Letzte Projekte nach Bearbeitung."""
        import os
        import time
        from unittest import mock
        from liflow import ablegen, einstellungen, umgebung
        inhalt = lambda o: {str(d.relative_to(o)): (d.read_bytes(), d.stat().st_mtime_ns) for d in o.rglob("*") if d.is_file()}
        orte = hilfe.ORT / "orte"
        ablage, stick = orte / "ablage", orte / "stick"
        ablage.mkdir(parents=True)
        stick.mkdir()
        p = frisch(ALT)
        p.neuer_untertitel(0.5)
        p.neue_marke(1.0, "Mitte")
        c = next(c for c in p.clips if c["art"] == "bild")
        c["kf"] = {"x": [[c["von"], 0.2, "linear"]]}
        p.sichern()
        vorher, werte = inhalt(ALT), []
        kopie = ablegen.kopiere(ALT, stick / "Kopie.liflow", werte.append)
        self.assertEqual(inhalt(kopie), vorher)
        self.assertEqual(inhalt(ALT), vorher)
        self.assertEqual((werte[-1], werte), (1.0, sorted(werte)))
        shutil.move(ALT, ALT.with_name("weg"))          # die Kopie braucht das Original nicht
        try:
            q = Projekt(kopie)
            self.assertEqual(q.daten(), p.daten())
            self.assertTrue(q.aufnahmen[0].film.is_file() and str(q.aufnahmen[0].film).startswith(str(kopie)))
        finally:
            shutil.move(ALT.with_name("weg"), ALT)
        # Fehler: nichts bleibt liegen, das Original bleibt, wie es ist
        with mock.patch.object(umgebung, "frei", return_value=1000), self.assertRaises(OSError) as e:
            ablegen.kopiere(ALT, stick / "Voll.liflow")
        self.assertIn("Speicherplatz", ablegen.grund(e.exception))
        with mock.patch.object(ablegen.os, "fsync", side_effect=OSError(28, "voll")), self.assertRaises(OSError):
            ablegen.kopiere(ALT, stick / "Voll.liflow")
        with self.assertRaises(ablegen.Abgebrochen):
            ablegen.kopiere(ALT, stick / "Ab.liflow", ab=lambda: True)
        with self.assertRaises(FileExistsError):
            ablegen.kopiere(ALT, kopie)
        with self.assertRaises(OSError):
            ablegen.kopiere(ALT, ALT / "medien" / "innen.liflow")
        stick.chmod(0o555)
        try:
            with self.assertRaises(OSError) as e:
                ablegen.kopiere(ALT, stick / "Zu.liflow")
            self.assertIn("schreiben", ablegen.grund(e.exception))
        finally:
            stick.chmod(0o755)
        self.assertEqual([o.name for o in stick.iterdir()], ["Kopie.liflow"])
        self.assertEqual(inhalt(ALT), vorher)
        # Unverändert gesichert zählt nicht als bearbeitet
        os.utime(kopie / "projekt.json", (1000, 1000))
        q.sichern()
        self.assertEqual(ablegen.bearbeitet(kopie), 1000)
        with mock.patch.object(umgebung, "ablage", return_value=ablage), mock.patch.dict(einstellungen.WERTE, projekte=[]), mock.patch.object(einstellungen, "DATEI", orte / "e.json"):
            a, b = Projekt.neu(ablage / "A.liflow"), Projekt.neu(ablage / "B.liflow")
            os.utime(a.ordner / "projekt.json", (3000, 3000))
            os.utime(b.ordner / "projekt.json", (2000, 2000))
            ablegen.merke(kopie)
            ablegen.merke(a.ordner)
            self.assertEqual(einstellungen.WERTE["projekte"], [str(kopie)])
            self.assertEqual([o.name for o in ablegen.letzte()], ["A.liflow", "B.liflow", "Kopie.liflow"])
            q.neue_marke(2.0)
            self.assertEqual(ablegen.letzte()[0], kopie)
            kopie.rename(orte / "abgezogen")
            self.assertEqual(len(ablegen.letzte()), 2)
        # Namen, die LiFlow vergibt, und selbst gewählte
        for name in ("Projekt 25.12.2026 05.31", "Aufnahme 25.12.2026 05.31 (2)", "Recording 2026-12-25 05.31", "Projet 25-12-2026 05.31"):
            self.assertTrue(ablegen.VON_SELBST.fullmatch(name), name)
        for name in ("Urlaub", "Projekt Oma", "Projekt 25.12.2026 05.31 fertig"):
            self.assertFalse(ablegen.VON_SELBST.fullmatch(name), name)
        a.benannt = True                                # leer, aber mit Absicht gesichert: bleibt
        a.sichern()
        self.assertFalse(Projekt(a.ordner).entferne_unberuehrtes())
        self.assertTrue(b.entferne_unberuehrtes())
        a.ordner.rename(ablage / "C.liflow")
        a.umgezogen(ablage / "C.liflow")
        self.assertEqual(a.aufnahmen[0].film, ablage / "C.liflow/aufnahme.mp4")

    def test_quellen_gleichzeitig(self):
        """Jede Quelle zeigt ihre Treffer sofort, langsame und tote bremsen nichts, nichts wechselt den Platz, Doppeltes kommt einmal."""
        import time
        from unittest import mock
        from liflow import quellen
        t = lambda nr, titel="": quellen._treffer(nr, titel or nr, "X", "CC0", "Q", "https://x/" + nr, None, "mp4")
        def nach(s, *treffer, fehler=None):
            def f(*_a, **_k):
                time.sleep(s)
                if fehler:
                    raise fehler
                return list(treffer)
            return f
        def lauf(**f):
            stand, ab = [], time.monotonic()
            with mock.patch.multiple(quellen, FRIST=0.8, **f):
                liste, ganz = quellen.suche("q", "video", teil=lambda x: stand.append((time.monotonic() - ab, [y["id"] for y in x])))
            return [x["id"] for x in liste], ganz, stand, time.monotonic() - ab
        ids, ganz, stand, _z = lauf(commons=nach(0.3, t("c1", "Wald"), t("c2")), peertube=nach(0.05, t("p1", "Wald")), nasa=nach(0, fehler=OSError("tot")), archive=nach(0, t("a1")))
        self.assertEqual((ids, ganz), (["p1", "c2", "a1"], False))              # das Archiv zuletzt, „Wald“ von X nur einmal
        self.assertLess(stand[0][0], 0.2)
        self.assertTrue(all(b[1][:len(a[1])] == a[1] for a, b in zip(stand, stand[1:])))
        ids, ganz, stand, z = lauf(commons=nach(5, t("c1")), peertube=nach(0, t("p1")), nasa=nach(0), archive=nach(0.1, t("a1")))
        self.assertEqual((ids, ganz), (["p1", "a1"], False))
        self.assertTrue(0.7 < z < 1.2, z)
        ids, ganz, *_r = lauf(commons=nach(0), peertube=nach(0), nasa=nach(0), archive=nach(0, t("a1")))
        self.assertEqual((ids, ganz), (["a1"], True))
        with self.assertRaisesRegex(OSError, "tot"):
            lauf(**{n: nach(0, fehler=OSError("tot")) for n in ("commons", "peertube", "nasa", "archive")})
        ab = time.monotonic()
        with mock.patch.multiple(quellen, commons=nach(2), peertube=nach(2), nasa=nach(2), archive=nach(2)):
            self.assertEqual(quellen.suche("q", "video", ab=lambda: time.monotonic() - ab > 0.2)[0], [])      # überholt
            self.assertEqual(quellen.suche("q", "video", aus=[w.name for w in quellen.QUELLEN]), ([], True))
        self.assertLess(time.monotonic() - ab, 0.8)

    def test_sperren(self):
        """Eine gebremste Quelle wird so lange nicht mehr gefragt, wie sie verlangt, auch nach einem Neustart."""
        import time
        from unittest import mock
        from liflow import quellen, umgebung
        kopf = {"Retry-After": "86224"}
        try:
            with mock.patch.object(quellen.Leitung, "hole", return_value=(429, kopf, b"")) as h:
                for _i in range(3):
                    with self.assertRaises(quellen.Gesperrt):
                        quellen._json("https://sperre.test/x?y=1")
                self.assertEqual(h.call_count, 1)
                quellen._sperren = None                 # Neustart
                with self.assertRaises(quellen.Gesperrt):
                    quellen._json("https://sperre.test/x")
                self.assertEqual(h.call_count, 1)
                self.assertGreater(quellen._sperren["sperre.test"], time.time() + 86000)
                h.return_value = 200, {}, b'{"a": 1}'
                quellen._sperren["sperre.test"] = time.time() - 1
                self.assertEqual(quellen._json("https://sperre.test/x"), {"a": 1})
            with self.assertRaises(ValueError):
                quellen._json("http://sperre.test/x")
        finally:
            quellen._sperren = None
            (umgebung.cache() / "sperren.json").unlink(missing_ok=True)

    def test_quellen_auslesen(self):
        """Lizenzregeln und Dateiwahl der einzelnen Quellen."""
        import io
        from unittest import mock
        from liflow import frei, quellen
        u = "509d3fe2-80f5-4a03-8496-95a51b8e6917"
        video = lambda lz, host="a.test", **w: {"uuid": u, "name": "V", "licence": {"id": lz}, "account": {"host": host, "displayName": "N"}, "duration": 3, **w}
        with mock.patch.object(quellen, "_json", return_value={"data": [video(1), video(4), video(2, "böse/../x"), video(7, isLive=True), video(None)]}) as j:
            v, = quellen.peertube("q", "video", 1, True)
            self.assertEqual((v["datei"], v["lizenz"], v["quelle"], v["weg"]), (f"https://a.test/api/v1/videos/{u}", "CC BY", "PeerTube (a.test)", "peertube"))
            self.assertTrue("nsfw=both" in j.call_args.args[0] and "start=40" in j.call_args.args[0] and "licenceOneOf=1&licenceOneOf=2&licenceOneOf=7" in j.call_args.args[0])
        n = lambda nr, **w: {"data": [{"nasa_id": nr, "title": nr, "center": "JSC", **w}], "links": [{"render": "image", "href": f"http://x/{nr} a~{b}.jpg", "width": b} for b in (300, 1900, 4000)]}
        with mock.patch.object(quellen, "_json", return_value={"collection": {"items": [n("a"), n("b", description="© ESA")]}}):
            b, = quellen.nasa("q", "bild", 0)
            self.assertEqual((b["datei"], b["vorschau"]), ("https://x/a%20a~1900.jpg", "https://x/a%20a~300.jpg"))
            self.assertFalse(frei.gemeinfrei(b))            # die NASA will genannt werden
        lz = "http://creativecommons.org/licenses/{}/3.0/".format
        with mock.patch.object(quellen, "_json", return_value={"response": {"docs": [{"identifier": str(i), "title": "T", "licenseurl": x} for i, x in enumerate(
                (lz("by"), lz("by-nc"), lz("by-nd"), lz("by-nc-sa"), lz("by-sa"), "https://x", None, "http://creativecommons.org/publicdomain/zero/1.0/"))]}}):
            self.assertEqual([t["lizenz"] for t in quellen.archive("q", "video", 0)], ["CC BY 3.0", "CC BY-SA 3.0", "CC0"])
        def loese(weg, endung, antwort):
            with mock.patch.object(quellen, "abruf", side_effect=lambda *_a: io.BytesIO(json.dumps(antwort).encode())):
                return quellen.aufloesen({"weg": weg, "endung": endung, "datei": "https://x"})
        f = lambda h, mb, **w: {"resolution": {"id": h}, "size": mb << 20, "fileUrl": f"https://x/{h}.mp4", **w}
        self.assertEqual(loese("peertube", "mp4", {"files": [f(1080, 90), f(720, 40), f(360, 9)]}), (["https://x/720.mp4", "https://x/360.mp4"], "mp4", None))
        self.assertEqual(loese("peertube", "mp4", {"streamingPlaylists": [{"files": [f(720, 900, hasAudio=True, hasVideo=True), f(480, 600, hasAudio=True, hasVideo=True)]}]})[0], ["https://x/480.mp4"])
        self.assertEqual(loese("peertube", "mp4", {"streamingPlaylists": [{"files": [f(720, 9, hasAudio=False, hasVideo=True), f(0, 1, hasAudio=True, hasVideo=False)]}]}),
                         (["https://x/720.mp4"], "mp4", "https://x/0.mp4"))
        self.assertEqual(loese("peertube", "mp4", {"files": [f(720, 9, fileDownloadUrl="https://x/d720.mp4"), f(360, 1)]})[0], ["https://x/d720.mp4", "https://x/720.mp4", "https://x/360.mp4"])
        with self.assertRaises(ValueError):
            loese("peertube", "mp4", {"downloadEnabled": False, "files": [f(720, 1)]})
        namen = [f"http://x/a~{x}.mp4" for x in ("orig", "medium", "small", "mobile")]
        for gross, erwartet in ((set(), "medium"), ({"medium"}, "small"), ({"medium", "small"}, "mobile")):
            with mock.patch.object(quellen, "_groesse", side_effect=lambda u: 10 ** 9 if any(g in u for g in gross) else 10 ** 6):
                self.assertEqual(loese("nasa", "mp4", namen)[0], [f"https://x/a~{erwartet}.mp4"])
        self.assertEqual(loese("nasa", "mp4", ["http://x/a b~orig.mp4", "http://x/a b~medium.mp4"])[0], ["https://x/a%20b~medium.mp4"])
        with self.assertRaises(ValueError):
            loese("nasa", "mp4", ["http://x/a.srt"])
        self.assertEqual(loese("archive", "mp4", {"metadata": {"identifier": "i"}, "files": [{"name": "o r.mp4", "size": "5", "height": "480"}, {"name": "x.ogv"}]})[0],
                         ["https://archive.org/download/i/o%20r.mp4"])

    def test_abgelehnte_server(self):
        """Was sich nicht herunterladen lässt, wird nicht wieder angeboten; nach zwei Ablehnungen gilt das für den Server. Fehlt eine Fassung, kommt die nächste."""
        from unittest import mock
        from liflow import frei, quellen, umgebung
        t = lambda n, server="a.test": quellen._treffer(f"pt{n}", "T", "U", "CC BY", f"PeerTube ({server})", f"https://{server}/{n}", None, "mp4", weg="peertube")
        datei = umgebung.cache() / "abgelehnt.json"
        try:
            quellen._abgelehnt = {}
            with mock.patch.object(quellen, "aufloesen", side_effect=ValueError("nicht freigegeben")):
                for n in (1, 2):
                    self.assertTrue(quellen.ladbar(t(3)))
                    with self.assertRaises(frei.NetzFehler):
                        frei.lade(t(n))
                    self.assertFalse(quellen.ladbar(t(n)))
            quellen._abgelehnt = None                   # Neustart
            self.assertEqual([quellen.ladbar(x) for x in (t(3), t(3, "b.test"))], [False, True])
            quellen._abgelehnt = {}
            versuche = []
            def hole(u, name, _f):
                versuche.append(u)
                if u != "c":
                    raise frei.Abgelehnt("404")
                return umgebung.cache()
            with mock.patch.object(quellen, "aufloesen", return_value=(["a", "b", "c"], "mp4", None)), mock.patch.object(frei, "hole", side_effect=hole):
                frei.lade(t(4))
            self.assertEqual((versuche, quellen.ladbar(t(4))), (["a", "b", "c"], True))
            with mock.patch.object(quellen, "aufloesen", side_effect=OSError("kein Netz")), self.assertRaises(frei.NetzFehler):
                frei.lade(t(5))
            self.assertTrue(quellen.ladbar(t(5)))       # gestört ist nicht abgelehnt
        finally:
            quellen._abgelehnt = None
            datei.unlink(missing_ok=True)

    def test_medienserver(self):
        """Emby und Jellyfin: erkennen, anmelden, suchen, Ausschnitt holen. Passwort und Zeichen stehen nirgends, am Server ändert sich nichts."""
        import subprocess
        import tempfile
        import time
        from pathlib import Path
        from unittest import mock
        from liflow import einstellungen, medienserver as ms, umgebung
        from liflow.medien import Teil, uebernehmen
        from liflow.serverfenster import teil
        import medienserver_nachbau as nb
        bund, alt = {}, dict(einstellungen.WERTE)
        with tempfile.TemporaryDirectory() as x, mock.patch.object(einstellungen, "geheim", bund.get), mock.patch.object(einstellungen, "setze_geheim", lambda n, w, t="": bund.update({n: w}) if w else bund.pop(n, None)):
            n = nb.Nachbau(Path(x) / "emby", film=60)
            j = nb.Nachbau(Path(x) / "jelly", jellyfin=True, film=2)
            try:
                with self.assertRaisesRegex(ms.ServerFehler, "Benutzername oder Passwort"):
                    ms.pruefe(n.ort, "erika.mustermann", "falsch")
                with self.assertRaisesRegex(ms.ServerFehler, "API-Schlüssel"):
                    ms.pruefe(n.ort, schluessel="falsch")
                with self.assertRaisesRegex(ms.ServerFehler, "https"):
                    ms.adresse("http://1.1.1.1:8096")
                self.assertEqual(ms.adresse("1.1.1.1"), ["https://1.1.1.1:443"])
                self.assertEqual(ms.adresse("http://127.0.0.1:8096/web/index.html"), ["http://127.0.0.1:8096"])
                for seite in ("/web/index.html#!/home?serverId=1", "/web/#/home.html", "/web/", "/emby/web/index.html#!/item?id=7"):
                    self.assertEqual(ms.pruefe(n.ort + seite, "erika.mustermann", nb.PASSWORT)[0]["adresse"], f"http://{n.ort}/emby", seite)
                for falsch in ("", "a b", "ftp://127.0.0.1", "http://wer:was@127.0.0.1", "127.0.0.1:x"):
                    with self.assertRaises(ms.ServerFehler, msg=falsch):
                        ms.adresse(falsch)
                e, z, auswahl = ms.pruefe(j.ort, schluessel=nb.SCHLUESSEL)
                self.assertEqual((e["art"], [b for _i, b in auswahl]), ("jellyfin", ["erika.mustermann", "gast"]))
                e, z, auswahl = ms.pruefe(n.ort, "erika.mustermann", nb.PASSWORT)
                self.assertEqual((e["art"], z, auswahl), ("emby", nb.ZEICHEN, []))
                e = ms.eintragen(e, z)
                self.assertEqual(ms.eintragen({**e}, z)["name"], "Emby 2")
                s = ms.server(e["id"])
                self.assertEqual([[b for _i, b in s.bereiche(a)] for a in ("video", "musik")], [["Filme", "Heimvideos"], ["Musik"]])
                liste, mehr = s.suche("", "video")
                self.assertEqual((len(liste), mehr, len(s.suche("", "video", seite=1)[0])), (30, True, 12))
                self.assertEqual([(t["titel"], t["urheber"]) for t in liste[:2]], [("Der Wald", "2019"), ("Ankunft", "Die Reise S1E2")])
                self.assertEqual([t["titel"] for a in ("video", "bild", "musik") for t in s.suche("wald", a)[0]], ["Der Wald", "Wald am Morgen", "Waldlied"])
                self.assertEqual(len(s.suche("", "video", "b1")[0]), 1)
                bild = ms.vorschau(liste[0])
                self.assertTrue(bild.stat().st_size > 1000 and "maxWidth=320" in n.anfragen[-1][1])
                # Ausschnitt: genau, nur dieser Teil, mit Ton
                p = frisch()
                t = s.einzelheiten(liste[0])
                n.gesendet, stand = 0, []
                m = uebernehmen(p, teil(t, 12.0, 2.0, 1000, p, lambda a, b: stand.append(a)))
                self.assertTrue(abs(m["dauer"] - 2) < 0.1 and m["hat_ton"], m)
                self.assertLess(n.gesendet, t["groesse"] * 0.35)      # rund 15 MB braucht jedes Öffnen, egal wie groß der Film ist
                self.assertEqual((stand == sorted(stand), stand[-1]), (True, 1))
                grau = lambda datei, ab: subprocess.run(["ffmpeg", "-v", "error", "-ss", str(ab), "-i", datei, "-frames:v", "1", "-vf", "scale=64:36,format=gray", "-f", "rawvideo", "-"], capture_output=True).stdout
                hier = grau(p.ordner / "medien" / m["datei"], 0.5)
                fern = [sum(abs(a - b) for a, b in zip(hier, grau(n.film, ab))) for ab in (12.5, 12.0, 13.0, 10.5)]
                self.assertEqual(min(fern), fern[0], fern)
                for art, typ in (("bild", "bild"), ("musik", "musik")):
                    m = uebernehmen(p, teil(s.suche("wald", art)[0][0], None, None, 0, p, lambda *_: None))
                    self.assertEqual(m["typ"], typ)
                # Abbruch durch den Benutzer und durch den Server: nichts bleibt liegen
                vorher = set((p.ordner / "medien").iterdir())
                def halt(*_):
                    raise KeyError("halt")
                with self.assertRaises(KeyError):
                    uebernehmen(p, teil(t, 1.0, 15.0, 0, p, halt))
                n.abbruch = t["groesse"] // 3
                with self.assertRaisesRegex(ms.ServerFehler, "abgebrochen|antwortet nicht"):
                    uebernehmen(p, teil(t, 2.0, 15.0, 0, p, lambda *_: None))
                n.abbruch = None
                self.assertEqual(set((p.ordner / "medien").iterdir()), vorher)
                with mock.patch.object(umgebung, "frei", return_value=10 ** 6), self.assertRaisesRegex(ms.ServerFehler, "Speicherplatz"):
                    teil(t, 0, 10, 0, p, None)
                # Geheimnisse: in keiner Datei, keiner Adresse; nur gelesen
                for d in (einstellungen.DATEI, *(q for q in umgebung.cache().rglob("*") if q.is_file()), *(q for q in p.ordner.rglob("*.json"))):
                    inhalt = d.read_bytes()
                    self.assertFalse(any(g.encode() in inhalt for g in (nb.PASSWORT, nb.ZEICHEN, nb.SCHLUESSEL)), d)
                for a in n.anfragen + j.anfragen:
                    self.assertFalse(any(g in a[1] for g in (nb.PASSWORT, nb.ZEICHEN, nb.SCHLUESSEL)) or "Refresh" in a[1] or "Playing" in a[1], a)
                self.assertEqual({a[1] for a in n.anfragen if a[0] != "GET"}, {"/emby/Users/AuthenticateByName"})
                with ms.oeffne(t) as b:
                    import urllib.error
                    import urllib.request
                    with self.assertRaises(urllib.error.HTTPError):
                        urllib.request.urlopen(b.url[:-3])
                ms.entfernen(e["id"])
                self.assertFalse(bild.exists() or "medienserver-" + e["id"] in bund or e["id"] in [q["id"] for q in ms.liste()])
                for _i in range(40):
                    if any("Logout" in a[1] for a in n.anfragen):
                        break
                    time.sleep(0.05)
                self.assertTrue(any("Logout" in a[1] for a in n.anfragen))
                rest = ms.server(ms.liste()[0]["id"])
                n.zu()
                rest.zu()
                ab = time.monotonic()
                with self.assertRaisesRegex(ms.ServerFehler, "antwortet nicht"):
                    rest.suche("", "video")
                self.assertLess(time.monotonic() - ab, 11)
                ms.entfernen(rest.e["id"])
                e, z, _a = ms.pruefe(j.ort, schluessel=nb.SCHLUESSEL)
                ms.eintragen(e, z)
                ms.entferne_alle()
                self.assertEqual((ms.liste(), bund), ([], {}))
            finally:
                j.zu()
                ms._offen.clear()
                einstellungen.WERTE.update(alt)
                einstellungen.setze("medienserver", [])

    def test_immich(self):
        """Immich: Rechte, Suche, nichts Privates zeigen, Formate; Ort und Gerät kommen nicht ins Projekt."""
        import tempfile
        from pathlib import Path
        from unittest import mock
        from liflow import einstellungen, medienserver as ms
        from liflow.medien import uebernehmen
        from liflow.serverfenster import teil
        import medienserver_nachbau as nb
        bund = {}
        with tempfile.TemporaryDirectory() as x, mock.patch.object(einstellungen, "geheim", bund.get), mock.patch.object(einstellungen, "setze_geheim", lambda n, w, t="": bund.update({n: w}) if w else bund.pop(n, None)):
            n = nb.ImmichNachbau(Path(x) / "immich")
            try:
                with self.assertRaisesRegex(ms.ServerFehler, "braucht einen API-Schlüssel"):
                    ms.pruefe(n.ort, "wer", "was")
                with self.assertRaisesRegex(ms.ServerFehler, "stimmt nicht"):
                    ms.pruefe(n.ort, schluessel="falsch")
                alle, n.rechte = n.rechte, ("asset.read", "person.read")
                with self.assertRaisesRegex(ms.ServerFehler, "Rechte: asset.view, asset.download$"):
                    ms.pruefe(n.ort, schluessel=nb.IMMICH)
                n.rechte = alle[:3]
                e, z, auswahl = ms.pruefe(n.ort, schluessel=nb.IMMICH)
                for seite in ("/photos", "/photos/", "/albums/1f3c-22", "/search?query=%7B%22a%22%3A1%7D", "/people/pe1?at=i1#x"):
                    self.assertEqual(ms.pruefe(f"http://{n.ort}{seite}", schluessel=nb.IMMICH)[0]["adresse"], f"http://{n.ort}", seite)
                self.assertTrue("album.read, person.read" in e["hinweis"] and (e["art"], e["version"], auswahl) == ("immich", "3.2.2", []), e)
                e = ms.eintragen(e, z)
                s = ms.server(e["id"])
                self.assertEqual([b[1] for b in s.bereiche("bild")], ["Favoriten", "Monate", "Archiv"])
                n.rechte = alle
                bereiche = {b[1]: b for b in s.bereiche("bild")}
                self.assertEqual((bereiche["Alben"][2], bereiche["Personen"][2]), ([("a:al1", "Urlaub")], [("p:pe1", "Testperson")]))
                namen = lambda *a: [t["titel"] for t in s.suche(*a)[0]]
                liste, mehr = s.suche("", "bild")
                self.assertEqual(([t["titel"] for t in liste[:3]], mehr), (["Wald", "Handy", "Live"], True))
                gezeigt = {t for w in ("", "wald", "gesperrt", "papierkorb", "archiviert", "live", "2024") for b in (None, "favoriten", "m:2024-12") for a in ("bild", "video") for t in namen(w, a, b)}
                self.assertFalse(gezeigt & {"GESPERRT", "PAPIERKORB", "Archiviert"} or (("Live" in namen("live", "video"))), gezeigt)
                self.assertEqual((namen("", "bild", "archiv"), namen("", "bild", "favoriten"), namen("", "bild", "a:al1"), namen("", "bild", "p:pe1")), (["Archiviert"], ["Wald"], ["Handy"], ["Live"]))
                self.assertEqual((namen("05.2023", "bild"), namen("", "bild", "m:2024-12"), namen("24.12.2024", "video")), (["Live"], ["Wald", "Handy"], ["Film", "Hochkant"]))
                for klug in ("kaputt", False):                  # Bilderkennung ausgefallen oder nicht eingerichtet: Dateiname, dann Ort
                    n.klug = klug
                    s.__dict__.pop("_klug", None)
                    self.assertEqual((namen("wald", "bild"), namen("Musterstadt", "video")), (["Wald"], ["Film", "Hochkant"]))
                bild = ms.vorschau(liste[0])
                self.assertTrue(bild.stat().st_size > 100)
                p, seite = frisch(), {}
                videos = s.suche("", "video")[0]
                for t in (*liste[:3], *videos, liste[2] | {"nr": liste[2]["bewegung"], "art": "video"}):
                    if t["art"] == "video":
                        t = s.einzelheiten(t)
                    m = uebernehmen(p, teil(t, *((2.0, 1.5) if t["titel"] == "Film" else (None, None)), 0, p, lambda *_: None))
                    seite[t["titel"], t["art"]] = round(m["seite"], 2), m["typ"]
                    if t["titel"] == "Film":
                        self.assertAlmostEqual(m["dauer"], 1.5, delta=0.1)
                self.assertEqual(seite, {("Wald", "bild"): (0.5, "bild"), ("Handy", "bild"): (1.33, "bild"), ("Live", "bild"): (0.5, "bild"), ("Film", "video"): (1.78, "video"),
                                         ("Hochkant", "video"): (0.56, "video"), ("Live", "video"): (1.78, "video")})
                for d in (q for ordner in (p.ordner, bild.parent) for q in ordner.rglob("*") if q.is_file()):
                    self.assertFalse(any(g in d.read_bytes() for g in (b"GEHEIM", b"+54.1", b"eXIf", b"Exif", nb.IMMICH.encode(), b"Musterstadt")), d)
                self.assertFalse(any(nb.IMMICH in a[1] for a in n.anfragen))
                self.assertEqual({a[1] for a in n.anfragen if a[0] != "GET"}, {"/api/search/metadata", "/api/search/smart"})
                self.assertNotIn(nb.IMMICH, einstellungen.DATEI.read_text())
                ms.entfernen(e["id"])
                self.assertFalse(bild.parent.exists() or bund)
            finally:
                n.zu()
                ms._offen.clear()
                einstellungen.setze("medienserver", [])

    def test_hdr(self):
        """HDR wird auf normale Helligkeit umgerechnet: Weiß bleibt hell, Mittelgrau mittelgrau. Normale Filme ändern sich nicht."""
        import subprocess
        import tempfile
        from pathlib import Path
        from liflow.medien import uebernehmen
        p = frisch()
        with tempfile.TemporaryDirectory() as x:
            for kennlinie, nr, weiss in (("smpte2084", 16, 572), ("arib-std-b67", 18, 721), ("bt709", 1, 940)):
                d = Path(x) / f"{nr}.mp4"
                farbe = ("bt2020", "bt2020nc") if nr != 1 else ("bt709", "bt709")
                subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=s=320x180:d=0.5:r=25", "-vf", f"format=yuv420p10le,geq=lum='if(lt(X,W/2),{weiss},397)':cb=512:cr=512", "-c:v", "libx265",
                                "-x265-params", f"log-level=error:colorprim={farbe[0]}:transfer={kennlinie}:colormatrix={farbe[1]}:range=limited", d], check=True)
                m = uebernehmen(p, d)
                g = subprocess.run(["ffmpeg", "-v", "error", "-i", p.ordner / "medien" / m["datei"], "-frames:v", "1", "-vf", "scale=8:8,format=gray", "-f", "rawvideo", "-"], capture_output=True).stdout
                self.assertTrue(195 < g[33] and 88 < g[38] < 112, (kennlinie, g[33], g[38]))

    def test_sensible_inhalte(self):
        """Ab Werk aus; an fragt LiFlow Openverse mit mature=true, den Heimserver mit sensibel=1. Lizenzregeln bleiben, Commons unverändert."""
        import urllib.parse
        from unittest import mock
        from liflow import einstellungen, frei, quellen
        self.assertFalse(einstellungen.WERTE["sensibel"])
        adressen = []
        def antwort(url):
            adressen.append(url)
            return {"results": [{"id": "1", "license": "by", "url": "https://x/1.jpg", "source": "flickr"}, {"id": "2", "license": "by-nc", "url": "https://x/2.jpg"}]}
        def frage(q, art):
            adressen.clear()
            liste = frei.suche(q, art)
            return liste, {urllib.parse.urlsplit(u).hostname: urllib.parse.parse_qs(urllib.parse.urlsplit(u).query) for u in adressen}
        with mock.patch.dict(einstellungen.WERTE, server="", netz=True), mock.patch.object(quellen, "_json", side_effect=antwort):
            for art in ("bild", "gif", "musik", "geraeusch"):
                for an in (False, True, False):
                    einstellungen.WERTE["sensibel"] = an
                    liste, wege = frage("s1", art)
                    if adressen:                        # beim dritten Mal aus dem Tagesspeicher, und zwar aus dem richtigen
                        self.assertEqual(wege["api.openverse.org"].get("mature"), ["true"] if an else None)
                        self.assertEqual(wege["api.openverse.org"]["license_type"], ["commercial,modification"])
                        self.assertNotIn("mature", wege.get("commons.wikimedia.org", {}))
                    self.assertEqual([t["id"] for t in liste], ["o1"])
            einstellungen.WERTE["server"] = "https://server.test:8796"
            pfade = []
            def anfrage(pfad, **_w):
                pfade.append(pfad)
                return mock.Mock(status=200, read=lambda: b"[]", getheader=lambda _n: None)
            with mock.patch.object(frei, "_anfrage", side_effect=anfrage):
                for an in (False, True):
                    einstellungen.WERTE["sensibel"] = an
                    frei.suche("s2", "bild")
                with mock.patch.dict(einstellungen.WERTE, {"quellen_aus": ["peertube", "pixabay"], "sensibel": False}):
                    frei.suche("s2", "bild")
            self.assertEqual(["sensibel=1" in x for x in pfade], [False, True, False])
            self.assertTrue(pfade[-1].endswith("&aus=peertube,pixabay") and "aus=" not in pfade[0], pfade)

    def test_ausschnitt(self):
        """Nach dem Zuschneiden zeigt der Film genau den Ausschnitt des ganzen Bilds; zurück ergibt wieder denselben Stand."""
        from liflow.medien import Bildquellen
        from liflow.szene import Zeichner
        p = frisch()
        p.neues_medium(0, {"typ": "bild", "datei": "b.png", "seite": 4 / 3, "titel": "B"}).update(ein=0, aus=0, schatten=True, dreh=20)
        p.neuer_text(0).update(ein=0, aus=0, y=0.4)
        p.neuer_hinweis(0, "pfeil").update(ein=0, aus=0)
        p.neuer_hinweis(0, "kreis", 0.4).update(ein=0, aus=0)
        q = Bildquellen(p)

        def male():
            z = Zeichner(p.breite, p.hoehe)
            d = z.bild(p, None, 1.0, q)
            z.zu()
            return d
        ganz, W, stand = male(), p.breite, p.stand()
        rahmen = [100, 20, 440, 300]
        p.zuschneiden_roh(rahmen)
        self.assertEqual((p.breite, p.hoehe, p.format()), (440, 300, "frei"))
        teil = male()
        summe = n = 0
        for y in range(0, 300, 3):
            for x in range(0, 440, 3):
                a, b = ((y + 20) * W + x + 100) * 4, (y * 440 + x) * 4
                summe += sum(abs(ganz[a + k] - teil[b + k]) for k in range(3)) / 3
                n += 1
        self.assertLess(summe / n, 1.0)
        p.zuschneiden_roh(None)
        self.assertEqual(p.format(), "original")
        for a, b in zip(stand["clips"], p.clips):
            for k in ("x", "y", "groesse", "b", "h"):
                if k in a:
                    self.assertAlmostEqual(a[k], b[k], 9)
        for name, soll in (("9:16", 9 / 16), ("1:1", 1), ("4:3", 4 / 3)):
            p.zuschneiden_roh(p.format_ausschnitt(name))
            self.assertEqual(ausgabe.masse(p, "original"), (p.breite, p.hoehe))
            self.assertEqual(p.format(), name)
            self.assertLess(abs(p.breite / p.hoehe - soll), 0.01)
        p.zuschneiden_roh(p.format_ausschnitt("9:16"))
        self.assertEqual(ausgabe.masse(p, "1080")[0], 1080)
        q.zu()

    def test_ausgabe_farben(self):
        """Weiß, Grau und kräftige Farben einer Aufnahme kommen im Export unverändert an."""
        ort = hilfe.ORT / "Farben.liflow"
        shutil.copytree(NEU, ort)
        p = frisch(ort)
        ein, aus = p.film, hilfe.ORT / "farben-aus.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-nostdin", "-f", "lavfi", "-i", f"color=white:s={p.breite}x{p.hoehe}:r=30:d=1",
                        "-vf", "format=gbrp," + ",".join(f"drawbox=x={x}:y=40:w=60:h=60:t=fill:color={f}" for x, f in
                                          ((40, "red"), (140, "blue"), (240, "gray"), (340, "lime"))) +
                        ",scale=out_color_matrix=bt709:out_range=tv,format=yuv420p", "-colorspace", "bt709", "-color_range", "tv",
                        "-crf", "5", str(ein)], check=True)
        p.clips = [c for c in p.clips if c["art"] == "film"][:1]
        p.clips[0].update(ab=0.0, von=0.0, bis=1.0, tempo=1.0)
        p.effekte, p.werte["zeiger_zeigen"] = [], False
        ausgabe.ausgeben(p, aus, "original", 30, 16)

        def farben(datei):
            d = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-ss", "0.5", "-i", str(datei), "-frames:v", "1", "-vf",
                                "scale=in_color_matrix=bt709:in_range=tv,format=rgb24", "-f", "rawvideo", "-"], capture_output=True).stdout
            return [tuple(d[(70 * p.breite + x) * 3:][:3]) for x in (10, 70, 170, 270, 370)]
        a, b = farben(ein), farben(aus)
        self.assertTrue(all(abs(v - w) <= 2 for m, n in zip(a, b) for v, w in zip(m, n)), (a, b))

    def test_ausgabe(self):
        p = frisch(ALT)
        ziel = hilfe.ORT / "aus.mp4"
        ausgabe.ausgeben(p, ziel, "720", 30)
        from liflow.projekt import filmdauer
        self.assertAlmostEqual(filmdauer(ziel), p.gesamt, delta=0.05)
        self.assertEqual(p.stand(), Projekt(ALT).stand())

    # ---- Start ----
    def test_kein_fremder_code_aus_dem_startordner(self):
        """Startskript, Aufnahme und Export laden nichts aus dem Ordner, in dem man LiFlow startet."""
        import os
        from unittest import mock
        from liflow import VERSION, aufnahme
        falle, wurzel = hilfe.ORT / "falle", Path(__file__).resolve().parent.parent
        shutil.rmtree(falle, ignore_errors=True)
        (falle / "liflow").mkdir(parents=True)
        for d in ("json.py", "gi.py", "liflow/__init__.py", "liflow/__main__.py", "liflow/aufnahme.py", "liflow/ausgabe.py"):
            (falle / d).write_text("print('FREMD')\nraise SystemExit(9)\n")
        skript = hilfe.ORT / "liflow-start"
        skript.write_text((wurzel / "daten/liflow").read_text().replace("@ORT@", str(wurzel)))
        rein = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        lauf = lambda arg, env: subprocess.run(arg, env=env, cwd=falle, capture_output=True, text=True, timeout=60)
        self.assertIn("FREMD", lauf([sys.executable, "-m", "liflow"], rein).stdout)       # die Falle greift
        e = lauf(["sh", skript, "--version"], rein)
        self.assertEqual((e.returncode, e.stdout.strip()), (0, f"LiFlow {VERSION}"), e.stderr)
        with mock.patch.dict(os.environ, rein, clear=True), mock.patch("subprocess.Popen") as start:
            aufnahme.starte_prozess(hilfe.ORT / "nie", False, False, None)
        arg = start.call_args.args[0]                   # nur die Hilfe zeigen lassen, nichts aufnehmen
        e = lauf([*arg[:arg.index("liflow.aufnahme") + 1], "--help"], start.call_args.kwargs["env"])
        self.assertEqual(e.returncode, 0, e.stdout + e.stderr)
        self.assertIn("--mikrofon", e.stdout)
        p, ziel, hier = frisch(), hilfe.ORT / "falle.png", os.getcwd()
        os.chdir(falle)
        try:
            with mock.patch.dict(os.environ, rein, clear=True):
                ausgabe.im_eigenen_prozess(p, ziel, "360", 30, 16, lambda w: True, {"zeit": 0.5})
        finally:
            os.chdir(hier)
        self.assertTrue(ziel.exists())

    # ---- Leer angelegt ----
    def leer(self, name):
        shutil.rmtree(hilfe.ORT / f"{name}.liflow", ignore_errors=True)
        return Projekt.neu(hilfe.ORT / f"{name}.liflow")

    def test_leer_angelegt(self):
        p = self.leer("Leer")
        self.assertEqual((p.clips, p.spuren, p.laenge, p.gesamt, p.breite, p.hoehe, p.format()), ([], [], 0, 0, 1920, 1080, "original"))
        self.assertTrue(p.unberuehrt() and Projekt(p.ordner).unberuehrt())
        (p.ordner / "projekt.json").unlink()                # auch ohne Schnittdatei geht es auf
        self.assertEqual(Projekt(p.ordner).clips, [])
        self.assertTrue(p.entferne_unberuehrtes())
        self.assertFalse(p.ordner.exists())
        with self.assertRaises(FileExistsError):
            self.leer("Leer")
            Projekt.neu(hilfe.ORT / "Leer.liflow")

    def test_leer_nichts_wird_geloescht(self):
        """Alles, was jemand getan haben kann, hält den Ordner fest."""
        def fremde_datei(p):
            (p.ordner / "medien").mkdir()
            (p.ordner / "medien/x.png").write_text("x")
        for nr, tat in enumerate((lambda p: p.neuer_text(0), lambda p: p.neue_marke(0), lambda p: p.werte.update(fps=30), fremde_datei,
                                  lambda p: (p.ordner / "notiz.txt").write_text("x"),
                                  lambda p: setattr(p, "ordner", p.ordner.rename(hilfe.ORT / "Umbenannt.liflow")))):
            p = self.leer(f"Halt{nr}")
            tat(p)
            self.assertFalse(p.entferne_unberuehrtes(), nr)
            self.assertTrue((p.ordner / "aufnahme.json").exists() and (p.ordner / "projekt.json").exists(), nr)
            shutil.rmtree(p.ordner)
        frisch()
        p = Projekt(NEU)
        p.clips = []
        self.assertFalse(p.entferne_unberuehrtes())         # ein Projekt mit eigener Aufnahme nie
        frisch()

    def test_leer_inhalt(self):
        p = self.leer("Inhalt")
        m = p.neues_medium(0, {"typ": "musik", "datei": "m.m4a", "dauer": 10.0})
        self.assertAlmostEqual(p.laenge_von(m), 10)         # ohne Bild gibt es kein Ende, an dem Musik aufhört
        self.assertEqual((p.breite, p.hoehe), (1920, 1080))
        v = p.neues_medium(0, {"typ": "video", "datei": "v.mp4", "dauer": 4.0, "hat_ton": True, "seite": 640 / 360, "masse": (640, 360)})
        self.assertEqual((p.breite, p.hoehe, v["groesse"]), (1920, 1080, 1.0))      # kleines Video: gleiches Seitenverhältnis, größer
        self.assertNotIn("masse", v)
        h = p.neues_medium(1, {"typ": "video", "datei": "v.mp4", "dauer": 4.0, "hat_ton": True, "seite": 9 / 16, "masse": (1080, 1920)})
        self.assertEqual((p.breite, p.hoehe), (1920, 1080))                         # nur das erste bestimmt
        self.assertLess(h["groesse"], 1)
        self.assertEqual(Projekt(p.ordner).stand(), p.stand())
        self.assertTrue(p.loeschen(list(p.clips)))                                  # hier darf auch der letzte Clip weg
        self.assertEqual(p.clips, [])
        p.widerrufen()
        self.assertEqual(len(p.clips), 3)
        self.assertTrue(p.bereich_loeschen(0, 20))
        self.assertEqual(p.untertitel_laden([(0.0, 2.0, "a"), (50.0, 52.0, "b")]), 2)
        shutil.rmtree(p.ordner)
        p = self.leer("Hoch")
        p.neues_medium(0, {"typ": "video", "datei": "v.mp4", "dauer": 4.0, "hat_ton": False, "seite": 9 / 16, "masse": (1080, 1920)})
        self.assertEqual((p.breite, p.hoehe), (1080, 1920))
        p.zuschneiden_roh(p.format_ausschnitt("1:1"))
        self.assertEqual((p.breite, p.hoehe), (1080, 1080))
        p.widerrufen()
        self.assertEqual((p.breite, p.hoehe), (1920, 1080))


if __name__ == "__main__":
    unittest.main()
