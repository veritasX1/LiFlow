"""Einstellungen → „Bestandteile“: Die Seite ist wirklich offen, nennt alle Pakete, kürzt nichts ab, und jede Zeile öffnet den Lizenztext ihres
Pakets – in allen drei Sprachen (Karten 8ff46832, 5432daea). Braucht ein Fenster, deshalb nur in einer eigenen, unsichtbaren Sitzung starten:
python3 tests/teile.py [ordner für Bilder]"""
import os
import subprocess
import sys
from pathlib import Path
from unittest import mock

if "LIFLOW_SPRACHE" not in os.environ:          # die Sprache steht ab dem ersten Import fest
    rot = [s for s in ("de", "en", "fr") if subprocess.run([sys.executable, __file__, *sys.argv[1:]], env={**os.environ, "LIFLOW_SPRACHE": s}).returncode]
    print(f"NICHT bestanden: {', '.join(rot)}" if rot else "bestanden", flush=True)
    sys.exit(bool(rot))

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Graphene, Gtk  # noqa: E402

from liflow import bestandteile  # noqa: E402
from liflow.i18n import SPRACHE, tr  # noqa: E402
from liflow.medienfenster import Einstellungen  # noqa: E402


def warte(fertig, sekunden):
    ende = GLib.get_monotonic_time() + sekunden * 1_000_000
    while not fertig() and GLib.get_monotonic_time() < ende:
        GLib.MainContext.default().iteration(False)
        GLib.usleep(2000)
    return fertig()


def alle(w):
    yield w
    kind = w.get_first_child()
    while kind:
        yield from alle(kind)
        kind = kind.get_next_sibling()


def foto(fenster, name):
    if len(sys.argv) > 1:
        b, h, s = fenster.get_width(), fenster.get_height(), Gtk.Snapshot()
        Gtk.WidgetPaintable.new(fenster).snapshot(s, b, h)
        if knoten := s.to_node():
            fenster.get_renderer().render_texture(knoten, Graphene.Rect().init(0, 0, b, h)).save_to_png(f"{sys.argv[1]}/teile-{SPRACHE}-{name}.png")


Adw.init()
assert SPRACHE == os.environ["LIFLOW_SPRACHE"], SPRACHE
pakete = [p for _n, _z, liste in bestandteile.liste() for p in liste]
fenster = Adw.Window(default_width=1000, default_height=880)
fenster.present()
d = Einstellungen()
d.present(fenster)
assert warte(d.get_mapped, 15)
d.teile.emit("activated")
zeilen = lambda: [z for z in alle(d) if isinstance(z, Adw.ActionRow) and z.get_title() in pakete and z.get_mapped()]
warte(lambda: len(zeilen()) == len(pakete), 10)
assert [z.get_title() for z in zeilen()] == pakete, f"Seite nicht offen oder unvollständig: {len(zeilen())} von {len(pakete)}"
warte(lambda: False, 1)          # sie fährt erst herein
schilder = [s for s in alle(d) if isinstance(s, Gtk.Label) and s.get_mapped()]
assert tr("Bestandteile") in [s.get_text() for s in schilder]
assert not (kurz := [s.get_text() for s in schilder if s.get_layout().is_ellipsized()]), kurz
geoeffnet = []
with mock.patch.object(Gtk.FileLauncher, "new", lambda datei: mock.Mock(launch=lambda *_a: geoeffnet.append(datei.get_path()))):
    for z in zeilen():
        z.emit("activated")
assert geoeffnet == [str(t) for p in pakete if (t := bestandteile.lizenztext(p))] and geoeffnet, geoeffnet
foto(fenster, "oben")
blatt = next(w for w in alle(zeilen()[0].get_ancestor(Adw.PreferencesPage)) if isinstance(w, Gtk.ScrolledWindow)).get_vadjustment()
blatt.set_value(blatt.get_upper())
warte(lambda: False, .5)
foto(fenster, "unten")
print(f"{SPRACHE}: {len(pakete)} Pakete, {len(geoeffnet)} Lizenztexte", flush=True)
os._exit(0)
