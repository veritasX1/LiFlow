"""LiFlow – Bildschirm aufnehmen, schneiden, exportieren."""
import json
import os
import shutil
import sys
import threading
import time
from pathlib import Path

os.environ.setdefault("GSK_RENDERER", "gl")       # Vulkan schafft auf schwacher Intel-Grafik nur 38 statt 59 Bilder/s

import gi  # noqa: E402
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gst", "1.0")
from gi.repository import Adw, Gdk, Gio, GLib, Gst, Gtk  # noqa: E402

from . import VERSION
from .i18n import tr
from . import aufnahme, einstellungen, umgebung  # noqa: E402
from .bereich import Bereich  # noqa: E402
from .editor import Editor, in_papierkorb  # noqa: E402
from .medienfenster import Einstellungen, frage_quellenhinweis  # noqa: E402

ID = "io.github.veritasx1.LiFlow"
KUERZEL, PAUSE, MARKE = ((f"⇧⌘{n}" if (Path.home() / ".config/toshy").exists() else tr("Umschalt+Strg+{n}", n=n)) for n in (6, 7, 8))


class Start(Adw.ApplicationWindow):
    """Aufnahmefenster: Quellen wählen, roter Knopf, darunter die letzten Aufnahmen."""

    def __init__(self, app):
        super().__init__(application=app, title="LiFlow", default_width=460, default_height=640)
        self.add_css_class("liflow")
        self.stapel = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        kasten = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20, margin_top=8, margin_bottom=24, margin_start=24, margin_end=24)
        quellen = Adw.PreferencesGroup()
        kameras = aufnahme.kameras()
        for name, titel, bild in (("ton", tr("Computerton"), "audio-speakers-symbolic"),
                                  ("mikrofon", tr("Mikrofon"), "audio-input-microphone-symbolic"),
                                  ("kamera", tr("Kamera"), "camera-web-symbolic")):
            z = Adw.SwitchRow(title=titel, active=einstellungen.WERTE[name])
            z.add_prefix(Gtk.Image(icon_name=bild))
            if name == "kamera" and not kameras:
                z.set_sensitive(False)
                z.set_active(False)
            z.connect("notify::active", lambda z, _p, n=name: einstellungen.setze(n, z.get_active()))
            quellen.add(z)
        zeiten = (0, 1, 2, 5, 10, 15, 20, 30, 45, 60, 90, 120)
        jetzt = einstellungen.WERTE["hoechstens"]
        z = Adw.ComboRow(title=tr("Selbst beenden"), model=Gtk.StringList.new([tr("nach {n} min", n=n) if n else tr("nie") for n in zeiten]),
                         selected=zeiten.index(jetzt) if jetzt in zeiten else 0)
        z.add_prefix(Gtk.Image(icon_name="alarm-symbolic"))
        z.connect("notify::selected", lambda z, _p: einstellungen.setze("hoechstens", zeiten[z.get_selected()]))
        quellen.add(z)
        self.einfuegen = Adw.SwitchRow(title=tr("In das offene Projekt einfügen"), visible=False)
        self.einfuegen.add_prefix(Gtk.Image(icon_name="list-add-symbolic"))
        quellen.add(self.einfuegen)
        self.knopf = Gtk.Button(halign=Gtk.Align.CENTER, margin_top=14, tooltip_text=tr("Aufnahme starten"))
        self.knopf.update_property([Gtk.AccessibleProperty.LABEL], [tr("Aufnahme starten")])
        self.knopf.add_css_class("aufnahmeknopf")
        self.knopf.connect("clicked", lambda *_: self.aufnehmen())
        self.quelle = Adw.ToggleGroup(halign=Gtk.Align.CENTER)
        for name, titel in (("bildschirm", tr("Bildschirm")), ("fenster", tr("Fenster")), ("bereich", tr("Bereich"))):
            self.quelle.add(Adw.Toggle(name=name, label=titel))
        self.quelle.set_active_name(einstellungen.WERTE["quelle"])
        self.quelle.connect("notify::active-name", lambda *_: einstellungen.setze("quelle", self.quelle.get_active_name()))
        hilfe = Gtk.Label(label=tr("Beenden mit {KUERZEL} oder über das Symbol in der Menüleiste\nPause mit {PAUSE}, Marke setzen mit {MARKE}", KUERZEL=KUERZEL, PAUSE=PAUSE, MARKE=MARKE), wrap=True, justify=Gtk.Justification.CENTER)
        hilfe.add_css_class("leise")
        for w in (self.knopf, self.quelle, hilfe, quellen):
            kasten.append(w)
        self.liste = Adw.PreferencesGroup(title=tr("Letzte Aufnahmen"))
        kasten.append(self.liste)
        self.zeilen = []
        self.stapel.add_named(Gtk.ScrolledWindow(child=kasten, hscrollbar_policy=Gtk.PolicyType.NEVER), "start")
        self.zahl = Gtk.Label(label="3")
        self.zahl.add_css_class("countdown")
        self.stapel.add_named(self.zahl, "zahl")
        self.meldungen = Adw.ToastOverlay(child=self.stapel)
        ansicht = Adw.ToolbarView(content=self.meldungen)
        kopf = Adw.HeaderBar()
        k = Gtk.Button(icon_name="emblem-system-symbolic", tooltip_text=tr("Einstellungen"))
        k.connect("clicked", lambda *_: Einstellungen().present(self))
        kopf.pack_start(k)
        ansicht.add_top_bar(kopf)
        self.set_content(ansicht)
        self.fuelle()

    def fuelle(self):
        for z in self.zeilen:
            self.liste.remove(z)
        self.zeilen = []
        ordner = [o for o in umgebung.ablage().glob("*.liflow") if (o / "aufnahme.json").exists()]
        ordner.sort(key=lambda o: json.loads((o / "aufnahme.json").read_text()).get("beginn", 0), reverse=True)
        self.liste.set_visible(bool(ordner))
        for o in ordner:
            info = json.loads((o / "aufnahme.json").read_text())
            mb = sum(d.stat().st_size for d in o.rglob("*")) / 1e6
            text = time.strftime(tr("%d.%m.%Y, %H:%M"), time.localtime(info["beginn"])) + f" · {mb:.0f} MB"
            z = Adw.ActionRow(title=GLib.markup_escape_text(o.name.removesuffix(".liflow")), subtitle=text, activatable=True)
            weg = Gtk.Button(icon_name="user-trash-symbolic", valign=Gtk.Align.CENTER, tooltip_text=tr("In den Papierkorb"))
            weg.add_css_class("flat")
            weg.connect("clicked", lambda _k, o=o: self.weg(o))
            z.add_suffix(weg)
            z.connect("activated", lambda _z, o=o: self.get_application().oeffne(o))
            self.liste.add(z)
            self.zeilen.append(z)

    def fuer_projekt(self, editor):
        """editor: Schnittfenster, in dessen Projekt die Aufnahme auf Wunsch kommt, oder None."""
        self.einfuegen.set_visible(bool(editor))
        if editor:
            self.einfuegen.set_subtitle(GLib.markup_escape_text(tr("„{name}“, an der Abspielposition", name=editor.p.name)))

    def weg(self, ordner):
        if self.get_application().editor_fuer(ordner):
            self.melde(tr("Diese Aufnahme ist gerade geöffnet."))
        elif in_papierkorb(ordner):
            self.fuelle()
        else:
            self.melde(tr("Die Aufnahme ließ sich nicht in den Papierkorb legen."))

    def melde(self, text):
        self.meldungen.add_toast(Adw.Toast(title=text, timeout=5))

    def aufnehmen(self):
        app = self.get_application()
        if umgebung.frei(umgebung.ablage()) < 2 * umgebung.MIN_FREI:
            self.melde(tr("Zu wenig Speicherplatz für eine Aufnahme."))
        elif einstellungen.WERTE["quelle"] == "bildschirm":
            self.countdown(app.nimm_auf)
        elif einstellungen.WERTE["quelle"] == "fenster":        # GNOME fragt, welches; danach geht es mit dem Countdown weiter
            if not app.prozess:
                app.nimm_auf(fenster=True)
        else:
            monitor = self.get_display().get_monitor_at_surface(self.get_surface())
            self.set_opacity(0)             # noch nicht schließen: nur das aktive Fenster darf den Fokus weitergeben
            g = monitor.get_geometry()

            def zeige(b, h=0, zeile=0, daten=None):
                if not b:
                    self.set_opacity(1)
                    app.start.melde(tr("Die Bereichsauswahl ist nicht möglich."))
                    return
                bild = Gdk.MemoryTexture.new(b, h, Gdk.MemoryFormat.B8G8R8X8, GLib.Bytes.new(daten), zeile)
                app.wahl = Bereich(app, monitor, bild, lambda r: GLib.timeout_add(350, app.nimm_auf, r), app.zeige_start)
                app.wahl.present()
                GLib.timeout_add(400, lambda: self.set_visible(False) or self.set_opacity(1))
            GLib.timeout_add(350, lambda: aufnahme.standbild((g.x, g.y, g.width, g.height), zeige) and False)

    def countdown(self, dann):
        self.get_application().mikrofon_an()
        self.stapel.set_visible_child_name("zahl")
        self.rest = 3
        self.zahl.set_label("3")

        def weiter():
            if not self.rest:
                return False
            self.rest -= 1
            if self.rest:
                self.zahl.set_label(str(self.rest))
                return True
            self.set_visible(False)
            GLib.timeout_add(350, dann)      # Ausblenden abwarten
            return False
        GLib.timeout_add(800, weiter)

    def zurueck(self):
        self.rest = 0
        self.stapel.set_visible_child_name("start")
        self.fuelle()


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id=ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.prozess = self.start = self.mikrofon = self.offen = self.ziel = None
        self.pausiert = False
        self.editoren = []

    def do_startup(self):
        Adw.Application.do_startup(self)
        Gst.init(None)
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
        Gtk.IconTheme.get_for_display(Gdk.Display.get_default()).add_search_path(str(umgebung.HIER / "symbole"))
        css = Gtk.CssProvider()
        css.load_from_path(str(umgebung.HIER / "style.css"))
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)
        Gtk.Window.set_default_icon_name(ID)
        for name, tat in (("pause", self.pause), ("beenden", self.stopp)):      # Knöpfe der Pausenmeldung
            a = Gio.SimpleAction.new(name, None)
            a.connect("activate", lambda _a, _p, tat=tat: tat())
            self.add_action(a)

    def do_command_line(self, zeile):
        arg = zeile.get_arguments()[1:]
        if "--pause" in arg:
            self.pause()
        elif "--marke" in arg:
            if self.prozess and not self.pausiert:
                self.schreibe("marke")
        elif self.prozess:                  # Tastenkürzel oder Klick aufs Dock während der Aufnahme = beenden
            self.stopp()
        elif arg and arg[0].rstrip("/").endswith(".liflow"):
            self.oeffne(Path(arg[0]).absolute())
        elif self.editoren and "--umschalten" not in arg:
            self.editoren[-1].present()
        else:
            self.zeige_start()
        return 0

    def zeige_start(self, editor=None):
        """editor: das Schnittfenster, aus dem heraus aufgenommen wird."""
        self.offen = editor or (self.offen if self.offen in self.editoren else None)
        if not self.start:
            self.start = Start(self)
            self.start.connect("close-request", lambda *_: setattr(self, "start", None))
        self.start.zurueck()
        self.start.fuer_projekt(self.offen)
        self.start.present()
        self.frage = frage_quellenhinweis(self.start)

    # ---- Aufnahme ----
    def mikrofon_an(self):
        if einstellungen.WERTE["mikrofon"] and not self.mikrofon:
            self.mikrofon = aufnahme.waerme_mikrofon()

    def mikrofon_aus(self):
        if self.mikrofon:
            self.mikrofon.set_state(Gst.State.NULL)
            self.mikrofon = None

    def nimm_auf(self, bereich=None, fenster=False):
        for e in self.editoren:
            e.halt()
            if not fenster:
                e.minimize()
        self.ziel = None
        if self.offen in self.editoren and self.start and self.start.einfuegen.get_active():
            self.ziel = self.offen, self.offen.spieler.t
        name = time.strftime(tr("Aufnahme %d.%m.%Y %H.%M"))
        self.ordner = umgebung.ablage() / f"{name}.liflow"
        n = 2
        while self.ordner.exists():
            self.ordner = umgebung.ablage() / f"{name} ({n}).liflow"
            n += 1
        if self.ziel:
            self.ordner = self.ziel[0].p.neuer_aufnahmeordner()
        kam, w = aufnahme.kameras(), einstellungen.WERTE
        self.hold()
        self.prozess = aufnahme.starte_prozess(self.ordner, w["ton"], w["mikrofon"],
                                               kam[0][0] if kam and w["kamera"] else None, bereich, fenster, w["hoechstens"] * 60)
        self.pausiert = False
        threading.Thread(target=self.hoere, args=(self.prozess,), daemon=True).start()
        return False

    def hoere(self, prozess):
        letzte = {"art": "fehler", "fehler": tr("Der Aufnahmeprozess wurde unerwartet beendet.")}
        for zeile in prozess.stdout:
            try:
                m = json.loads(zeile)
            except ValueError:
                continue
            if m["art"] == "laeuft":
                GLib.idle_add(self.mikrofon_aus)
            elif m["art"] == "gewaehlt":
                GLib.idle_add(self.gewaehlt)
            elif m["art"] in ("pause", "weiter"):
                GLib.idle_add(self.zeige_pause, m["art"] == "pause")
            else:
                letzte = m
        prozess.wait()
        GLib.idle_add(self.fertig, letzte)

    def gewaehlt(self):
        if self.start:
            self.start.present()
            self.start.countdown(self.los)
        else:
            self.los()
        return False

    def los(self):
        self.schreibe("los")
        return False

    def stopp(self):
        if self.prozess:
            self.schreibe("stopp")

    def pause(self):
        """Anhalten oder fortsetzen. Die Pausenmeldung verschwindet, bevor es weitergeht: Sie soll nicht im Film stehen."""
        if self.prozess and self.pausiert:
            self.withdraw_notification("pause")
            GLib.timeout_add(600, lambda: self.prozess and self.schreibe("pause") and False)
        elif self.prozess:
            self.schreibe("pause")

    def zeige_pause(self, an):
        self.pausiert = an
        if an and self.prozess:
            m = Gio.Notification.new(tr("Aufnahme angehalten"))
            m.set_body(tr("Fortsetzen mit {PAUSE}, beenden mit {KUERZEL}", PAUSE=PAUSE, KUERZEL=KUERZEL))
            m.set_priority(Gio.NotificationPriority.URGENT)         # bleibt stehen, bis es weitergeht
            m.set_default_action("app.pause")
            m.add_button(tr("Fortsetzen"), "app.pause")
            m.add_button(tr("Beenden"), "app.beenden")
            self.send_notification("pause", m)
        else:
            self.withdraw_notification("pause")
        return False

    def schreibe(self, wort):
        try:
            self.prozess.stdin.write(wort + "\n")
            self.prozess.stdin.flush()
        except OSError:
            pass

    def fertig(self, m):
        self.prozess, self.pausiert = None, False
        self.withdraw_notification("pause")
        self.mikrofon_aus()
        ziel, self.ziel = self.ziel, None
        if m["art"] == "fertig":
            if self.start:
                self.start.close()
                self.start = None
            if ziel and ziel[0] in self.editoren:
                e = ziel[0]
                e.weitere_aufnahme(self.ordner, ziel[1])
                e.present()
            else:                           # das Schnittfenster ist inzwischen zu: die Aufnahme liegt trotzdem in ihrem Projekt
                e = self.oeffne(ziel[0].p.ordner if ziel else self.ordner)
                if ziel and e:
                    e.weitere_aufnahme(self.ordner, ziel[1])
            if m["fehler"] and e:
                e.fehler(tr("Aufnahme vorzeitig beendet"), m["fehler"])
        elif m["art"] == "abbruch":
            self.zeige_start()
            shutil.rmtree(self.ordner, ignore_errors=True)       # noch nichts aufgenommen
        else:
            self.zeige_start()
            self.start.melde(tr("Aufnahme nicht möglich: {value}", value=m['fehler']))
            if self.ordner.exists() and not (self.ordner / "aufnahme.json").exists():
                in_papierkorb(self.ordner)
        self.release()
        return False

    # ---- Fenster ----
    def editor_fuer(self, ordner):
        return next((e for e in self.editoren if e.p.ordner == Path(ordner)), None)

    def oeffne(self, ordner):
        e = self.editor_fuer(ordner)
        if not e:
            try:
                e = Editor(self, ordner)
            except Exception as fehler:
                self.zeige_start()
                self.start.melde(tr("Die Aufnahme lässt sich nicht öffnen: {fehler}", fehler=fehler))
                return None
            self.editoren.append(e)
        if self.start:
            self.start.close()
            self.start = None
        e.present()
        self.frage = frage_quellenhinweis(e)
        return e

    def editor_zu(self, e):
        if e in self.editoren:
            self.editoren.remove(e)
        return False


def main():
    if "--version" in sys.argv:
        print("LiFlow", VERSION)
        return 0
    GLib.set_prgname(ID)
    GLib.set_application_name("LiFlow")
    return App().run(sys.argv)


