"""Keyframes: Werte eines Clips oder Effekts über die Zeit.

Sie stehen im Eintrag unter „kf“: {Wertname: [{"t": Zeit, "w": Wert, "k": Kurve bis zum nächsten}, …]}, nach t geordnet. t zählt
in der Quelle (bei Effekten in der Aufnahme), deshalb bleibt eine Bewegung beim Verschieben, Kürzen, Teilen und bei anderem Tempo an
ihrer Stelle im Bild. Die Listen werden nie verändert, sondern immer ersetzt; Kopien eines Clips dürfen sie sich teilen."""
import math
from .i18n import tr

KURVEN = {"linear": tr("Linear"), "start": tr("Beschleunigen"), "ende": tr("Abbremsen"), "sanft": tr("Beschleunigen und abbremsen"), "halten": tr("Halten"),
          "federn": tr("Feder"), "eigen": tr("Benutzerdefiniert")}
GRIFFE = {"linear": (0.0, 0.0, 1.0, 1.0), "start": (0.42, 0.0, 1.0, 1.0), "ende": (0.0, 0.0, 0.58, 1.0), "sanft": (0.42, 0.0, 0.58, 1.0)}
GLEICH = 0.008                              # näher beieinander ist dieselbe Stelle (halbes Bild bei 60 Bildern/s)
# Was sich bewegen lässt, mit den Grenzen, die auch eine federnde oder eigene Kurve nicht überschreitet; None = Farbe
BEWEGLICH = {"x": (-9, 9), "y": (-9, 9), "groesse": (0.005, 50), "dreh": (-36000, 36000), "deckkraft": (0, 1), "zl": (0, 0.98), "zr": (0, 0.98),
             "zo": (0, 0.98), "zu": (0, 0.98), "ecken": (0, 1), "s_deck": (0, 1), "s_weich": (0, 1), "s_abstand": (0, 1),
             "saettigung": (0, 5), "helligkeit": (0, 5), "kontrast": (0, 5), "unscharf": (0, 1), "laut": (0, 4), "b": (0.005, 5), "h": (0, 5), "strich": (0.0005, 1),
             "zweite": (0.05, 5), "grunddeck": (0, 1), "faktor": (1, 20), "radius": (0.01, 2), "dunkel": (0, 1),
             "farbe": None, "grundfarbe": None, "linienfarbe": None}


def bezier(griffe, p):
    """Kurve von (0, 0) nach (1, 1) mit zwei Griffen (x1, y1, x2, y2): Höhe an der Stelle p."""
    x1, y1, x2, y2 = griffe
    a, b = 0.0, 1.0
    for _i in range(24):                    # x wächst mit s, solange die Griffe zwischen 0 und 1 bleiben
        s = (a + b) / 2
        if 3 * (1 - s) ** 2 * s * x1 + 3 * (1 - s) * s * s * x2 + s ** 3 < p:
            a = s
        else:
            b = s
    s = (a + b) / 2
    return 3 * (1 - s) ** 2 * s * y1 + 3 * (1 - s) * s * s * y2 + s ** 3


def kurve(k, p):
    """Fortschritt der Bewegung zum Zeitanteil p (0–1). k: Name oder die vier Zahlen einer eigenen Kurve."""
    if p <= 0:
        return 0.0
    if p >= 1:
        return 1.0
    if k == "linear":
        return p
    if k == "halten":
        return 0.0
    if k == "federn":                       # schwingt über das Ziel hinaus und kommt genau dort zur Ruhe
        return 1 - math.exp(-5 * p) * math.cos(4.5 * math.pi * p) * (1 - p)
    return bezier(GRIFFE[k] if isinstance(k, str) else k, p)


def mische(a, b, p):
    if isinstance(a, str):
        return "#" + "".join(f"{max(0, min(255, round(u + (v - u) * p))):02x}" for u, v in (
            (int(a[i:i + 2], 16), int(b[i:i + 2], 16)) for i in (1, 3, 5)))
    return a + (b - a) * p


def berechne(liste, q, name):
    """Wert zur Zeit q; vor dem ersten und nach dem letzten Keyframe bleibt er stehen."""
    if q <= liste[0]["t"]:
        return liste[0]["w"]
    if q >= liste[-1]["t"]:
        return liste[-1]["w"]
    i = next(i for i, k in enumerate(liste) if k["t"] > q)
    a, b = liste[i - 1], liste[i]
    w = mische(a["w"], b["w"], kurve(a["k"], (q - a["t"]) / (b["t"] - a["t"])))
    g = BEWEGLICH[name]
    return max(g[0], min(g[1], w)) if g else w


def aktuell(e, q):
    """Der Clip oder Effekt mit seinen Werten zur Zeit q. Ohne Keyframes derselbe Eintrag, sonst eine Kopie."""
    kf = e.get("kf")
    return {**e, **{n: berechne(liste, q, n) for n, liste in kf.items()}} if kf else e


def _lege(e, name, liste):
    """Liste eintragen; ohne Keyframes verschwindet sie ganz."""
    kf = {n: v for n, v in e.get("kf", {}).items() if n != name}
    if liste:
        kf[name] = sorted(liste, key=lambda k: k["t"])
    if kf:
        e["kf"] = kf
    else:
        e.pop("kf", None)


def bei(e, name, q):
    """Keyframe des Werts an der Stelle q oder None."""
    return next((k for k in e.get("kf", {}).get(name, ()) if abs(k["t"] - q) < GLEICH), None)


