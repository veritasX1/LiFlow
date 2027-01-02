"""LiFlow – Bildschirm aufnehmen, schneiden, exportieren."""
import json
import os
import shutil
import sys
import threading
import time
import traceback
from pathlib import Path

os.environ.setdefault("GSK_RENDERER", "gl")       # Vulkan schafft auf schwacher Intel-Grafik nur 38 statt 59 Bilder/s

import gi  # noqa: E402
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gst", "1.0")
from gi.repository import Adw, Gdk, Gio, GLib, Gst, Gtk  # noqa: E402

from . import VERSION
from .i18n import tr
from . import ablegen, aufnahme, einstellungen, rettung, umgebung  # noqa: E402
from .bereich import Bereich  # noqa: E402
from .editor import Editor, in_papierkorb  # noqa: E402
from .projekt import Projekt  # noqa: E402
from .hinweis import neuer_hinweis  # noqa: E402
from .medienfenster import Einstellungen, frage_quellenhinweis  # noqa: E402

ID = "io.github.veritasx1.LiFlow"
KUERZEL, PAUSE, MARKE = ((f"⇧⌘{n}" if (Path.home() / ".config/toshy").exists() else tr("Umschalt+Strg+{n}", n=n)) for n in (6, 7, 8))


def verstecke(fenster):
    """Unsichtbar machen und die Wayland-Fläche abgeben. Sonst nimmt GTK beim Wiederzeigen dieselbe, und liegt darauf noch ein Bild,
    trennt GNOME die Verbindung (Protokollfehler 71): LiFlow wäre nach einer Aufnahme weg."""
    fenster.set_visible(False)
    fenster.unrealize()


