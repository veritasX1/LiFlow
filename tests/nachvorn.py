"""Echte Aufnahmen in der unsichtbaren Sitzung, dabei arbeitet man in einem anderen Programm: Danach ist das richtige Schnittfenster vorn,
und wie die Aufnahme auch ausgeht, bleibt keines unsichtbar.   PRUEFE=nachvorn tests/waise.sh"""
import os
import subprocess
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from liflow import aufnahme, einstellungen, umgebung  # noqa: E402
from liflow.app import App  # noqa: E402
from gi.repository import Gio, GLib  # noqa: E402

assert "lf." in os.environ["XDG_RUNTIME_DIR"] and "lf." in str(umgebung.ablage()), "nur in der unsichtbaren Sitzung"
einstellungen.WERTE.update(quellen_gefragt=True, ton=False, mikrofon=False, kamera=False, quelle="bildschirm", hoechstens=0)
FREMD = """
import sys, gi; gi.require_version("Gtk", "4.0")
from gi.repository import Gtk, GLib
w = Gtk.Window(title="Fremd", default_width=900, default_height=600, child=Gtk.Entry()); w.present()
GLib.timeout_add(100, lambda: open(sys.argv[1], "w").write(str(w.is_active())) and True); GLib.MainLoop().run()"""
STAND = umgebung.ablage().parent / "fremd"


def taste(k):
    """Echter Tastendruck: Erst danach schützt GNOME das Fenster, in dem man arbeitet."""
    bus, ziel = Gio.bus_get_sync(Gio.BusType.SESSION), "org.gnome.Mutter.RemoteDesktop"
    ruf = lambda pfad, teil, was, w=None: bus.call_sync(ziel, pfad, teil, was, w, None, 0, 5000, None)
    if not hasattr(taste, "s"):
        taste.s = ruf("/org/gnome/Mutter/RemoteDesktop", ziel, "CreateSession").unpack()[0]
        ruf(taste.s, ziel + ".Session", "Start")
    for an in (True, False):
        ruf(taste.s, ziel + ".Session", "NotifyKeyboardKeysym", GLib.Variant("(ub)", (k, an)))


def bis(gut, was, sekunden=15):
    for _ in range(sekunden * 10):
        if gut():
            return
        yield 100
    raise AssertionError("Zeit um: " + was)