def setze(e, name, q, w, k=None):
    """Keyframe anlegen oder ändern. Ein neuer zwischen zweien übernimmt die Kurve des vorigen, sonst gilt „sanft“."""
    liste, da = e.get("kf", {}).get(name, ()), bei(e, name, q)
    davor = [x for x in liste if x["t"] < q]
    k = k or (da["k"] if da else davor[-1]["k"] if davor else "sanft")
    _lege(e, name, [x for x in liste if x is not da] + [{"t": da["t"] if da else q, "w": w, "k": k}])


def loesche(e, name, q):
    """Keyframe entfernen. Nach dem letzten behält der Wert den Stand, den er dort hatte."""
    da = bei(e, name, q)
    if da:
        _lege(e, name, [x for x in e["kf"][name] if x is not da])
        if name not in e.get("kf", {}):
            e[name] = da["w"]


def verschoben(e, d):
    """Alle Keyframes um d Sekunden versetzt, als neuer Inhalt von „kf“."""
    return {n: [{**k, "t": k["t"] + d} for k in liste] for n, liste in e.get("kf", {}).items()}


def versetze(e, d):
    if "kf" in e:
        e["kf"] = verschoben(e, d)


def rechne_um(e, name, f):
    """Grundwert und Keyframes eines Werts mit f umrechnen, z. B. bei neuem Filmformat."""
    if name in e:
        e[name] = f(e[name])
    if name in e.get("kf", {}):
        _lege(e, name, [{**k, "w": f(k["w"])} for k in e["kf"][name]])


def hoechster(e, name, sonst):
    return max([k["w"] for k in e.get("kf", {}).get(name, ())] or [sonst])


def strecken(liste, name):
    """[(Zeit, Wert)] zum geraden Verbinden, fein genug für jede Kurve."""
    aus = [(liste[0]["t"], liste[0]["w"])]
    for a, b in zip(liste, liste[1:]):
        if a["k"] == "halten":
            aus.append((max(a["t"], b["t"] - 0.001), a["w"]))
        elif a["k"] != "linear":
            n = 48 if a["k"] == "federn" else 24
            aus += [(t, berechne(liste, t, name)) for t in (a["t"] + (b["t"] - a["t"]) * i / n for i in range(1, n))]
        aus.append((b["t"], b["w"]))
    return aus


def zeiten(e, *namen):
    """Stellen aller Keyframes des Eintrags (oder nur der genannten Werte), Gleiches zusammengefasst."""
    aus = []
    for t in sorted(k["t"] for n, liste in e.get("kf", {}).items() if not namen or n in namen for k in liste):
        if not aus or t - aus[-1] >= GLEICH:
            aus.append(t)
    return aus


def an_stelle(k, stellen):
    return any(abs(k["t"] - t) < GLEICH for t in stellen)


def verschiebe(e, alt, stellen, d):
    """Die Keyframes an diesen Stellen gegenüber dem Stand alt um d versetzen; wo sie auf andere treffen, ersetzen sie diese."""
    kf = {}
    for n, liste in alt["kf"].items():
        neu = [{**k, "t": k["t"] + d} for k in liste if an_stelle(k, stellen)]
        orte = [k["t"] for k in neu]
        kf[n] = sorted(neu + [k for k in liste if not an_stelle(k, stellen) and not an_stelle(k, orte)], key=lambda k: k["t"])
    e["kf"] = kf


def kopiere(e, stellen, tempo):
    """{Wertname: [(Sekunden nach dem ersten, Wert, Kurve)]}, gerechnet in Zeit des Films."""
    return {n: [((k["t"] - stellen[0]) / tempo, k["w"], k["k"]) for k in gut] for n, liste in e.get("kf", {}).items()
            if (gut := [k for k in liste if an_stelle(k, stellen)])}


def strecke(e, name, stellen, q):
    """Nummern der Keyframes, deren Kurve gemeint ist: die gewählten, sonst der Abschnitt um q. Die Kurve gilt bis zum nächsten."""
    liste = e.get("kf", {}).get(name, ())
    if len(liste) < 2:
        return []
    aus = [i for i, k in enumerate(liste[:-1]) if an_stelle(k, stellen)]
    return aus if stellen else [max(0, min(len(liste) - 2, sum(k["t"] <= q + GLEICH / 2 for k in liste) - 1))]


def setze_kurve(e, ziele, k):
    """ziele: {Wertname: [Nummern]}"""
    for name, nummern in ziele.items():
        _lege(e, name, [{**x, "k": k} if i in nummern else x for i, x in enumerate(e["kf"][name])])


def beginne(e, name, a, b, w):
    """Bewegung von a nach b anlegen, die mit dem Wert w beginnt und vorerst auch endet; was dazwischen lag, entfällt."""
    _lege(e, name, [k for k in e.get("kf", {}).get(name, ()) if k["t"] < a - GLEICH or k["t"] > b + GLEICH] +
          [{"t": a, "w": w, "k": "sanft"}, {"t": b, "w": w, "k": "sanft"}])


def davor(e, q):
    """{Wertname: Wert vor seiner letzten Bewegung bis zur Stelle q}, nur für Werte, die sich bis dahin bewegt haben."""
    aus = {}
    for n, liste in e.get("kf", {}).items():
        jetzt = berechne(liste, q, n)
        alt = next((k["w"] for k in reversed(liste) if k["t"] < q - GLEICH and k["w"] != jetzt), None)
        if alt is not None:
            aus[n] = alt
    return aus