class Start(Adw.ApplicationWindow):
    """Aufnahmefenster: Quellen wählen, roter Knopf, darunter die letzten Projekte."""

    fuer = None                                 # Schnittfenster, für das der Schalter „In das offene Projekt“ gilt

    def __init__(self, app):
        super().__init__(application=app, title="LiFlow", default_width=460, default_height=640)
        self.add_css_class("liflow")
        self.stapel = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        kasten = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20, margin_top=8, margin_bottom=24, margin_start=24, margin_end=24)
        quellen = Adw.PreferencesGroup()
        kameras = aufnahme.kameras()
        for name, titel, bild in (("ton", tr("Computeraudio"), "audio-speakers-symbolic"),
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
        z = Adw.ComboRow(title=tr("Aufnahme beenden nach"), model=Gtk.StringList.new([tr("{n} min", n=n) if n else tr("nie") for n in zeiten]),
                         selected=zeiten.index(jetzt) if jetzt in zeiten else 0)
        z.add_prefix(Gtk.Image(icon_name="alarm-symbolic"))
        z.connect("notify::selected", lambda z, _p: einstellungen.setze("hoechstens", zeiten[z.get_selected()]))
        quellen.add(z)
        self.einfuegen = Adw.SwitchRow(title=tr("In das offene Projekt einsetzen"), visible=False)
        self.einfuegen.add_prefix(Gtk.Image(icon_name="list-add-symbolic"))
        quellen.add(self.einfuegen)
        self.knopf = Gtk.Button(halign=Gtk.Align.CENTER, margin_top=14, tooltip_text=tr("Aufnehmen"))
        self.knopf.update_property([Gtk.AccessibleProperty.LABEL], [tr("Aufnehmen")])
        self.knopf.add_css_class("aufnahmeknopf")
        self.knopf.connect("clicked", lambda *_: self.aufnehmen())
        self.quelle = Adw.ToggleGroup(halign=Gtk.Align.CENTER)
        for name, titel in (("bildschirm", tr("Bildschirm")), ("fenster", tr("Fenster")), ("bereich", tr("Bereich"))):
            self.quelle.add(Adw.Toggle(name=name, label=titel))
        self.quelle.set_active_name(einstellungen.WERTE["quelle"])
        self.quelle.connect("notify::active-name", lambda *_: einstellungen.setze("quelle", self.quelle.get_active_name()))
        hilfe = Gtk.Label(label=tr("Beenden mit {KUERZEL} oder über das Symbol in der Menüleiste\nPause mit {PAUSE}, Marker hinzufügen mit {MARKE}", KUERZEL=KUERZEL, PAUSE=PAUSE, MARKE=MARKE), wrap=True, justify=Gtk.Justification.CENTER)
        hilfe.add_css_class("leise")
        neu = Gtk.Button(child=Adw.ButtonContent(icon_name="document-new-symbolic", label=tr("Neues Projekt")), halign=Gtk.Align.CENTER, action_name="app.neu",
                         tooltip_text=tr("Neues Projekt (Strg+N)"))
        neu.add_css_class("pill")
        auf = Gtk.Button(child=Adw.ButtonContent(icon_name="document-open-symbolic", label=tr("Öffnen …")), action_name="app.waehlen", tooltip_text=tr("Projekt öffnen (Strg+O)"))
        auf.add_css_class("pill")
        projekte = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER)
        projekte.append(neu)
        projekte.append(auf)
        for w in (self.knopf, self.quelle, hilfe, quellen, projekte):
            kasten.append(w)
        self.liste = Adw.PreferencesGroup(title=tr("Letzte Projekte"))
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
        ordner = ablegen.letzte()
        self.liste.set_visible(bool(ordner))
        for o in ordner:
            mb = sum(d.stat().st_size for d in o.rglob("*")) / 1e6
            text = time.strftime(tr("%d.%m.%Y, %H:%M"), time.localtime(ablegen.bearbeitet(o))) + f" · {mb:.0f} MB"
            if rettung.offene(o):
                text = tr("Unterbrochen, beim Öffnen wiederhergestellt") + " · " + text
            if o.parent != umgebung.ablage():
                text += " · " + GLib.markup_escape_text(str(o.parent).replace(str(Path.home()), "~", 1))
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
        if editor is not self.fuer:
            self.fuer = editor
            self.einfuegen.set_active(bool(editor) and not editor.p.clips)      # in ein leeres Projekt gehört sie auf jeden Fall
        if editor:
            self.einfuegen.set_subtitle(GLib.markup_escape_text(tr("„{name}“, am Abspielzeiger", name=editor.p.name)))

    def weg(self, ordner):
        if self.get_application().editor_fuer(ordner):
            self.melde(tr("Dieses Projekt ist gerade geöffnet."))
        elif in_papierkorb(ordner):
            self.fuelle()
        else:
            self.melde(tr("Das Projekt ließ sich nicht in den Papierkorb legen."))

    def melde(self, text):
        self.meldungen.add_toast(neuer_hinweis(text))

    def aufnehmen(self):
        app = self.get_application()
        if app.belegt():
            return
        if umgebung.frei(umgebung.ablage()) < 2 * umgebung.MIN_FREI:
            self.melde(tr("Zu wenig Speicherplatz für eine Aufnahme."))
        elif einstellungen.WERTE["quelle"] == "bildschirm":
            self.countdown(app.nimm_auf)
        elif einstellungen.WERTE["quelle"] == "fenster":        # GNOME fragt, welches; danach geht es mit dem Countdown weiter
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
                GLib.timeout_add(400, lambda: verstecke(self) or self.set_opacity(1))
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
            verstecke(self)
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
        self.prozess = self.start = self.mikrofon = self.offen = self.ziel = self.ordner = None
        self.arbeit = 0                     # Aufnahme, Kopie, Wiederherstellung: Solange endet LiFlow auch ohne Fenster nicht
        self.pausiert = self.verworfen = self.sichert = False
        self.editoren = []

    # ---- Ende: nichts läuft unsichtbar weiter ----
    def halte(self):
        self.arbeit += 1
        self.hold()

    def lass(self):
        self.arbeit -= 1
        self.release()
        GLib.timeout_add(2000, self.ende_ohne_fenster)

    def ende_ohne_fenster(self, wieder=False):
        """Fangnetz: kein sichtbares Fenster und nichts zu tun, dann ist Schluss, auch wenn irgendwo ein verstecktes Fenster übrig blieb."""
        if not self.arbeit and not self.prozess and not any(w.get_visible() for w in self.get_windows()):
            if wieder:
                self.quit()
            else:                           # vor einer Aufnahme ist kurz kein Fenster zu sehen: noch einmal nachsehen
                GLib.timeout_add(1500, self.ende_ohne_fenster, True)
        return False

    def do_startup(self):
        Adw.Application.do_startup(self)
        self.connect("window-removed", lambda *_: GLib.timeout_add(2000, self.ende_ohne_fenster) and None)
        Gst.init(None)
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
        Gtk.IconTheme.get_for_display(Gdk.Display.get_default()).add_search_path(str(umgebung.HIER / "symbole"))
        css = Gtk.CssProvider()
        css.load_from_path(str(umgebung.HIER / "style.css"))
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)
        Gtk.Window.set_default_icon_name(ID)
        for name, tat in (("pause", self.pause), ("beenden", self.stopp), ("neu", self.neues_projekt), ("waehlen", self.projekt_waehlen)):      # die ersten beiden: Knöpfe der Pausenmeldung
            a = Gio.SimpleAction.new(name, None)
            a.connect("activate", lambda _a, _p, tat=tat: tat())
            self.add_action(a)
        a = Gio.SimpleAction.new("oeffnen", GLib.VariantType("s"))          # aus „Letzte Projekte“
        a.connect("activate", lambda _a, pfad: self.oeffne(Path(pfad.get_string())))
        self.add_action(a)
        self.set_accels_for_action("app.neu", ["<Control>n", "<Super>n"])
        self.set_accels_for_action("app.waehlen", ["<Control>o", "<Super>o"])

    def do_command_line(self, zeile):
        arg = zeile.get_arguments()[1:]
        if "--pause" in arg:
            self.pause()
        elif "--marke" in arg:
            if self.prozess and not self.pausiert:
                self.schreibe("marke")
        elif "--neu" in arg:
            self.neues_projekt()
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
            self.start.connect("close-request", self.start_zu)
        self.start.zurueck()
        self.start.fuer_projekt(self.offen)
        self.start.present()
        self.frage = frage_quellenhinweis(self.start)

    @staticmethod
    def freier_ordner(muster):
        name = time.strftime(muster)
        ordner, n = umgebung.ablage() / f"{name}.liflow", 2
        while ordner.exists():
            ordner = umgebung.ablage() / f"{name} ({n}).liflow"
            n += 1
        return ordner

    def neues_projekt(self):
        """Sofort ein leeres Projekt, ohne Rückfrage. Während einer Aufnahme und ihres Countdowns nicht: Das Fenster stünde im Film."""
        if self.prozess or self.start and self.start.stapel.get_visible_child_name() == "zahl":
            return None
        try:
            ordner = self.freier_ordner(tr("Projekt %d.%m.%Y %H.%M"))
            Projekt.neu(ordner)
        except OSError as fehler:
            self.zeige_start()
            self.start.melde(tr("Das Projekt lässt sich nicht anlegen: {fehler}", fehler=fehler.strerror))
            return None
        return self.oeffne(ordner, fragen=False)

    def projekt_waehlen(self):
        """Öffnen …: Ein Projekt ist ein Ordner. Wer darin eine Ebene zu tief gerät, bekommt es trotzdem."""
        fenster = self.get_active_window()
        if self.prozess or self.start and self.start.stapel.get_visible_child_name() == "zahl" or \
                isinstance(fenster, Adw.ApplicationWindow) and fenster.get_visible_dialog():
            return
        wahl = Gtk.FileDialog(title=tr("Projekt öffnen"), accept_label=tr("Öffnen"))
        if umgebung.ablage().is_dir():
            wahl.set_initial_folder(Gio.File.new_for_path(str(umgebung.ablage())))

        def gewaehlt(d, ergebnis):
            try:
                pfad = d.select_folder_finish(ergebnis).get_path()
            except GLib.Error:
                return
            self.oeffne_gewaehltes(pfad, fenster)
        wahl.select_folder(fenster, None, gewaehlt)

    def oeffne_gewaehltes(self, pfad, fenster):
        ordner = pfad and ablegen.projekt_zu(pfad)
        if ordner:
            return self.oeffne(ordner)
        if fenster:
            fenster.melde(tr("Das ist kein Projekt von LiFlow."))
        return None

    # ---- Aufnahme ----
    def mikrofon_an(self):
        if einstellungen.WERTE["mikrofon"] and not self.mikrofon:
            self.mikrofon = aufnahme.waerme_mikrofon()

    def mikrofon_aus(self):
        if self.mikrofon:
            self.mikrofon.set_state(Gst.State.NULL)
            self.mikrofon = None

    def belegt(self):
        """Solange eine Aufnahme läuft oder gesichert wird, beginnt keine zweite: LiFlow kennt immer nur eine und wüsste von der anderen nichts mehr."""
        if self.prozess and self.sichert:
            self.start.melde(tr("Die Aufnahme wird gesichert …"))
        return bool(self.prozess)

    def nimm_auf(self, bereich=None, fenster=False):
        if self.prozess:
            return False
        self.sichert = False
        self.halte()
        self.ziel, self.verworfen, self.ordner = None, False, None
        try:
            self.beginne_aufnahme(bereich, fenster)
        except Exception as fehler:         # auch jetzt kommen die Schnittfenster wieder
            if not isinstance(fehler, OSError):
                traceback.print_exc()
            return self.fertig({"art": "fehler", "fehler": getattr(fehler, "strerror", None) or str(fehler)})
        self.pausiert = False
        threading.Thread(target=self.hoere, args=(self.prozess,), daemon=True).start()
        return False

    def beginne_aufnahme(self, bereich, fenster):
        for e in self.editoren:
            e.halt()
            if not fenster:                 # nicht verkleinern: Ein verkleinertes Fenster holt GNOME ohne Klick des Benutzers nicht zurück
                verstecke(e)
        if self.offen in self.editoren and self.start and self.start.einfuegen.get_active():
            self.ziel = self.offen, self.offen.spieler.t
        self.ordner = self.freier_ordner(tr("Aufnahme %d.%m.%Y %H.%M"))
        if self.ziel:
            self.ordner = self.ziel[0].p.neuer_aufnahmeordner()
            try:
                self.ordner.mkdir(parents=True)
                (self.ordner / rettung.WARTET).touch()
            except OSError:
                pass                        # derselbe Fehler kommt gleich beim Start noch einmal und wird dort gemeldet
        kam, w = aufnahme.kameras(), einstellungen.WERTE
        self.prozess = aufnahme.starte_prozess(self.ordner, w["ton"], w["mikrofon"],
                                               kam[0][0] if kam and w["kamera"] else None, bereich, fenster, w["hoechstens"] * 60)

    def hoere(self, prozess):
        letzte = {"art": "fehler", "fehler": tr("Der Aufnahmeprozess wurde unerwartet beendet.")}
        try:
            letzte = self.lies_meldungen(prozess, letzte)
            prozess.wait()
        finally:                            # was auch geschieht: Das Ende kommt an
            GLib.idle_add(self.fertig, letzte)

    def lies_meldungen(self, prozess, letzte):
        for zeile in prozess.stdout:
            try:
                m = json.loads(zeile)
            except ValueError:
                continue
            if m["art"] == "laeuft":
                GLib.idle_add(self.mikrofon_aus)
            elif m["art"] == "gewaehlt":
                GLib.idle_add(self.gewaehlt)
            elif m["art"] == "sichert":
                self.sichert = True
                GLib.timeout_add(1500, self.zeige_sichern, prozess)
            elif m["art"] in ("pause", "weiter"):
                GLib.idle_add(self.zeige_pause, m["art"] == "pause")
            else:
                letzte = m
        return letzte

    def zeige_sichern(self, prozess):
        """Lange Aufnahmen brauchen einen Moment, bis die fertige Datei geschrieben ist."""
        if self.prozess is prozess:
            self.zeige_start()
            self.start.melde(tr("Die Aufnahme wird gesichert …"))
        return False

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
            m.add_button(tr("Aufnahme beenden"), "app.beenden")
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

    def zeige_editoren(self, vorn=None):
        """Nach jeder Aufnahme, wie sie auch ausging: Kein Schnittfenster bleibt unsichtbar. vorn: dieses kommt nach vorn und wird aktiv."""
        for e in self.editoren:
            if e is not vorn and not e.get_visible():
                e.set_visible(True)
        if vorn:
            self.nach_vorn(vorn)

    def nach_vorn(self, w, noch=3, war=False):
        """Nur ein neu gezeigtes Fenster lässt GNOME ohne Klick nach vorn, und die wieder gezeigten anderen können sich noch davorlegen.
        Darum gut eine Sekunde lang nachsehen (w: Schnitt- oder Startfenster). War es schon vorn, dann nur noch gegen eigene Fenster: Alles andere hat der Benutzer gewählt."""
        eigene = [x for x in (*self.editoren, self.start) if x]
        if w not in eigene or self.prozess:
            return False
        if not w.is_active() and (not war or any(x.is_active() for x in eigene)):
            verstecke(w)
            w.present()
        if noch > 1:
            GLib.timeout_add(600, self.nach_vorn, w, noch - 1, war or w.is_active())
        return False

    def start_zu(self, *_):
        """Startfenster geschlossen; läuft gerade der Countdown, ist die Aufnahme damit abgesagt."""
        start, self.start = self.start, None
        if start and start.rest:
            start.rest = 0
            self.mikrofon_aus()
            if self.prozess:                # Fensteraufnahme: wartet auf das Ende des Countdowns
                self.verworfen = True
                self.schreibe("stopp")

    def fertig(self, m):
        """Aufnahmeprozess zu Ende. Ist er abgestürzt oder konnte er nicht fertigstellen, geschieht das hier; erst danach geht es weiter."""
        self.sichert = True
        try:
            if m["art"] != "fertig" and self.ordner and rettung.hat_bild(self.ordner):
                m = {"art": "fertig", "fehler": m.get("fehler")}
            if m["art"] == "fertig" and rettung.noetig(self.ordner):
                self.stelle_her([self.ordner], lambda _fehler: self.nach_aufnahme(m))
                return False
        except Exception:
            traceback.print_exc()
        return self.nach_aufnahme(m)

    def nach_aufnahme(self, m):
        """Gegenstück zu halte() in nimm_auf: genau einmal je Aufnahme, wie es auch ausgeht."""
        try:
            self.weiter_nach_aufnahme(m)
        except Exception as fehler:
            traceback.print_exc()
            self.prozess = None
            self.zeige_editoren()
            self.zeige_start()
            self.start.melde(str(fehler) or type(fehler).__name__)
        finally:
            self.lass()
        return False

    def stelle_her(self, liste, dann):
        """Liegen gebliebene Aufnahmen im Hintergrund fertigstellen, dann(Fehlertext oder None)."""
        stand = {"fertig": False}

        def zeige():
            if not stand["fertig"]:
                if not self.start:
                    self.zeige_start()
                self.start.melde(tr("Die Aufnahme wird wiederhergestellt …"))
            return False

        def ende(fehler):
            stand["fertig"] = True
            try:
                dann(fehler)
            finally:
                self.lass()
            return False

        def arbeite():
            fehler = None
            for o in liste:
                try:
                    rettung.fertigstellen(o)
                except Exception as e:                      # was es auch ist: Die Aufnahme liegt noch da, und das sagt die Meldung
                    fehler = str(e)
            GLib.idle_add(ende, fehler)
        self.halte()
        GLib.timeout_add(500, zeige)
        threading.Thread(target=arbeite, daemon=True).start()

    def weiter_nach_aufnahme(self, m):
        self.prozess, self.pausiert, self.sichert = None, False, False
        self.withdraw_notification("pause")
        self.mikrofon_aus()
        ziel, self.ziel = self.ziel, None
        self.zeige_editoren(ziel[0] if ziel and ziel[0] in self.editoren and m["art"] == "fertig" else None)
        if m["art"] == "fertig":
            if self.start:
                self.start.close()
                self.start = None
            if ziel and ziel[0] in self.editoren:
                e = ziel[0]
                e.weitere_aufnahme(self.ordner, ziel[1])
            else:                           # das Schnittfenster ist inzwischen zu: die Aufnahme liegt trotzdem in ihrem Projekt
                e = self.oeffne(ziel[0].p.ordner if ziel else self.ordner, versucht=True)
                if e:
                    GLib.timeout_add(600, self.nach_vorn, e, 2)
                if ziel and e and (self.ordner / rettung.WARTET).exists():
                    e.weitere_aufnahme(self.ordner, ziel[1])
            if m["fehler"] and e:
                e.fehler(tr("Aufnahme vorzeitig beendet"), m["fehler"])
        elif m["art"] == "abbruch" or self.verworfen:
            if not self.verworfen:
                self.zeige_start()
                GLib.timeout_add(600, self.nach_vorn, self.start, 2)
            shutil.rmtree(self.ordner, ignore_errors=True)       # noch nichts aufgenommen
        else:
            self.zeige_start()
            GLib.timeout_add(600, self.nach_vorn, self.start, 2)
            self.start.melde(tr("Aufnahme nicht möglich: {value}", value=m['fehler']))
            if self.ordner and self.ordner.exists() and not rettung.hat_bild(self.ordner):
                in_papierkorb(self.ordner)

    # ---- Fenster ----
    def editor_fuer(self, ordner):
        return next((e for e in self.editoren if e.p.ordner == Path(ordner)), None)

    def oeffne(self, ordner, fragen=True, versucht=False):
        """versucht: Liegen gebliebene Aufnahmen darin sind schon fertiggestellt (True), oder warum es nicht ging."""
        e = self.editor_fuer(ordner)
        if not e and not versucht and (offen := rettung.offene(ordner)):
            def dann(fehler):
                if (e := self.oeffne(ordner, fragen, fehler or True)) and not fehler:
                    e.fehler(tr("Aufnahme wiederhergestellt"), tr("Sie war nicht richtig beendet worden. Bitte sieh kurz nach, ob alles da ist."))
            self.stelle_her(offen, dann)
            return None
        if not e:
            try:
                e = Editor(self, ordner)
            except Exception as fehler:
                self.zeige_start()
                if rettung.film(ordner).exists():           # nie so klingen, als wäre die Aufnahme weg
                    a = Adw.AlertDialog(heading=tr("Das Projekt lässt sich nicht öffnen"),
                                        body=tr("Deine Aufnahme ist noch da, LiFlow löscht sie nicht:\n{ort}\n\nGrund: {fehler}", ort=rettung.film(ordner), fehler=versucht if isinstance(versucht, str) else fehler))
                    a.add_response("ok", "OK")
                    a.present(self.start)
                    self.frage = a
                else:
                    self.start.melde(tr("Das Projekt lässt sich nicht öffnen: {fehler}", fehler=fehler))
                return None
            self.editoren.append(e)
            ablegen.merke(e.p.ordner)
            if not self.prozess:
                for o in (o for o in e.p.verwaiste() if not (versucht and o == self.ordner)):      # LiFlow endete, bevor diese Aufnahme in den Film kam
                    e.weitere_aufnahme(o, e.p.laenge)
        if self.start:
            self.start.close()
            self.start = None
        e.present()
        if fragen:
            self.frage = frage_quellenhinweis(e)
        e.sage_geholt()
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
    ergebnis = 1
    try:
        ergebnis = App().run(sys.argv)
    except BaseException:
        traceback.print_exc()
    finally:                                # nicht auf hängende Downloads warten, und kein ffmpeg bleibt zurück
        umgebung.beende_kinder()
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(ergebnis)


