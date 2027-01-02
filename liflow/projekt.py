"""Projekt: Ordner <name>.liflow mit der Aufnahme und projekt.json (Schnitt). Die Aufnahme selbst wird nie verändert.
Ein neues, leeres Projekt hat keine erste Aufnahme: In seiner aufnahme.json steht „leer“. Was man später aufnimmt, liegt in weitere/.

Zeiten in Sekunden. Alles auf der Zeitachse ist ein Clip auf einer Spur; spuren[0] liegt im Bild ganz vorn.
Ein Clip beginnt bei „ab“ und zeigt den Abschnitt von–bis seiner Quelle; bei Text und Bild ist das nur eine Länge.
Clips derselben Aufnahme (Film, Kamera, Ton, Mikrofon) tragen dieselbe „gruppe“ und bewegen sich zusammen, bis man sie löst.
Zoom, Fokus und Verpixeln hängen an der Aufnahmezeit und wandern deshalb mit dem Film mit.
"""
import copy
import errno
import json
import os
import math
import shutil
import subprocess
import time
from pathlib import Path

from .i18n import tr
from . import bewegung, einstellungen, rettung

FASSUNG = 2
MIN_CLIP = 0.1
SPURHOEHE = 48
STANDARD = {"zeiger": 1.5, "zeiger_zeigen": True, "klicks": True, "rauschen": False, "leiser": False, "leiser_um": 0.7, "fps": 60,
            "leinwand": None,                               # Ausschnitt [x, y, b, h] in Punkten der Aufnahme; None = ganz
            "grund": None}                                  # [b, h] eines leer angelegten Projekts nach dem ersten Video; None = wie angelegt
BILDRATEN = (24, 25, 30, 50, 60)
FORMATE = {"16:9": 16 / 9, "9:16": 9 / 16, "1:1": 1.0, "4:3": 4 / 3}
STANDARD_1 = {**STANDARD, "ton": 1.0, "mikrofon": 1.0, "kamera_zeigen": True, "kamera_groesse": 0.24, "kamera_x": 0.86,
              "kamera_y": 0.80, "kamera_rund": True}
EFFEKTE = {
    "zoom": {"fuer": 3.0, "faktor": 2.0, "x": 0.5, "y": 0.5},
    "fokus": {"fuer": 3.0, "radius": 0.2, "dunkel": 0.6},
    "pixel": {"fuer": 3.0, "x": 0.5, "y": 0.5, "b": 0.25, "h": 0.12},
}
TEXT = {"text": tr("Text"), "x": 0.5, "y": 0.85, "groesse": 0.06, "farbe": "#ffffff", "grund": True}
# Untertitel sind Texte mit gemeinsamem Aussehen; ihr y ist die Unterkante, damit zwei Zeilen nach oben wachsen
UNTERTITEL = {"text": tr("Untertitel"), "x": 0.5, "y": 0.96, "groesse": 0.045, "farbe": "#ffffff", "grund": True, "untertitel": True, "ein": 0.0, "aus": 0.0}
# Bildwerte eines Clips; im Projekt steht nur, was davon abweicht. Schatten in Anteilen der Filmhöhe, Zuschnitt in Anteilen des Clips
VORGABE = {"x": 0.5, "y": 0.5, "groesse": 1.0, "dreh": 0.0, "deckkraft": 1.0, "zl": 0.0, "zr": 0.0, "zo": 0.0, "zu": 0.0, "ecken": 0.0,
           "schatten": False, "s_deck": 0.5, "s_weich": 0.03, "s_abstand": 0.012, "saettigung": 1.0, "helligkeit": 1.0, "kontrast": 1.0,
           "laut": 1.0, "tempo": 1.0, "unscharf": 0.0, "spiegel_h": False, "spiegel_v": False,
           "gs_farbe": None, "gs_toleranz": 0.6, "gs_kante": 0.3, "gs_saum": True}         # gs_farbe: diese Hintergrundfarbe wird durchsichtig
VORGABE_ART = {"kamera": {"x": 0.86, "y": 0.8, "groesse": 0.24, "ecken": 0.16}, "musik": {"laut": 0.5},
               "text": {"y": 0.85, "groesse": 0.06, "schrift": "Inter Semi-Bold", "ausrichtung": "mitte", "zweite": 1.0, "linie": False,
                        "linienfarbe": "#ff9500", "grundfarbe": None, "grunddeck": 0.72},
               "hinweis": {"strich": 0.01, "farbe": "#ffd60a", "gefuellt": False, "b": 0.2, "h": 0.2}}
# Text kommt und geht in Stücken: tb_ein und tb_aus nennen die Stücke, None = ohne. Dauer in Sekunden, Weg in Schrifthöhen,
# ueber = wie weit sich die Stücke überlappen
TEXTSTUECKE = {"zeichen": tr("Zeichenweise"), "wort": tr("Wortweise"), "zeile": tr("Zeilenweise"), "ganz": tr("Alle gleichzeitig")}
RICHTUNGEN = {"unten": (0, 1), "oben": (0, -1), "links": (-1, 0), "rechts": (1, 0), "keine": (0, 0)}
for _s, _r, _k in (("ein", "unten", "ende"), ("aus", "oben", "start")):
    VORGABE_ART["text"].update({f"tb_{_s}": None, f"tb_{_s}_dauer": 0.75, f"tb_{_s}_richtung": _r, f"tb_{_s}_weg": 1.0, f"tb_{_s}_ueber": 0.5,
                                f"tb_{_s}_kurve": _k, f"tb_{_s}_blass": True})
# Gezeichnete Hinweise: b und h in Anteilen des Films; Pfeil und Linie laufen über die Breite und zeigen in Richtung der Drehung
FORMEN = {"pfeil": tr("Pfeil"), "linie": tr("Linie"), "rechteck": tr("Rechteck"), "kreis": tr("Kreis")}
STRICHE = ("pfeil", "linie")
AUFNAHME = ("film", "kamera", "ton", "mikrofon")
BILDER = ("film", "kamera", "video", "bild", "folge", "text", "hinweis")       # im Bild zu sehen; der Rest ist nur zu hören
BLENDE = 0.25                                                       # Texte, Bilder und Videos blenden ein und aus
UEBERGAENGE = {"blende": tr("Kreuzüberblendung"), "schieben": tr("Schieben"), "wischen": tr("Wischen"), "schwarz": tr("Über Schwarz")}
ENDLOS = ("text", "hinweis", "bild", "folge")                                  # ohne eigene Länge, beliebig dehnbar


def vorgabe(c, name):
    art = VORGABE_ART.get(c["art"], {})
    return art[name] if name in art else VORGABE[name]


def wert(c, name):
    return c[name] if name in c else vorgabe(c, name)


def kontrast(schrift):
    """Hintergrundfarbe eines Texts, solange keine gewählt ist."""
    return "#000000" if sum(int(schrift[i:i + 2], 16) for i in (1, 3, 5)) > 1.5 * 255 else "#ffffff"


def endlos(c):
    """Ohne eigene Länge, beliebig dehnbar: Texte, Bilder und Standbilder."""
    return c["art"] in ENDLOS or "still" in c


def blendzeit(c, seite):
    """Dauer des Übergangs am Anfang ("ein") oder Ende ("aus") eines Clips, ohne Nachbarn."""
    if c.get(f"tb_{seite}") and seite + "_art" not in c:    # der Text kommt oder geht schon in Stücken
        return 0.0
    return c.get(seite, BLENDE if c["art"] in BILDER and c["art"] not in ("film", "kamera") else 0.0)


def einpassen(seite, breite, hoehe):
    """Größe, in der ein Bild mit diesem Seitenverhältnis gerade ganz in den Film passt."""
    return min(breite, hoehe * seite), min(hoehe, breite / seite)


EIGENES = {"nr", "spur", "art", "ab", "von", "bis", "tempo", "gruppe", "text", "ein", "aus", "ein_art", "aus_art", "kf", "fest"}     # nicht für alle Untertitel
WEIT = 100000.0             # Quellzeiten der n-ten weiteren Aufnahme beginnen bei n · WEIT


SCHNITT = ("projekt.json", "projekt.vorige.json", "projekt.json.neu", "projekt.vorige.json.neu")          # was sichern() anlegt


