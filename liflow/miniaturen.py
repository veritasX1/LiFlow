"""Kleine Bilder für die Zeitachse, im Hintergrund aus der Datei gelesen (nur Schlüsselbilder, das geht schnell)."""
import subprocess
import threading

import cairo
from gi.repository import GLib

HOEHE = 56                          # doppelt so hoch wie gezeichnet, für scharfe Bildschirme
SCHRITT, HOECHSTENS = 0.5, 600      # Sekunden zwischen zwei Bildern, Bilder je Datei


class Miniaturen:
    def __init__(self, neu):
        self.neu = neu              # Aufruf, wenn neue Bilder da sind
        self.fertig = {}            # (Datei, Bildspur) → (Schritt, [Flächen])
        self.prozesse = set()
        self.zu_ende = False

    def bild(self, datei, spur, dauer, t):
        """Fläche zur Quellzeit t oder None, solange noch nichts gelesen ist. dauer = None: Standbild."""
        k = datei, spur
        if k not in self.fertig:
            self.fertig[k] = (max(SCHRITT, (dauer or 0) / HOECHSTENS), [])
            threading.Thread(target=self._lies, args=(datei, spur, dauer, *self.fertig[k]), daemon=True).start()
        schritt, liste = self.fertig[k]
        return liste[max(0, min(int(t / schritt), len(liste) - 1))] if liste else None

    def _lies(self, datei, spur, dauer, schritt, liste):
        masse = subprocess.run(["ffprobe", "-v", "error", "-select_streams", f"v:{spur}", "-show_entries", "stream=width,height", "-of",
                                "csv=p=0", str(datei)], capture_output=True, text=True).stdout.split()
        if not masse:
            return
        b, h = (int(x) for x in masse[0].strip(",").split(",")[:2])
        breite = max(2, round(HOEHE * b / h / 2) * 2)
        nur = ["-skip_frame", "nokey"] if dauer else []
        filt = f"fps=fps=1/{schritt:.5f}:start_time=0:round=up," if dauer else ""
        p = subprocess.Popen(["nice", "ffmpeg", "-v", "quiet", "-nostdin", "-threads", "1", *nur, "-i", str(datei), "-map", f"0:v:{spur}", "-vf",
                              f"{filt}scale={breite}:{HOEHE}:flags=area", *([] if dauer else ["-frames:v", "1"]), "-pix_fmt", "bgra",
                              "-f", "rawvideo", "-"], stdout=subprocess.PIPE)
        self.prozesse.add(p)
        n = breite * HOEHE * 4
        while not self.zu_ende and len(daten := p.stdout.read(n)) == n:
            if not dauer:                                   # Bilder können durchsichtig sein, cairo will das vormultipliziert
                daten = b"".join(bytes((daten[i] * a // 255, daten[i + 1] * a // 255, daten[i + 2] * a // 255, a))
                                 for i in range(0, n, 4) for a in (daten[i + 3],))
            liste.append(cairo.ImageSurface.create_for_data(bytearray(daten), cairo.FORMAT_ARGB32, breite, HOEHE, breite * 4))
            if len(liste) % 20 == 1:
                GLib.idle_add(self._melde)
        p.stdout.close()
        p.wait()
        self.prozesse.discard(p)
        GLib.idle_add(self._melde)

    def _melde(self):
        if not self.zu_ende:
            self.neu()
        return False

    def zu(self):
        self.zu_ende = True
        for p in list(self.prozesse):
            p.kill()
