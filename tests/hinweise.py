"""Jeder Hinweis ist bis zum Ende zu lesen, auch schmal, mit großer Schrift und mit „&“ im Namen (Karte 7d2a5830).
Braucht ein Fenster, deshalb nur in einer eigenen, unsichtbaren Sitzung starten: python3 tests/hinweise.py"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk  # noqa: E402

try:
    from liflow.hinweis import neuer_hinweis
except ImportError:          # Gegenprobe am alten Stand
    def neuer_hinweis(text, timeout=5, _knopf=None):
        return Adw.Toast(title=text, timeout=timeout)

TEXTE = ("Gesichert", "„Müller & Söhne <Entwurf>“ ist jetzt an seinem Platz und lässt sich von dort wieder öffnen.",
         "L’enregistrement n’est pas encore terminé. Attendez que le fichier soit en place, puis réessayez.")


def warte(sekunden):
    ende = GLib.get_monotonic_time() + sekunden * 1_000_000
    while GLib.get_monotonic_time() < ende:
        GLib.MainContext.default().iteration(False)
        GLib.usleep(2000)


def alle(w):
    kind = w.get_first_child()
    while kind:
        yield kind
        yield from alle(kind)
        kind = kind.get_next_sibling()


def befund(text, breite, knopf):
    """None, wenn der Hinweis ganz zu lesen ist, sonst was fehlt."""
    flaeche = Adw.ToastOverlay(child=Gtk.Box())
    fenster = Gtk.Window(child=flaeche, default_width=breite, default_height=300)
    fenster.present()
    warte(.3)
    flaeche.add_toast(neuer_hinweis(text, 5, knopf))
    warte(.8)          # er fährt erst herein
    schild = next((w for w in alle(flaeche) if isinstance(w, Gtk.Label) and w.get_text() == text), None)
    if schild is None:
        fenster.destroy()
        return "Text fehlt"

    def zu_lesen():
        _ok, r = schild.compute_bounds(flaeche)
        satz = schild.get_layout()
        return (not satz.is_ellipsized() and satz.get_pixel_size()[1] <= schild.get_height() + 1 and r.get_x() >= 0
                and r.get_x() + r.get_width() <= flaeche.get_width() + 1 and r.get_y() + r.get_height() <= flaeche.get_height())

    for _mal in range(22):          # das erste Fenster braucht länger; nach drei Sekunden zählt es als abgeschnitten
        if ganz := zu_lesen():
            break
        warte(.1)
    fenster.destroy()
    return None if ganz else "abgeschnitten"



def zu_hoch(text, breite, knopf):
    """Passt der Text in eine Zeile, ist der Hinweis genau so hoch wie ein gewöhnlicher Adw.Toast (Karte 8359f5da)."""
    gewoehnlich = Adw.Toast(title=GLib.markup_escape_text(text), timeout=5)
    if knopf:
        gewoehnlich.set_button_label(knopf)
    hoehen = []
    for hinweis in (gewoehnlich, neuer_hinweis(text, 5, knopf)):
        flaeche = Adw.ToastOverlay(child=Gtk.Box())
        fenster = Gtk.Window(child=flaeche, default_width=breite, default_height=300)
        fenster.present()
        warte(.3)
        flaeche.add_toast(hinweis)
        warte(.5)
        schild = next(w for w in alle(flaeche) if isinstance(w, Gtk.Label) and w.get_text() == text)
        hoehen.append(next(w for w in alle(flaeche) if w.get_css_name() == "toast").get_height())
        einzeilig = not schild.get_layout().is_ellipsized()
        fenster.destroy()
        if hinweis is gewoehnlich and not einzeilig:
            return None          # der gewöhnliche schneidet ihn ab, unserer bricht um und darf höher sein
    return f"{hoehen[1]} statt {hoehen[0]} hoch" if hoehen[1] > hoehen[0] else None


Adw.init()
fehler = []
for gross in (1, 1.5):
    Gtk.Settings.get_default().set_property("gtk-xft-dpi", int(96 * 1024 * gross))
    for breite in (900, 600, 400):
        for text in TEXTE:
            for knopf in (None, "Rückgängig"):
                if was := befund(text, breite, knopf) or zu_hoch(text, breite, knopf):
                    fehler.append((breite, gross, knopf, text[:30], was))
print(*fehler, sep="\n")
print("bestanden" if not fehler else f"NICHT bestanden: {len(fehler)} von 36", flush=True)
os._exit(1 if fehler else 0)
