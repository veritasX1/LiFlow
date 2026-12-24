"""Zeigerspur: Ort, Aussehen und Klicks. Für große Zeiger wird die scharfe Fassung aus dem Zeigerthema gesucht."""
import bisect
import struct
from pathlib import Path

import cairo

FORMATE = {11: "RGBA", 12: "BGRA"}


def _flaeche(daten, b, h):
    return cairo.ImageSurface.create_for_data(bytearray(daten), cairo.FORMAT_ARGB32, b, h, b * 4)


def _xcursor(pfad):
    """[(breite, hoehe, hotx, hoty, bgra)] eines Xcursor-Bilds (nur erstes Einzelbild je Größe)."""
    d = Path(pfad).read_bytes()
    if d[:4] != b"Xcur":
        return []
    aus, gesehen = [], set()
    for i in range(struct.unpack_from("<I", d, 12)[0]):
        typ, groesse, wo = struct.unpack_from("<III", d, 16 + i * 12)
        if typ == 0xFFFD0002 and groesse not in gesehen:
            gesehen.add(groesse)
            b, h, x, y = struct.unpack_from("<IIII", d, wo + 16)
            aus.append((b, h, x, y, d[wo + 36:wo + 36 + b * h * 4]))
    return aus


def _themen():
    try:
        from gi.repository import Gio
        thema = Gio.Settings.new("org.gnome.desktop.interface").get_string("cursor-theme")
    except Exception:
        thema = "Adwaita"
    for name in dict.fromkeys((thema, "Yaru", "Adwaita", "default")):
        for wo in (Path.home() / ".icons", Path.home() / ".local/share/icons", Path("/usr/share/icons")):
            if (wo / name / "cursors").is_dir():
                yield wo / name / "cursors"


def _scharf(b, h, hx, hy, bgra):
    """Sucht dasselbe Zeigerbild im Thema und gibt dessen größte Fassung zurück."""
    for ordner in _themen():
        for pfad in sorted(ordner.iterdir()):
            if pfad.is_symlink() or not pfad.is_file():
                continue
            try:
                bilder = _xcursor(pfad)
            except (OSError, struct.error):
                continue
            for k in bilder:
                if k[0] == b and k[1] == h and len(k[4]) == len(bgra) and \
                        sum(abs(p - q) for p, q in zip(k[4], bgra)) < len(bgra) * 3:
                    g = max(bilder, key=lambda x: x[0])
                    return g if g[0] > b else None
    return None


class Zeiger:
    def __init__(self, ordner, basis, projekt=None):
        self.projekt, self.weitere = projekt, {}            # Aufnahme → ihr Zeiger
        self.zeiten, self.orte = [], []         # Ort: (x, y) oder None = nicht zu sehen
        self.bildzeiten, self.bilder = [], []   # Bild: (Fläche, Maßstab, hotx, hoty) in Bildschirmpunkten
        self.klicks = []                        # (Zeit, Taste)
        ordner = Path(ordner)
        speicher = {}
        datei = ordner / "zeiger.txt"
        for zeile in datei.read_text().splitlines() if datei.exists() else ():
            w = zeile.split()
            try:
                t = (int(w[1]) - basis) / 1e6
                if w[0] == "P":
                    self.zeiten.append(t)
                    self.orte.append((int(w[2]), int(w[3])))
                elif w[0] == "W":
                    self.zeiten.append(t)
                    self.orte.append(None)
                elif w[0] == "B":
                    nr, b, h, hx, hy, form = map(int, w[2:8])
                    roh = (ordner / f"zeiger.txt.{nr}.raw").read_bytes()
                    if FORMATE.get(form) == "RGBA":
                        roh = bytearray(roh)
                        roh[0::4], roh[2::4] = roh[2::4], roh[0::4]
                    roh = bytes(roh)
                    if roh not in speicher:
                        gross = _scharf(b, h, hx, hy, roh)
                        speicher[roh] = (_flaeche(gross[4], gross[0], gross[1]), b / gross[0], gross[2], gross[3]) if gross \
                            else (_flaeche(roh, b, h), 1.0, hx, hy)
                    self.bildzeiten.append(t)
                    self.bilder.append(speicher[roh])
            except (IndexError, ValueError, OSError):
                continue                        # halbe letzte Zeile nach einem Absturz
        datei = ordner / "klicks.txt"
        self.klicks_gesperrt = not datei.exists()           # bei der Aufnahme durfte keine Maus gelesen werden
        for zeile in datei.read_text().splitlines() if datei.exists() else ():
            w = zeile.split()
            if len(w) == 3 and w[2] == "ab":
                self.klicks.append(((int(w[0]) - basis) / 1e6, int(w[1])))
        self.klicks.sort()
        self.klickzeiten = [k[0] for k in self.klicks]

    @classmethod
    def fuer(cls, projekt):
        return cls(projekt.ordner, projekt.info["basis"], projekt)

    def zu(self, t):
        """(Zeiger der Aufnahme, zu der diese Quellzeit gehört, wo deren Zeiten beginnen)"""
        a = self.projekt and self.projekt.aufnahme(t)
        if not a or not a.nr:
            return self, 0.0
        if a.nr not in self.weitere:
            self.weitere[a.nr] = Zeiger(a.ordner, a.info["basis"])
        return self.weitere[a.nr], a.ab

    def ort(self, t):
        z, ab = self.zu(t)
        return z._ort(t - ab)

    def bild(self, t):
        z, ab = self.zu(t)
        return z._bild(t - ab)

    def klick(self, t, dauer=0.45):
        """Letzter Klick, falls sein Ring noch zu sehen ist: (Fortschritt 0–1, Zeit)."""
        z, ab = self.zu(t)
        k = z._klick(t - ab, dauer)
        return k and (k[0], k[1] + ab)

    def _ort(self, t):
        i = bisect.bisect_right(self.zeiten, t) - 1
        if i < 0:
            return self.orte[0] if self.orte else None
        a = self.orte[i]
        if a and i + 1 < len(self.orte) and self.orte[i + 1]:
            dt = self.zeiten[i + 1] - self.zeiten[i]
            if 0 < dt < 0.05:                   # zwischen zwei Meldungen weich weiter
                p, b = (t - self.zeiten[i]) / dt, self.orte[i + 1]
                return a[0] + (b[0] - a[0]) * p, a[1] + (b[1] - a[1]) * p
        return a

    def _bild(self, t):
        i = max(0, bisect.bisect_right(self.bildzeiten, t) - 1)
        return self.bilder[i] if self.bilder else None

    def _klick(self, t, dauer):
        i = bisect.bisect_right(self.klickzeiten, t) - 1
        if i >= 0 and t - self.klickzeiten[i] < dauer:
            return (t - self.klickzeiten[i]) / dauer, self.klickzeiten[i]
        return None