class Aufnahme:
    """Eine Aufnahme im Projekt: Dateien, Maße und wo ihre Zeiten beginnen."""

    def __init__(self, ordner, nr=0):
        self.ordner, self.nr, self.ab = Path(ordner), nr, nr * WEIT
        self.info = json.loads((self.ordner / "aufnahme.json").read_text())
        self.b, self.h, self.film = self.info["breite"], self.info["hoehe"], rettung.film(self.ordner)
        self._dauer = None

    @property
    def dauer(self):
        if self._dauer is None:
            self._dauer = filmdauer(self.film)
        return self._dauer

    def marken(self):
        """Beim Aufnehmen gesetzte Marken in Sekunden."""
        datei = self.ordner / "marken.txt"
        zeiten = [(int(z) - self.info["basis"]) / 1e6 for z in datei.read_text().split() if z.isdigit()] if datei.exists() else []
        return [t for t in zeiten if 0 <= t <= self.dauer]


class Projekt:
    def __init__(self, ordner, daten=None):
        """daten: Stand, der statt der gesicherten Datei gilt (Export)."""
        self.ordner = Path(ordner)
        self.aufnahmen = {0: Aufnahme(self.ordner)}
        self.info = self.aufnahmen[0].info
        self.werte = dict(STANDARD)
        self.ungesichert = None                                 # "voll", "ordner" oder "anders", solange der Stand nur im Speicher steht
        self.bei_sichern = None                                 # wird gerufen, wenn sich das ändert
        self.geholt = None                                      # Zeit des letzten guten Standes, wenn die neueste Datei beschädigt war
        self._beschaedigt = False
        datei = self.ordner / "projekt.json"
        daten = daten or self._lies(datei)
        if daten and daten["fassung"] > FASSUNG:
            raise ValueError(tr("Das Projekt stammt aus einer neueren Fassung von LiFlow."))
        self.zurueck, self.vor = [], []
        self.benannt = bool(daten and daten.get("benannt"))      # Name und Ort hat der Nutzer bestimmt
        if daten and daten["fassung"] == FASSUNG:
            self.dauer = daten["dauer"]
            self._setze(daten)
            self.nr = max((x["nr"] for x in self.clips + self.effekte + self.spuren), default=0)
            self.nr = max(self.nr, *(c.get("gruppe") or 0 for c in self.clips), *(m["nr"] for m in self.marken), 0)
        else:
            if daten:
                alt = self.ordner / "projekt-fassung1.json"
                if not alt.exists():
                    shutil.copy2(datei, alt)
            else:
                dauer = 0.0 if self.leer else filmdauer(self.film)
                daten = {"dauer": dauer, "clips": [] if self.leer else [{"von": 0.0, "bis": dauer, "tempo": 1.0}], "effekte": [], "werte": {}}
            self.dauer = daten["dauer"]
            self.marken = []
            self._umzug(daten)
            for t in self.aufnahmen[0].marken():
                self._marke_roh(t)
            self.sichern()

    def _lies(self, datei):
        """Der gesicherte Stand, None ohne Datei. Ist die neueste Fassung beschädigt oder fehlt sie, gilt die davor; an den Dateien ändert sich hier nichts."""
        def lies(d):
            try:
                daten = json.loads(d.read_text())
            except ValueError:
                return None
            return daten if isinstance(daten, dict) and "fassung" in daten and "dauer" in daten else None
        davor = self.ordner / "projekt.vorige.json"
        if not datei.exists() and not davor.exists():
            return None
        daten = lies(datei) if datei.exists() else None
        if daten is None:
            daten = lies(davor) if davor.exists() else None
            if daten is None:
                raise ValueError(tr("Die Datei ist beschädigt, und einen älteren Stand gibt es nicht. LiFlow hat nichts daran geändert."))
            self.geholt, self._beschaedigt = davor.stat().st_mtime, True
        return daten

    # ---- Neu und leer ----
    @classmethod
    def neu(cls, ordner, breite=1920, hoehe=1080):
        """Leeres Projekt anlegen."""
        ordner = Path(ordner)
        ordner.mkdir(parents=True)
        (ordner / "aufnahme.json").write_text(json.dumps({
            "leer": True, "name": ordner.name, "basis": 0, "breite": breite, "hoehe": hoehe, "kamera": False, "ton": False, "mikrofon": False,
            "beginn": time.time()}))
        return cls(ordner)

    @property
    def leer(self):
        """Ohne erste Aufnahme angelegt; das bleibt so, auch wenn inzwischen etwas darin ist."""
        return bool(self.info.get("leer"))

    def unberuehrt(self):
        """Leer angelegt und nie benutzt: kein Clip, keine Marke, nichts verstellt oder umbenannt und keine Datei dazugekommen."""
        return self.leer and not self.benannt and not (self.clips or self.effekte or self.marken) and self.werte == STANDARD and self.ordner.name == self.info.get("name") and \
            all(d.is_dir() or d.name in ("aufnahme.json", *SCHNITT) for d in self.ordner.rglob("*"))

    def entferne_unberuehrtes(self):
        """Löscht nur die selbst angelegten Dateien; ein Ordner, in dem noch etwas liegt, bleibt stehen."""
        if not self.unberuehrt():
            return False
        try:
            for n in ("medien", "weitere"):
                if (self.ordner / n).is_dir():
                    (self.ordner / n).rmdir()
            for n in (*SCHNITT, "aufnahme.json"):
                (self.ordner / n).unlink(missing_ok=True)
            self.ordner.rmdir()
        except OSError:
            return False
        return True

    def _hat_bild(self):
        return any(c["art"] in BILDER for c in self.clips)

    def _grund_roh(self, b, h):
        """Ein leer angelegtes Projekt übernimmt das Format des ersten Videos; sehr kleine werden auf 1080 Punkte vergrößert."""
        if self.leer and not self.werte["leinwand"]:
            m = 1080 / min(b, h) if min(b, h) < 720 else 1
            self.werte["grund"] = [round(b * m / 2) * 2, round(h * m / 2) * 2]

    @property
    def aufnahme_b(self):
        return (self.werte.get("grund") or (self.info["breite"],))[0]

    @property
    def aufnahme_h(self):
        return (self.werte.get("grund") or (0, self.info["hoehe"]))[1]

    # ---- Leinwand: das Format des fertigen Films ----
    @property
    def breite(self):
        return self.werte["leinwand"][2] if self.werte["leinwand"] else self.aufnahme_b

    @property
    def hoehe(self):
        return self.werte["leinwand"][3] if self.werte["leinwand"] else self.aufnahme_h

    def ausschnitt(self):
        return self.werte["leinwand"] or [0, 0, self.aufnahme_b, self.aufnahme_h]

    def format_ausschnitt(self, name):
        """Größter Ausschnitt mit diesem Seitenverhältnis, möglichst um die Mitte des jetzigen."""
        W, H = self.aufnahme_b, self.aufnahme_h
        x, y, b, h = self.ausschnitt()
        nb = min(W // 2, round(H * FORMATE[name] / 2)) * 2          # gerade Maße, wie sie der Export braucht
        nh = min(H // 2, round(nb / FORMATE[name] / 2)) * 2
        return [max(0, min(W - nb, round(x + b / 2 - nb / 2))), max(0, min(H - nh, round(y + h / 2 - nh / 2))), nb, nh]

    def format(self):
        """Name des Formats, "original" oder "frei"."""
        if not self.werte["leinwand"]:
            return "original"
        return next((n for n in FORMATE if self.format_ausschnitt(n)[2:] == self.werte["leinwand"][2:]), "frei")

    def zuschneiden_roh(self, neu):
        """Leinwand auf den Ausschnitt [x, y, b, h] setzen (None = ganze Aufnahme). Alles behält Ort und Größe in Punkten."""
        ax, ay, B, H = self.ausschnitt()
        self.werte["leinwand"] = None if neu in (None, [0, 0, self.aufnahme_b, self.aufnahme_h]) else list(neu)
        nx, ny, NB, NH = self.ausschnitt()
        for c in self.clips:
            if c["art"] not in BILDER:
                continue
            mal = {"b": B / NB, "h": H / NH, "strich": H / NH, "s_weich": H / NH, "s_abstand": H / NH}
            if c["art"] == "text":
                mal["groesse"] = H / NH
            elif c["art"] != "hinweis":
                mal["groesse"] = einpassen(c["seite"], B, H)[0] / einpassen(c["seite"], NB, NH)[0]
            noetig = {"x", "y"} | ({"b", "h", "strich"} if c["art"] == "hinweis" else {"groesse"}) | \
                ({"s_weich", "s_abstand"} if c.get("schatten") else set())
            for n in noetig:
                c.setdefault(n, vorgabe(c, n))
            bewegung.rechne_um(c, "x", lambda v: (v * B + ax - nx) / NB)
            bewegung.rechne_um(c, "y", lambda v: (v * H + ay - ny) / NH)
            for n, f in mal.items():
                bewegung.rechne_um(c, n, lambda v, f=f: v * f)

    @property
    def film(self):
        return rettung.film(self.ordner)

    @property
    def name(self):
        return self.ordner.name.removesuffix(".liflow")

    def neue_nr(self):
        self.nr += 1
        return self.nr

    # ---- Fassung 1 (ein fester Film mit Effekten darüber) auf Spuren verteilen ----
    def _umzug(self, daten):
        w = {**STANDARD_1, **daten["werte"]}
        self.werte = {n: w[n] for n in STANDARD}
        alte, musik = daten["effekte"], daten.get("musik", [])
        self.nr = max((e["nr"] for e in alte + musik), default=0)
        self.effekte = [e for e in alte if e["art"] in EFFEKTE]
        self.clips, self.spuren = [], []
        aufnahme = [] if self.leer else [a for a in AUFNAHME if a == "film" or self.info.get(a)]
        for a in aufnahme:
            self.spuren.append({"nr": self.neue_nr()})
        spur = dict(zip(aufnahme, self.spuren))
        t = 0.0
        for alt in daten["clips"]:
            gruppe = self.neue_nr()
            for a in aufnahme:
                c = {"nr": self.neue_nr(), "spur": spur[a]["nr"], "art": a, "ab": t, "von": alt["von"], "bis": alt["bis"],
                     "tempo": alt["tempo"], "gruppe": gruppe, "dauer": self.dauer}
                if a == "film":
                    c.update(x=0.5, y=0.5, groesse=1.0, seite=self.breite / self.hoehe)
                elif a == "kamera":
                    c.update(self._kamera_1(w))
                else:
                    c.update(laut=w[a])
                self.clips.append(c)
            t += self.laenge_von(alt)
        oben = []                                           # von hinten nach vorn: Medien, Kamera, Texte
        for art in ("medium", "text"):
            stuecke = [s for e in alte if e["art"] == art for s in self._stuecke_1(e)]
            oben += self._verteile(stuecke)
            if art == "medium" and "kamera" in spur:
                self.spuren.remove(spur["kamera"])
                oben.append(spur["kamera"])
        self.spuren = oben[::-1] + self.spuren
        unten = [{**{k: v for k, v in m.items() if k not in ("start", "laenge", "typ")}, "von": m["start"], "bis": m["start"] + m["laenge"],
                  "tempo": 1.0} for m in musik]
        self.spuren += self._verteile(unten)

    def _kamera_1(self, w, film=None):
        b, h = kameramasse(film or self.film)
        seite, rund = b / h, w["kamera_rund"]
        hoch = w["kamera_groesse"] * self.hoehe * (1.25 if rund else 1)
        breit = hoch if rund else hoch * seite
        # früher am Rand festgehalten, auch wenn die Mitte weiter draußen gemerkt war
        x = max(0, min(self.breite - breit, w["kamera_x"] * self.breite - breit / 2)) + breit / 2
        y = max(0, min(self.hoehe - hoch, w["kamera_y"] * self.hoehe - hoch / 2)) + hoch / 2
        g = w["kamera_groesse"] * self.hoehe / einpassen(seite, self.breite, self.hoehe)[1]
        return {"x": x / self.breite, "y": y / self.hoehe, "groesse": g, "seite": seite, "rund": rund, "zeigen": w["kamera_zeigen"]}

    def _stuecke_1(self, e):
        """Ein Effekt hing an der Aufnahmezeit und konnte durch Schnitte mehrfach auf der Zeitachse stehen."""
        aus = []
        for f, a, b in self.abschnitte(e["von"], e["bis"]):
            c = {k: v for k, v in e.items() if k not in ("typ", "start", "b")}
            c.update(ab=a, von=0.0, bis=b - a, tempo=1.0)
            blende = min(BLENDE, (e["bis"] - e["von"]) / 2) / f["tempo"]
            c["ein"] = 0.0 if f["von"] > e["von"] + 1e-6 else blende            # mitten im Effekt geschnitten: ohne Blende
            c["aus"] = 0.0 if f["bis"] < e["bis"] - 1e-6 else blende
            if e["art"] == "medium":
                c["art"] = e["typ"]
                c["groesse"] = e["b"] * self.breite / einpassen(e["seite"], self.breite, self.hoehe)[0]
                if e["typ"] == "video":
                    von = e["start"] + f["von"] + (a - f["ab"]) * f["tempo"] - e["von"]
                    c.update(von=von, bis=min(e["dauer"], von + (b - a) * f["tempo"]), tempo=f["tempo"])
                    if c["bis"] - c["von"] < 0.02:
                        continue
            davor = aus[-1] if aus else None
            if davor and abs(self.ende(davor) - a) < 1e-6 and c["art"] in ENDLOS:
                davor["aus"] = c["aus"]
                davor["bis"] += c["bis"]                    # ein Schnitt mitten im Text teilt ihn nicht
            else:
                c["nr"] = self.neue_nr() if aus else e["nr"]
                aus.append(c)
        return aus

    def _verteile(self, stuecke):
        """Clips auf neue Spuren legen, ohne Überlappung; später Angelegtes liegt weiter vorn. Spuren von hinten nach vorn."""
        spuren, belegt = [], []
        for c in stuecke:
            i = max((n + 1 for n, liste in enumerate(belegt) if any(self.trifft(c, d) for d in liste)), default=0)
            if i == len(spuren):
                spuren.append({"nr": self.neue_nr()})
                belegt.append([])
            belegt[i].append(c)
            c["spur"] = spuren[i]["nr"]
            self.clips.append(c)
        return spuren

    # ---- Sichern, Widerrufen ----
    def stand(self):
        return copy.deepcopy({"spuren": self.spuren, "clips": self.clips, "effekte": self.effekte, "werte": self.werte, **({"marken": self.marken} if self.marken else {})})

    def _setze(self, s):
        self.spuren, self.clips, self.effekte, self.werte = s["spuren"], s["clips"], s["effekte"], {**STANDARD, **s["werte"]}
        self.marken = s.get("marken", [])

    def merken(self):
        """Vor jeder Änderung aufrufen."""
        self.zurueck.append(self.stand())
        del self.zurueck[:-200]
        self.vor.clear()

    def _tausche(self, aus, nach):
        if not aus:
            return False
        nach.append(self.stand())
        self._setze(aus.pop())
        self.sichern()
        return True

    def widerrufen(self):
        return self._tausche(self.zurueck, self.vor)

    def wiederholen(self):
        return self._tausche(self.vor, self.zurueck)

    def daten(self):
        return {"fassung": FASSUNG, "dauer": self.dauer, **({"benannt": True} if self.benannt else {}), **self.stand()}

    def sichern(self, streng=False):
        """Schreibt nur, was sich geändert hat: Das Datum der Datei ist die letzte Bearbeitung. Scheitert es, steht der Grund in
        „ungesichert“, und der Schnitt bleibt im Speicher; streng: dann auch als OSError."""
        warum = fehler = None
        try:
            self._schreibe()
        except OSError as e:
            warum, fehler = "voll" if e.errno in (errno.ENOSPC, errno.EDQUOT) else "anders" if self.ordner.is_dir() else "ordner", e
        if warum != self.ungesichert:
            self.ungesichert = warum
            if self.bei_sichern:
                self.bei_sichern()
        if fehler and streng:
            raise fehler
        return not fehler

    def _schreibe(self):
        datei, text = self.ordner / "projekt.json", json.dumps(self.daten(), ensure_ascii=False, indent=1)
        try:
            if datei.read_text() == text:
                return
        except (OSError, ValueError):
            pass
        neu, davor = self.ordner / "projekt.json.neu", self.ordner / "projekt.vorige.json"
        try:
            with open(neu, "w") as f:
                f.write(text)
                f.flush()
                os.fsync(f.fileno())                            # wirklich auf dem Speicher, bevor sie die alte ersetzt
        except OSError:
            neu.unlink(missing_ok=True)
            raise
        if self._beschaedigt:                                   # bleibt daneben liegen, und die gute Fassung davor bleibt es auch
            n = int(time.time() * 1000)
            while (ziel := self.ordner / f"projekt.beschaedigt-{n}.json").exists():
                n += 1
            if datei.exists():
                self._zweite(datei, ziel)                       # nicht umbenennen: bis zum letzten Schritt liegt immer eine projekt.json da
        elif datei.exists():
            zweite = self.ordner / "projekt.vorige.json.neu"
            zweite.unlink(missing_ok=True)
            self._zweite(datei, zweite)
            zweite.replace(davor)
        neu.replace(datei)
        self._beschaedigt = False

    @staticmethod
    def _zweite(datei, ziel):
        try:
            os.link(datei, ziel)
        except OSError:                                         # USB-Sticks kennen keine Verknüpfungen
            shutil.copy2(datei, ziel)

    def umgezogen(self, ordner):
        """Das Projekt liegt jetzt dort."""
        self.ordner = Path(ordner)
        for n, a in self.aufnahmen.items():
            a.ordner = self.ordner / "weitere" / str(n) if n else self.ordner
            a.film = rettung.film(a.ordner)

    # ---- Zeitachse ----
    @staticmethod
    def laenge_von(c):
        return (c["bis"] - c["von"]) / c["tempo"]

    def ende(self, c):
        return c["ab"] + self.laenge_von(c)

    def trifft(self, a, b):
        return a["ab"] < self.ende(b) - 1e-6 and b["ab"] < self.ende(a) - 1e-6

    def dateizeit(self, c, t):
        """Wie quellzeit, aber ab dem Anfang der Datei."""
        return self.quellzeit(c, t) % WEIT

    @staticmethod
    def quellzeit(c, t):
        """Stelle in der Quelle des Clips zur Zeit t der Zeitachse."""
        if "still" in c:
            return c["still"]
        if c.get("rueck"):
            return max(c["von"], c["bis"] - 0.001 - (t - c["ab"]) * c["tempo"])
        return min(c["von"] + (t - c["ab"]) * c["tempo"], c["bis"] - 0.001)

    def zeit_in(self, e, t):
        """Zeit, in der die Keyframes eines Clips oder Effekts zählen, zur Stelle t der Zeitachse; None, wenn ein Effekt dort nicht liegt."""
        return e["von"] + (t - e["ab"]) * e["tempo"] if "spur" in e else self.film_bei(t)[1]

    def zur_zeit(self, e, t):
        """Clip oder Effekt mit den Werten, die er an der Stelle t der Zeitachse hat."""
        if "kf" not in e or (q := self.zeit_in(e, t)) is None:
            return e
        return bewegung.aktuell(e, q)

    def liegt_an(self, e, t):
        """Ist der Clip oder Effekt an dieser Stelle der Zeitachse? Sein Ende zählt mit."""
        q = self.zeit_in(e, t)
        return q is not None and e["von"] - 1e-6 <= q <= e["bis"] + 1e-6

    def schreibstelle(self, e, t):
        """Wo ein Keyframe landet, der an der Stelle t gesetzt wird; außerhalb am nächsten Ende."""
        q = self.zeit_in(e, t)
        return e["von"] if q is None else max(e["von"], min(e["bis"], q))

    def schreibe(self, e, name, v, t):
        """Wert ändern. Hat der Clip oder Effekt Keyframes, betrifft das den an der Stelle t, sonst alles von Anfang bis Ende."""
        if self.bewegt(e, name):
            self.halte(e, auch=(name,))
            bewegung.setze(e, name, self.schreibstelle(e, t), v)
            self.halte(e)
        else:
            e[name] = v
            if e.get("untertitel") and name not in EIGENES:
                for c in self.clips:
                    if c.get("untertitel") and not c.get("fest"):
                        c[name] = v

    def bewegt(self, e, name):
        """Gehört eine Änderung dieses Werts in einen Keyframe?"""
        return "kf" in e and (name in e["kf"] or name in self.beweglich(e))

    def halte(self, e, *stellen, auch=()):
        """Jeder Keyframe hält alle beweglichen Werte fest: Was an den vorhandenen und den genannten Stellen fehlt, kommt mit dem Stand
        dazu, der dort gilt. Am Bild ändert das nichts. Eine Hintergrundfarbe, die sich nach der Schrift richtet, bleibt frei, außer in auch."""
        namen = [n for n in bewegung.BEWEGLICH if n in self.beweglich(e)]
        for q in (*bewegung.zeiten(e), *stellen):
            for n in namen:
                w = wert(e, n) if "spur" in e else e[n]
                if w is None and n in auch:
                    w = kontrast(bewegung.aktuell(e, q)["farbe"])
                if w is not None or n in e.get("kf", {}):
                    bewegung.halte(e, n, q, w)

    def stellen(self, e, q):
        """Wo eine Zeit des Clips oder Effekts auf der Zeitachse liegt; ein Effekt kann mehrfach vorkommen."""
        if not e["von"] - 1e-6 <= q <= e["bis"] + 1e-6:
            return []
        if "spur" in e:
            return [e["ab"] + (q - e["von"]) / e["tempo"]]
        return [c["ab"] + (c["bis"] - q if c.get("rueck") else q - c["von"]) / c["tempo"] for c in self.clips
                if c["art"] == "film" and "still" not in c and c["von"] <= q <= c["bis"]]

    @staticmethod
    def beweglich(e):
        """Namen der Werte, die Keyframes haben können."""
        art = e["art"]
        if "spur" not in e:
            return set(EFFEKTE[art]) - {"fuer"}
        namen = {"x", "y", "dreh", "deckkraft"} if art in BILDER else set()
        if art == "text":
            namen |= {"groesse", "farbe", "zweite", "grundfarbe", "grunddeck", "linienfarbe"}
        elif art == "hinweis":
            namen |= {"b", "h", "strich", "farbe", "ecken"}
        elif art in BILDER:
            namen |= {"groesse", "zl", "zr", "zo", "zu", "ecken", "s_deck", "s_weich", "s_abstand", "saettigung", "helligkeit", "kontrast", "unscharf"}
        return namen | ({"laut"} if art in ("ton", "mikrofon", "video", "musik") else set())

    def effekte_bei(self, q):
        """Alle Effekte mit ihren Werten zur Aufnahmezeit q."""
        return [bewegung.aktuell(e, q) for e in self.effekte] if any("kf" in e for e in self.effekte) else self.effekte

    @property
    def laenge(self):
        """Bis zum Ende des letzten Clips; Musik verlängert den Film nicht, außer es gibt sonst nichts."""
        return max((self.ende(c) for c in self.clips if c["art"] != "musik"), default=0) or \
            max((self.ende(c) for c in self.clips), default=0.0)

    def clip(self, nr):
        return next((c for c in self.clips if c["nr"] == nr), None)

    def effekt(self, nr):
        return next((e for e in self.effekte if e["nr"] == nr), None)

    @staticmethod
    def spurhoehe(s):
        return s.get("hoehe", SPURHOEHE)

    def stumm(self, c):
        return any(s["nr"] == c["spur"] and s.get("stumm") for s in self.spuren)

    def ausgeblendet(self, c):
        return any(s["nr"] == c["spur"] and s.get("aus") for s in self.spuren)

    def rang(self, c):
        """Nummer der Spur von oben."""
        return next(i for i, s in enumerate(self.spuren) if s["nr"] == c["spur"])

    def gestapelt(self, clips=None):
        """Clips von hinten nach vorn. Auf derselben Spur liegt der später beginnende vorn."""
        platz = {s["nr"]: i for i, s in enumerate(self.spuren)}
        return sorted(self.clips if clips is None else clips, key=lambda c: (-platz[c["spur"]], c["ab"]))

    def sichtbare(self, t):
        """Was zur Zeit t im Bild ist, von hinten nach vorn."""
        return self.gestapelt([c for c in self.clips if c["art"] in BILDER and c.get("zeigen", True) and c["ab"] <= t + 1e-9 and
                               t < self.ende(c) - 1e-9 and not self.ausgeblendet(c)])

    def film_bei(self, t):
        """(vorderster Filmclip, Aufnahmezeit) an dieser Stelle oder (None, None)."""
        for c in reversed(self.sichtbare(t)):
            if c["art"] == "film":
                return c, self.quellzeit(c, t)
        return None, None

    def abschnitte(self, von, bis):
        """Wo ein Stück Aufnahmezeit auf der Zeitachse liegt: [(Filmclip, anfang, ende)]."""
        aus = []
        for c in sorted((c for c in self.clips if c["art"] == "film"), key=lambda c: c["ab"]):
            if "still" in c:
                if von <= c["still"] < bis:
                    aus.append((c, c["ab"], self.ende(c)))
                continue
            a, b = max(von, c["von"]), min(bis, c["bis"])
            if b > a:
                x, y = (c["bis"] - b, c["bis"] - a) if c.get("rueck") else (a - c["von"], b - c["von"])
                aus.append((c, c["ab"] + x / c["tempo"], c["ab"] + y / c["tempo"]))
        return aus

    # ---- Quellenhinweis ----
    def quellen(self):
        """Angaben der benutzten Medien, deren Lizenz eine Nennung verlangt."""
        return list(dict.fromkeys(c["quelle"] for c in self.clips if c.get("quelle")))

    @property
    def abspann(self):
        n = len(self.quellen()) if einstellungen.WERTE["quellenhinweis"] else 0
        return min(15.0, 3.5 + 0.5 * n) if n else 0.0

    @property
    def gesamt(self):
        """Filmlänge mit Abspann."""
        return self.laenge + self.abspann

    # ---- Verbundene Clips ----
    def verbunden(self, c):
        """Der Clip und alle, die mit ihm verbunden sind."""
        return [d for d in self.clips if d is c or (c.get("gruppe") and d.get("gruppe") == c["gruppe"])]

    def loesen(self, c):
        """Nur diesen Clip aus der Verbindung nehmen."""
        self.merken()
        rest = [d for d in self.verbunden(c) if d is not c]
        c["gruppe"] = None
        if len(rest) == 1:
            rest[0]["gruppe"] = None
        self.sichern()

    def partner(self, c):
        """Womit sich ein loser Clip der Aufnahme verbinden lässt: der Clip der Aufnahme, der ihn am längsten überdeckt."""
        if c.get("gruppe") or c["art"] not in AUFNAHME:
            return None
        arten = ("film",) if c["art"] != "film" else AUFNAHME[1:]
        k = [d for d in self.clips if d["art"] in arten and self.trifft(c, d) and
             not any(e["art"] == c["art"] for e in self.verbunden(d))]
        return max(k, key=lambda d: min(self.ende(c), self.ende(d)) - max(c["ab"], d["ab"]), default=None)

    def verbinden(self, c):
        d = self.partner(c)
        if d:
            self.merken()
            d["gruppe"] = c["gruppe"] = d.get("gruppe") or self.neue_nr()
            self.sichern()

    # ---- Schneiden (merken und sichern übernimmt der Aufrufer, wo „roh“ steht) ----
    def verschieben_roh(self, alte, d):
        """Clips um d Sekunden gegenüber ihrem gemerkten Stand {nr: Clip} verschieben, nie vor den Anfang."""
        d = max(d, -min(a["ab"] for a in alte.values()))
        for nr, a in alte.items():
            self.clip(nr)["ab"] = a["ab"] + d

    def kuerzen_roh(self, alte, d, links):
        """Anfang oder Ende um d Sekunden gegenüber dem gemerkten Stand versetzen; die Quellen begrenzen gemeinsam."""
        for a in alte.values():
            n, je = self.laenge_von(a) - MIN_CLIP, a["tempo"]
            davor, danach = (a["von"] % WEIT / je, (a["dauer"] - a["bis"]) / je) if not endlos(a) else (math.inf, math.inf)
            if a.get("rueck"):
                davor, danach = danach, davor
            d = max(min(d, n), -a["ab"], -davor) if links else min(max(d, -n), danach)
        for nr, a in alte.items():
            c = self.clip(nr)
            self.zeitraum_roh(c, a, a["ab"] + (d if links else 0), self.ende(a) + (0 if links else d))

    @staticmethod
    def zeitraum_roh(c, alt, t0, t1):
        """Clip c soll von t0 bis t1 reichen. Bild, Ton und Bewegung bleiben dabei, wo sie im gemerkten Stand alt auf der Zeitachse lagen."""
        je, laenge = alt["tempo"], (alt["bis"] - alt["von"]) / alt["tempo"]
        vorn, hinten = (t0 - alt["ab"]) * je, (t1 - alt["ab"] - laenge) * je
        if endlos(alt):                                     # zählt immer ab seinem Anfang
            von, bis = 0.0, alt["bis"] - alt["von"] - vorn + hinten
        elif alt.get("rueck"):
            von, bis = alt["von"] - hinten, alt["bis"] - vorn
        else:
            von, bis = alt["von"] + vorn, alt["bis"] + hinten
        c["ab"], c["von"], c["bis"] = t0, von, bis
        if "kf" in alt:
            d = von - alt["von"] - vorn
            c["kf"] = bewegung.verschoben(alt, d) if abs(d) > 1e-9 else alt["kf"]

    def kante(self, c, links):
        """Clips, die beim Kürzen mitgehen: verbundene mit derselben Kante."""
        def ort(d):
            return d["ab"] if links else self.ende(d)
        return [d for d in self.verbunden(c) if abs(ort(d) - ort(c)) < 1e-3]

    def neue_spur_roh(self, i):
        s = {"nr": self.neue_nr()}
        self.spuren.insert(i, s)
        return s["nr"]

    def aufraeumen_roh(self):
        """Leere Spuren verschwinden."""
        belegt = {c["spur"] for c in self.clips}
        self.spuren = [s for s in self.spuren if s["nr"] in belegt]

    def teilbar(self, c, t):
        return c["ab"] + MIN_CLIP <= t <= self.ende(c) - MIN_CLIP

    def _stueck(self, d, t0, t1):
        """Kopie des Clips, die nur von t0 bis t1 reicht; an einem Schnitt blendet nichts."""
        n = dict(d)
        self.zeitraum_roh(n, d, t0, t1)
        for seite, geschnitten in (("ein", t0 > d["ab"] + 1e-9), ("aus", t1 < self.ende(d) - 1e-9)):
            if geschnitten:
                n.pop(seite + "_art", None)
                n.pop(f"tb_{seite}", None)
                if d["art"] in BILDER:
                    n[seite] = 0.0
                else:
                    n.pop(seite, None)
        return n

    def teilen(self, c, t):
        """Clip und Verbundenes an der Stelle t teilen → rechter Teil von c oder None."""
        if not self.teilbar(c, t):
            return None
        self.merken()
        gruppe, aus = self.neue_nr() if c.get("gruppe") else None, None
        for d in self.verbunden(c):
            if self.teilbar(d, t):
                n = {**self._stueck(d, t, self.ende(d)), "nr": self.neue_nr(), "gruppe": gruppe}
                d.update(self._stueck(d, d["ab"], t))
                self.clips.append(n)
                aus = n if d is c else aus
            elif d["ab"] >= t:                              # liegt ganz rechts vom Schnitt
                d["gruppe"] = gruppe
        self.sichern()
        return aus

    def bereich_loeschen(self, a, b, luecke=False):
        """Alles zwischen a und b auf allen Spuren entfernen; der Rest rückt nach, außer es soll eine Lücke bleiben."""
        links, rechts = [], []
        for d in self.clips:
            if d.get("fest"):
                links.append(d)
                continue
            ende = self.ende(d)
            davor, danach = min(ende, a) - d["ab"], ende - max(d["ab"], b)
            if davor >= MIN_CLIP or ende <= a + 1e-6:       # Splitter an den Rändern fallen mit weg
                links.append(self._stueck(d, d["ab"], min(ende, a)))
            if danach >= MIN_CLIP or d["ab"] >= b - 1e-6:
                rechts.append(self._stueck(d, max(d["ab"], b), ende))
        if not links and not rechts and not self.leer:
            return False
        self.merken()
        belegt, gruppen = {d["nr"] for d in links}, {}
        for d in rechts:
            if d["nr"] in belegt:
                d["nr"] = self.neue_nr()
            if d.get("gruppe") and any(x.get("gruppe") == d["gruppe"] for x in links):
                if d["gruppe"] not in gruppen:
                    gruppen[d["gruppe"]] = self.neue_nr()
                d["gruppe"] = gruppen[d["gruppe"]]
            if not luecke:
                d["ab"] -= b - a
        if not luecke:
            self._marken_ruecken(b, a - b)
        self.clips = links + rechts
        self.aufraeumen_roh()
        self.sichern()
        return True

    def mit_verbundenen(self, clips):
        """Diese Clips und alles, was mit ihnen verbunden ist, jeder einmal."""
        return list({d["nr"]: d for c in clips for d in self.verbunden(c)}.values())

    def loeschen(self, clips, luecke=False):
        """Clips mit Verbundenem entfernen. Nach einem Stück Aufnahme rückt der Rest nach, wenn dort sonst kein Film liegt."""
        weg = self.mit_verbundenen(clips if isinstance(clips, list) else [clips])
        if len(weg) == len(self.clips) and not self.leer:
            return False
        self.merken()
        self.clips = [d for d in self.clips if not any(d is w for w in weg)]
        for film in sorted((dict(d) for d in weg if d["art"] == "film" and not luecke), key=lambda d: -d["ab"]):
            for d in self.clips:                            # was der Übergang zum Nachbarn überdeckt, zählt nicht zur Lücke
                if d["spur"] == film["spur"] and self.trifft(film, d):
                    if d["ab"] <= film["ab"]:
                        rest = self.ende(d) - film["ab"]
                        self.zeitraum_roh(film, dict(film), film["ab"] + rest, self.ende(film))
                    elif self.ende(d) >= self.ende(film):
                        self.zeitraum_roh(film, dict(film), film["ab"], d["ab"])
            if self.laenge_von(film) < 1e-3:
                continue
            if not any(d["art"] in ("film", "video") and self.trifft(film, d) for d in self.clips):
                a, b = film["ab"], self.ende(film)
                self.ruecke_roh(b, a - b)
        self.aufraeumen_roh()
        self.sichern()
        return True

    # ---- Übergänge ----
    def davor(self, c, luft=1e-6):
        """Clip derselben Spur, der in den Anfang von c hineinreicht; mit luft auch einer, der dort nur anstößt."""
        return next((d for d in self.clips if d is not c and d["spur"] == c["spur"] and d["nr"] != c["nr"] and d["ab"] < c["ab"] and
                     c["ab"] - (luft if luft > 1e-3 else -luft) <= self.ende(d) < self.ende(c)), None)

    def danach(self, c, luft=1e-6):
        ende = self.ende(c)
        return next((d for d in self.clips if d["nr"] != c["nr"] and d["spur"] == c["spur"] and c["ab"] < d["ab"] and
                     d["ab"] - (luft if luft > 1e-3 else -luft) <= ende < self.ende(d)), None)

    def uebergang(self, c, links):
        """(Art, Dauer, Nachbar) am Anfang oder Ende. Mit Nachbar gilt der Übergang des späteren Clips, so lange sich beide überlappen."""
        d = self.davor(c) if links else self.danach(c)
        spaeter = c if links else d
        if d and "ein_art" in spaeter:
            return spaeter["ein_art"], (self.ende(d) - c["ab"] if links else self.ende(c) - d["ab"]), d
        seite, n = ("ein" if links else "aus"), self.laenge_von(c)
        a, b = blendzeit(c, "ein"), blendzeit(c, "aus")
        dauer = a if links else b
        if a + b > n or seite + "_art" not in c:            # zu kurz für beide
            dauer = min(dauer, n / 2)
        return c.get(seite + "_art", "blende"), dauer, None

    def uebergang_setzen(self, c, links, art, fuer=0.5):
        self.merken()
        gut = self.uebergang_roh(c, links, art, fuer)
        self.sichern()
        return gut

    def uebergang_roh(self, c, links, art, fuer):
        """Übergang am Anfang oder Ende setzen, art None nimmt ihn weg. Stößt ein Clip an, überlappen sich beide danach um diese Dauer;
        der Film wird dabei nicht länger. Verbundener Ton blendet mit. False, wenn dafür Material fehlt und nur c allein blendet."""
        nachbar = (self.davor if links else self.danach)(c, 0.02)
        a, b = (nachbar, c) if links else (c, nachbar)
        gut = True
        if nachbar:
            rechts, linke = self.kante(b, True), self.kante(a, False)
            ist = self.ende(a) - b["ab"]
            soll = 0.0 if art is None else max(0.1, min(fuer, self.laenge_von(a) - MIN_CLIP, self.laenge_von(b) - MIN_CLIP))

            def weiter(clips, d, l):
                self.kuerzen_roh({x["nr"]: dict(x) for x in clips}, d, l)
            weiter(linke, (soll - ist) / 2, False)          # je zur Hälfte, den Rest übernimmt, wer noch Material hat
            weiter(rechts, -(soll - (self.ende(a) - b["ab"])), True)
            weiter(linke, soll - (self.ende(a) - b["ab"]), False)
            gut = art is None or self.ende(a) - b["ab"] > 0.05
            if gut:
                for x in rechts:
                    if art is None:
                        x.pop("ein_art", None)
                    else:
                        x["ein_art"] = art if x["art"] in BILDER else "blende"
                    if x["art"] in BILDER:
                        x["ein"] = 0.0
                for x in linke:
                    x.pop("aus_art", None)
                    if x["art"] in BILDER:
                        x["aus"] = 0.0
        if not nachbar or not gut:
            seite = "ein" if links else "aus"
            for x in self.kante(c, links):
                x.pop(seite + "_art", None)
                x[seite] = 0.0 if art is None else min(fuer, self.laenge_von(x))
                if art is not None:
                    x[seite + "_art"] = art if x["art"] in BILDER else "blende"
        return gut

    def ueberlappt_roh(self, clips):
        """Nach dem Ziehen: Wo sich diese Clips neu mit einem Nachbarn überlappen, wird überblendet."""
        for c in clips:
            for d in (c if self.davor(c) else None, self.danach(c)):
                if d and "ein_art" not in d:
                    d["ein_art"] = "blende"

    # ---- Kopieren ----
    def kopiere(self, clips):
        """Clips samt Verbundenem zum Einfügen vormerken."""
        return copy.deepcopy(self.mit_verbundenen(clips))

    def einfuegen(self, kopien, t):
        """Kopien ab der Stelle t einfügen: auf ihrer Spur, wenn dort Platz ist, sonst auf einer neuen direkt davor → neue Clips."""
        self.merken()
        neu, ab = copy.deepcopy(kopien), min(c["ab"] for c in kopien)
        gruppen = {g: self.neue_nr() for g in {c.get("gruppe") for c in neu} if g}
        for c in neu:
            c.update(nr=self.neue_nr(), ab=c["ab"] - ab + t, gruppe=gruppen.get(c.get("gruppe")))
        for nr in {c["spur"] for c in neu}:
            meine = [c for c in neu if c["spur"] == nr]
            i = next((i for i, s in enumerate(self.spuren) if s["nr"] == nr), None)
            if i is None or any(self.trifft(c, d) for c in meine for d in self.clips if d["spur"] == nr):
                ziel = self.neue_spur_roh(i or 0)
                for c in meine:
                    c["spur"] = ziel
        self.clips += neu
        self.sichern()
        return neu

    def spiegeln(self, c, waagerecht):
        """Den ganzen Clip an seiner Mitte spiegeln, samt Zuschnitt: Es bleibt dasselbe zu sehen."""
        self.merken()
        name, a, b = ("spiegel_h", "zl", "zr") if waagerecht else ("spiegel_v", "zo", "zu")
        c[name] = not wert(c, name)
        kf = dict(c.get("kf", {}))
        for ziel in (c, kf):
            alt = {k: ziel.pop(k) for k in (a, b) if k in ziel}
            ziel.update({b if k == a else a: v for k, v in alt.items()})
        if kf:
            c["kf"] = kf
        self.sichern()

    def uebertragen(self, von, clips):
        """Aussehen, Ton und Bewegung eines Clips übernehmen. Lage und Größe nur zwischen Clips derselben Art."""
        self.merken()
        for c in clips:
            gleich = c["art"] == von["art"]
            namen = self.beweglich(von) & self.beweglich(c)
            if gleich:
                namen |= {"schatten", "rund", "schrift", "ausrichtung", "grund", "linie", "gefuellt", "spiegel_h", "spiegel_v", "gs_farbe", "gs_toleranz", "gs_kante", "gs_saum", *(n for n in VORGABE_ART["text"] if n.startswith("tb_"))}
            elif c["art"] in BILDER and von["art"] in BILDER:
                namen = namen - {"x", "y", "groesse", "b", "h"} | ({"schatten"} if "s_deck" in namen else set())
            kf = {n: v for n, v in c.get("kf", {}).items() if n not in namen}
            for n in namen:
                if n in von:
                    c[n] = von[n]
                else:
                    c.pop(n, None)
                if n in von.get("kf", {}):                  # im selben Abstand vom Anfang des Clips
                    kf[n] = [{**k, "t": c["von"] + (k["t"] - von["von"]) / von["tempo"] * c["tempo"]} for k in von["kf"][n]]
            c.pop("kf", None)
            if kf:
                c["kf"] = kf
        self.sichern()

    def luecken(self):
        """Stellen, an denen nichts liegt außer vielleicht Musik: [(anfang, ende)]."""
        aus, t = [], 0.0
        for a, b in sorted((c["ab"], self.ende(c)) for c in self.clips if c["art"] != "musik"):
            if a - t > 0.02:
                aus.append((t, a))
            t = max(t, b)
        return aus

    def luecken_schliessen(self):
        self.merken()
        for a, b in reversed(self.luecken()):
            self.ruecke_roh(b, a - b)
        self.sichern()

    def tempo_roh(self, c, tempo):
        """Tempo samt Verbundenem ändern; bei der Aufnahme rückt der Rest nach."""
        gruppe = self.verbunden(c)
        film = next((d for d in gruppe if d["art"] == "film"), None)
        ende = film and self.ende(film)
        for d in gruppe:
            d["ab"] = c["ab"] + (d["ab"] - c["ab"]) * d["tempo"] / tempo if d is not c else d["ab"]
        for d in gruppe:
            d["tempo"] = tempo
        if film:
            je = self.laenge_von(film) / (ende - film["ab"])
            innen = {m["nr"]: film["ab"] + (m["t"] - film["ab"]) * je for m in self.marken if film["ab"] < m["t"] < ende}
            self.ruecke_roh(ende, self.ende(film) - ende, gruppe)
            self.marken = sorted(({**m, "t": innen.get(m["nr"], m["t"])} for m in self.marken), key=lambda m: m["t"])

    def ruecke_roh(self, ab, d, ausser=()):
        """Alles, was ab dieser Stelle beginnt, um d Sekunden versetzen; Gesperrtes bleibt stehen."""
        for c in self.clips:
            if c["ab"] >= ab - 1e-3 and not c.get("fest") and not any(c is x for x in ausser):
                c["ab"] = max(0.0, c["ab"] + d)
        self._marken_ruecken(ab, d)

    # ---- Marken ----
    def _marke_roh(self, t, name=""):
        m = {"nr": self.neue_nr(), "t": t, "name": name}
        self.marken = sorted([*self.marken, m], key=lambda m: m["t"])
        return m

    def marke(self, nr):
        return next((m for m in self.marken if m["nr"] == nr), None)

    def marke_bei(self, t, nah=0.02):
        return next((m for m in self.marken if abs(m["t"] - t) <= nah), None)

    def neue_marke(self, t, name=""):
        self.merken()
        m = self._marke_roh(t, name)
        self.sichern()
        return m

    def _marken_ruecken(self, ab, d):
        """Marken ab der Stelle ab mitnehmen; bei einem Schnitt rücken die aus dem Weggefallenen an die Naht."""
        self.marken = sorted(({**m, "t": m["t"] + d if m["t"] >= ab - 1e-3 else min(m["t"], max(0.0, ab + d))} for m in self.marken), key=lambda m: m["t"])

    def kapitel(self, von, bis):
        """[(Anfang, Ende, Name)] der benannten Marken in diesem Stück, ab seinem Anfang gezählt; beginnt immer bei 0."""
        m = [(max(0.0, x["t"] - von), x["name"].strip()) for x in self.marken if x["name"].strip() and von - 1e-6 <= x["t"] < bis - 0.05]
        if m and m[0][0] > 0.05:
            m.insert(0, (0.0, tr("Anfang")))
        return [(t, m[i + 1][0] if i + 1 < len(m) else bis - von, name) for i, (t, name) in enumerate(m)]

    # ---- Weitere Aufnahmen ----
    def aufnahme(self, q):
        """Die Aufnahme, zu der diese Quellzeit gehört. Fehlt ihr Ordner, gilt die erste."""
        n = int(q // WEIT)
        if n not in self.aufnahmen:
            try:
                self.aufnahmen[n] = Aufnahme(self.ordner / "weitere" / str(n), n)
            except (OSError, ValueError, KeyError):
                return self.aufnahmen[0]
        return self.aufnahmen[n]

    def aufnahme_von(self, c):
        return self.aufnahme(c.get("still", c["von"]))

    def neuer_aufnahmeordner(self):
        wo = self.ordner / "weitere"
        return wo / str(max((int(o.name) for o in wo.glob("*") if o.name.isdigit()), default=0) + 1)

    def verwaiste(self):
        """Fertige weitere Aufnahmen, die nie in den Film kamen, weil LiFlow vorher endete."""
        wo = sorted((o for o in (self.ordner / "weitere").glob("*") if o.name.isdigit()), key=lambda o: int(o.name))
        return [o for o in wo if (o / rettung.WARTET).exists() and (o / "aufnahme.json").exists() and rettung.film(o).exists() and not rettung.laeuft(o)]

    def aufnahme_einfuegen(self, ordner, t):
        """Eine fertige weitere Aufnahme an der Stelle t einfügen: Was dort läuft, wird geteilt, alles Spätere rückt nach → Filmclip."""
        a = self.aufnahme(int(Path(ordner).name) * WEIT)
        dauer, t, film = a.dauer, max(0.0, min(t, self.laenge)), self.film_bei(t)[0]
        if not (film and self.teilen(film, t)):
            self.merken()
        if not self._hat_bild():
            self._grund_roh(a.b, a.h)
        self.ruecke_roh(t, dauer)
        neu, gruppe, vorn = [], self.neue_nr(), None
        for art in AUFNAHME:
            if art != "film" and not a.info.get(art):
                continue
            c = {"nr": self.neue_nr(), "art": art, "ab": t, "von": a.ab, "bis": a.ab + dauer, "tempo": 1.0, "gruppe": gruppe, "dauer": a.ab + dauer}
            wie = next((d for d in self.clips if d["art"] == art), None)
            if art == "film":
                c.update(x=0.5, y=0.5, groesse=1.0, seite=a.b / a.h)
            elif art == "kamera":
                c.update(self._kamera_1(STANDARD_1, a.film))
                if wie:                                     # sitzt wie die Kamera, die es schon gibt
                    c.update({n: wie[n] for n in ("x", "y", "groesse", "rund", "zeigen") if n in wie})
            else:
                c["laut"] = wie["laut"] if wie else STANDARD_1[art]
            frei = next((d["spur"] for d in self.clips if d["art"] == art and not any(
                self.trifft(c, x) for x in self.clips if x["spur"] == d["spur"])), None)
            c["spur"] = frei or (self.neue_spur_roh(0) if art == "kamera" else self.freie_spur_roh("musik" if art not in BILDER else "video", t, t + dauer))
            self.clips.append(c)
            neu.append(c)
            vorn = vorn or c
        for x in a.marken():
            self._marke_roh(t + x)
        self.sichern()
        (Path(ordner) / rettung.WARTET).unlink(missing_ok=True)
        return vorn

    # ---- Standbild, rückwärts, Ton abtrennen ----
    def standbild(self, c, t, fuer=2.0):
        """An der Stelle t anhalten: Clip und Verbundenes teilen, dazwischen steht das Bild; alles Spätere rückt nach → Standbild oder None."""
        bilder = [d for d in self.verbunden(c) if d["art"] in ("film", "kamera", "video") and "still" not in d and
                  d["ab"] - 1e-6 <= t <= self.ende(d) + 1e-6]
        if not bilder:
            return None
        neu, gruppe = [], self.neue_nr() if len(bilder) > 1 else None
        for d in bilder:
            s = {**self.zur_zeit(d, t), "nr": self.neue_nr(), "ab": t, "von": 0.0, "bis": fuer, "tempo": 1.0, "gruppe": gruppe,
                 "still": self.quellzeit(d, t), "ein": 0.0, "aus": 0.0}
            if s["art"] == "video":
                s["hat_ton"] = False
            for n in ("kf", "ein_art", "aus_art", "rueck", "fest"):
                s.pop(n, None)
            neu.append(s)
        if not self.teilen(c, t):                           # am Rand gibt es nichts zu teilen
            self.merken()
        self.ruecke_roh(t, fuer)
        self.clips += neu
        self.sichern()
        return next((s for s in neu if s["art"] == c["art"]), neu[0])

    def rueckwaerts_roh(self, c, an):
        for d in self.verbunden(c):
            if not endlos(d):
                if an:
                    d["rueck"] = True
                else:
                    d.pop("rueck", None)

    def ton_abtrennen(self, c):
        """Der Ton eines Videos wird ein eigener Clip auf eigener Spur; er bleibt verbunden, bis man die Verbindung löst."""
        self.merken()
        gruppe = c.get("gruppe") or self.neue_nr()
        n = {k: c[k] for k in ("ab", "von", "bis", "tempo", "dauer", "datei", "titel", "laut", "rueck", "quelle") if k in c}
        n.update(nr=self.neue_nr(), art="musik", gruppe=gruppe, ein=0.0, aus=0.0, aus_art="blende", aus_video=True)
        if liste := c.get("kf", {}).get("laut"):
            n["laut"] = liste[0]["w"]
            if any(k["w"] != n["laut"] for k in liste):     # sonst hielten die Keyframes die Lautstärke nur fest
                n["kf"] = {"laut": liste}
            c["kf"] = {k: v for k, v in c["kf"].items() if k != "laut"}
            if not c["kf"]:
                del c["kf"]
        c.update(hat_ton=False, gruppe=gruppe)
        n["spur"] = self.freie_spur_roh("musik", n["ab"], self.ende(n))
        self.clips.append(n)
        self.sichern()
        return n

    # ---- Hinzufügen ----
    def freie_spur_roh(self, art, ab, ende):
        """Passende Spur für einen neuen Clip: eine mit derselben Art, die dort frei ist, sonst eine neue.
        Texte und Hinweise kommen nach ganz vorn, Bilder und Videos direkt vor den Film, Musik nach unten."""
        probe = {"ab": ab, "von": 0.0, "bis": ende - ab, "tempo": 1.0}
        for i, s in enumerate(self.spuren):
            darauf = [c for c in self.clips if c["spur"] == s["nr"]]
            if s.get("aus") or s.get("stumm"):              # dort wäre der neue Clip nicht zu sehen oder zu hören
                continue
            if darauf and all(c["art"] == art for c in darauf) and not any(self.trifft(probe, c) for c in darauf):
                davor = [c for c in self.clips if self.rang(c) < i and c["art"] in ("film", "video", "bild", "folge") and self.trifft(probe, c)]
                if art == "musik" or not davor:             # nicht hinter etwas, das ihn verdeckt
                    return s["nr"]
        if art == "musik":
            i = len(self.spuren)
        elif art in ("text", "hinweis"):
            i = 0
        else:
            i = min((self.rang(c) for c in self.clips if c["art"] in ("film", "video", "bild", "folge")), default=0)
        return self.neue_spur_roh(i)

    def neuer_clip(self, art, t, fuer, **werte):
        self.merken()
        t = max(0.0, t)
        c = {"nr": self.neue_nr(), "art": art, "ab": t, "von": 0.0, "bis": fuer, "tempo": 1.0, **werte}
        c["spur"] = self.freie_spur_roh(art, t, t + fuer)
        self.clips.append(c)
        self.sichern()
        return c

    def neuer_text(self, t):
        rest = self.laenge - t                              # am Filmende nicht unnötig verlängern
        return self.neuer_clip("text", t, 3.0 if rest < 0.5 else min(3.0, rest), **TEXT)

    # ---- Untertitel ----
    def untertitel(self):
        """[(von, bis, text)] aller sichtbaren Untertitel nach Zeit."""
        aus = {s["nr"] for s in self.spuren if s.get("aus")}
        return sorted((c["ab"], self.ende(c), c["text"]) for c in self.clips if c.get("untertitel") and c["spur"] not in aus and c["text"].strip())

    def _untertitel_roh(self, a, b, text, wie=None):
        """wie: Untertitel, dessen Aussehen und Spur gelten; sonst der erste vorhandene."""
        da = [wie] if wie else [c for c in self.clips if c.get("untertitel")]
        c = {**UNTERTITEL, **({k: v for k, v in da[0].items() if k not in EIGENES} if da else {}), "text": text, "nr": self.neue_nr(), "art": "text",
             "ab": a, "von": 0.0, "bis": b - a, "tempo": 1.0}
        # auf die Spur der anderen; ist es dort belegt, auf eine neue ganz vorn
        c["spur"] = da[0]["spur"] if da and not any(self.trifft(c, d) for d in self.clips if d["spur"] == da[0]["spur"]) else self.neue_spur_roh(0)
        self.clips.append(c)
        return c

    def neuer_untertitel(self, t):
        """3 s ab t oder bis zum nächsten; steht dort schon einer, gleich dahinter. None, wenn kein Platz ist."""
        for a, b, _t in self.untertitel():
            if a - 0.3 < t < b - 1e-6:
                t = b
        t1 = min([t + 3.0, max(self.laenge, t + 1.0)] + [a for a, _b, _t in self.untertitel() if a >= t])
        if t1 - t < 0.2:
            return None
        self.merken()
        c = self._untertitel_roh(t, t1, UNTERTITEL["text"])
        self.sichern()
        return c

    def untertitel_laden(self, liste):
        """Ersetzt alle Untertitel durch diese. Was nach dem Filmende käme, entfällt → Anzahl."""
        ende = max((self.ende(c) for c in self.clips if c["art"] != "musik" and not c.get("untertitel")), default=math.inf if self.leer else 0.0)
        neu = [(a, min(b, ende), t) for a, b, t in liste if a < ende - 0.05]
        if neu:
            self.merken()
            wie = next((c for c in self.clips if c.get("untertitel")), None)
            self.clips = [c for c in self.clips if not c.get("untertitel")]
            for u in neu:
                self._untertitel_roh(*u, wie)
                wie = None
            self.sichern()
        return len(neu)

    def neuer_hinweis(self, t, form, x=0.5, y=0.5):
        """Bei Pfeil und Linie ist (x, y) die Spitze, sonst die Mitte."""
        rest = self.laenge - t
        werte = {"form": form, "x": x, "y": y, "b": 0.2, "h": 0.2 if form not in STRICHE else 0.0}
        if form in STRICHE:                                 # kommt von der Seite, auf der Platz ist
            w = (-45 if y < 0.5 else 45) if x > 0.5 else (-135 if y < 0.5 else 135)
            werte["dreh"] = float(w)
            werte["x"] -= math.cos(math.radians(w)) * 0.1
            werte["y"] -= math.sin(math.radians(w)) * 0.1 * self.breite / self.hoehe
        return self.neuer_clip("hinweis", t, 3.0 if rest < 0.5 else min(3.0, rest), **werte)

    def neue_sprache(self, datei, ab, von, bis, dauer):
        """Eben Eingesprochenes; es gilt als Sprache (Rauschen mindern, Musik leiser)."""
        return self.neuer_clip("musik", ab, bis - von, datei=datei, titel=tr("Kommentar"), sprache=True, laut=1.0, dauer=dauer, ein=0.0, aus=0.0,
                               **{"von": von, "bis": bis})

    def neues_medium(self, t, daten):
        daten = dict(daten)
        art, masse, erstes = daten.pop("typ"), daten.pop("masse", None), self.leer and not self._hat_bild()
        if art == "musik" and erstes:                       # noch kein Bild, an dessen Ende sie aufhören müsste
            return self.neuer_clip(art, t, daten["dauer"], laut=0.5, **daten)
        if art == "musik":
            t = min(t, max(0.0, self.laenge - 0.5))
            return self.neuer_clip(art, t, max(0.2, min(daten["dauer"], self.laenge - t)), laut=0.5, **daten)
        if erstes:                                          # füllt den Film und gibt ihm sein Format
            c = self.neuer_clip(art, t, daten["dauer"] if art == "video" else 5.0, x=0.5, y=0.5, groesse=1.0, laut=1.0, **daten)
            if art == "video" and masse:
                self._grund_roh(*masse)
                self.sichern()
            return c
        b = min(0.5, 0.7 * self.hoehe / self.breite * daten["seite"])
        g = b * self.breite / einpassen(daten["seite"], self.breite, self.hoehe)[0]
        return self.neuer_clip(art, t, daten["dauer"] if art == "video" else 5.0, x=0.5, y=0.5, groesse=g, laut=1.0, **daten)

    def neuer_effekt(self, art, t, **werte):
        c, q = self.film_bei(t)
        if not c:
            return None
        self.merken()
        e = {"nr": self.neue_nr(), "art": art, **EFFEKTE[art], **werte}
        fuer = e.pop("fuer")
        e["von"] = max(q // WEIT * WEIT, min(q, c["bis"] - 0.5))
        e["bis"] = max(e["von"] + 0.2, min(e["von"] + fuer, c["bis"]))
        self.effekte.append(e)
        self.sichern()
        return e

    def effekt_loeschen(self, nr):
        self.merken()
        self.effekte = [e for e in self.effekte if e["nr"] != nr]
        self.sichern()


def _ffprobe(film, spur, was):
    aus = subprocess.run(["ffprobe", "-v", "error", "-select_streams", spur, "-show_entries", f"stream={was}", "-of", "csv=p=0", str(film)],
                         capture_output=True, text=True, check=True).stdout
    return aus.split()[0].strip(",").split(",")


def filmdauer(film):
    dauer = _ffprobe(film, "v:0", "duration")
    return float(dauer[0]) if dauer and dauer[0] != "N/A" else rettung.laenge(film)


def kameramasse(film):
    b, h = _ffprobe(film, "v:1", "width,height")
    return int(b), int(h)