def ablauf(app):
    sichtbar = lambda: [e.get_visible() for e in app.editoren]
    aktiv = lambda: [e.is_active() for e in app.editoren]

    def nimm(e, einsetzen=True, **wie):
        """Aufnahme starten und derweil in einem fremden Fenster tippen."""
        STAND.write_text("")
        fremd = subprocess.Popen([sys.executable, "-c", FREMD, STAND])
        yield from bis(STAND.read_text, "fremdes Fenster")
        app.zeige_start(e)
        yield 400
        app.start.einfuegen.set_active(einsetzen)
        app.start.countdown(lambda: app.nimm_auf(**wie))
        yield from bis(lambda: app.prozess, "Aufnahme startet")
        assert not any(sichtbar()), "Schnittfenster stünde im Film"
        assert app.neues_projekt() is None
        yield 1500
        yield from bis(lambda: STAND.read_text() == "True", f"das andere Programm hat den Fokus nicht: {STAND.read_text()!r}, Start {app.start and app.start.get_visible()}, {sichtbar()}", 4)
        for _ in range(3):
            taste(ord("a"))
            yield 100
        yield 1000
        return fremd

    uebersicht = lambda an=None: Gio.bus_get_sync(Gio.BusType.SESSION).call_sync(
        "org.gnome.Shell", "/org/gnome/Shell", "org.freedesktop.DBus.Properties", *(
            ("Get", GLib.Variant("(ss)", ("org.gnome.Shell", "OverviewActive"))) if an is None else
            ("Set", GLib.Variant("(ssv)", ("org.gnome.Shell", "OverviewActive", GLib.Variant("b", an))))), None, 0, 5000, None).unpack()
    uebersicht(False)                       # eine neue Sitzung beginnt in der Übersicht, dort hat kein Fenster den Fokus
    yield 800
    eins, zwei = app.neues_projekt(), app.neues_projekt()
    eins.maximize()
    yield 1000
    taste(0xffe1)                           # ohne Tastatur ist keines aktiv
    yield 500
    assert aktiv() == [False, True] or aktiv() == [True, False], aktiv()
    fremd = yield from nimm(eins)
    app.stopp()
    yield from bis(lambda: not app.prozess, "Ende")
    yield 2000
    assert len(eins.p.clips) == 1 and not zwei.p.clips
    assert sichtbar() == [True, True] and aktiv() == [True, False] and eins.is_maximized(), (sichtbar(), aktiv(), eins.is_maximized())
    print("ins offene Projekt: vorn, aktiv, maximiert; das andere Projekt ist auch wieder da")
    fremd.kill()

    fremd = yield from nimm(eins, einsetzen=False)
    app.stopp()
    yield from bis(lambda: len(app.editoren) == 3, "neues Schnittfenster")
    yield 2000
    assert sichtbar() == [True] * 3 and aktiv() == [False, False, True], (sichtbar(), aktiv())
    print("als eigenes Projekt: das neue ist vorn")
    app.editoren[2].close()
    fremd.kill()
    yield 500

    fremd = yield from nimm(eins)
    clips = len(eins.p.clips)
    app.prozess.kill()
    yield from bis(lambda: not app.prozess, "Absturz bemerkt")
    yield 2000
    assert sichtbar() == [True, True] and aktiv() == [True, False] and len(eins.p.clips) > clips and eins.get_visible_dialog(), (sichtbar(), aktiv(), len(eins.p.clips), clips)
    eins.get_visible_dialog().force_close()
    yield 500
    print("Aufnahmeprozess abgestürzt: die Aufnahme ist trotzdem im Projekt, mit Meldung")
    fremd.kill()

    echt, aufnahme.starte_prozess = aufnahme.starte_prozess, lambda *_: (_ for _ in ()).throw(OSError(28, "Kein Platz"))
    app.nimm_auf()
    yield 500
    aufnahme.starte_prozess = echt
    assert sichtbar() == [True, True] and app.start.get_visible() and not app.prozess
    print("Aufnahme lässt sich nicht starten: alles wieder da")

    # Countdown abgesagt: durch erneutes Rufen des Startfensters oder indem man es schließt
    vorher = sorted(umgebung.ablage().rglob("*"))
    for absage in (app.zeige_start, lambda: app.start.close()):
        app.zeige_start(eins)
        app.start.countdown(app.nimm_auf)
        yield 900
        absage()
        yield 3500
        assert not app.prozess and sichtbar() == [True, True]
    assert app.start is None and sorted(umgebung.ablage().rglob("*")) == vorher
    print("Countdown abgesagt: keine Aufnahme, alles da")

    # Fensteraufnahme: Die Schnittfenster bleiben stehen, das Ziel liegt danach trotzdem vorn. Die Auswahl von GNOME gibt es hier nicht.
    aufnahme.starte_prozess = lambda o, t, m, k, b, f, h: echt(o, t, m, k, (0, 0, 640, 480), False, h)
    fremd = subprocess.Popen([sys.executable, "-c", FREMD, STAND])
    yield 1500
    app.zeige_start(eins)
    app.start.einfuegen.set_active(True)
    app.nimm_auf(fenster=True)
    app.start.set_visible(False)
    yield 2500
    assert sichtbar() == [True, True]
    taste(ord("a"))
    yield 1000
    app.stopp()
    yield from bis(lambda: not app.prozess, "Ende")
    yield 2000
    fremd.kill()
    assert len(eins.p.clips) == 3 and sichtbar() == [True, True] and eins.is_active() and eins.is_maximized(), (len(eins.p.clips), sichtbar(), aktiv())
    print("Fensteraufnahme: vorn, aktiv")

    # Startfenster im Countdown einer Fensteraufnahme geschlossen
    aufnahme.starte_prozess = lambda *_: subprocess.Popen(["sh", "-c", 'read x; echo "{\\"art\\": \\"fehler\\", \\"fehler\\": \\"$x\\"}"'], stdin=-1, stdout=-1, text=True)
    app.zeige_start(eins)
    app.nimm_auf(fenster=True)
    app.gewaehlt()
    yield 900
    app.start.close()
    yield 1500
    aufnahme.starte_prozess = echt
    assert not app.prozess and app.start is None and sichtbar() == [True, True]
    print("Fensteraufnahme im Countdown abgesagt")


def main():
    app = App()
    app.register(None)
    app.halte()
    app.connect("command-line", lambda *_: 0)
    gang, gut = ablauf(app), []

    def weiter():
        try:
            GLib.timeout_add(next(gang), weiter)
        except StopIteration:
            gut.append(1)
            app.quit()
        except Exception:
            traceback.print_exc()
            app.quit()
        return False
    GLib.idle_add(weiter)
    app.run([])
    print("bestanden" if gut else "NICHT bestanden")
    if app.prozess:
        app.prozess.kill()
    os._exit(not gut)


main()
