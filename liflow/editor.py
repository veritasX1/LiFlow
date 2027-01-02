"""Schnittfenster: Vorschau, Einstellungen, Zeitachse."""
import copy
import errno
import shutil
import threading
import time
import traceback
from pathlib import Path

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from .i18n import tr
from . import ablegen, ausgabe, bewegung, einstellungen, frei, medienserver, umgebung, untertitel
from .bild import bildkasten, zoom
from .hinweis import neuer_hinweis
from .abspielleiste import Abspielleiste, dauer
from .inspektor import Inspektor
from .leinwand import Leinwand
from .medien import reiche_nach, uebernehmen
from .medienfenster import Einstellungen, Medienfenster
from .projekt import BILDRATEN, FORMATE, Projekt, wert
from .spieler import Spieler
from .spurkoepfe import Spurkoepfe
from .einsprechen import Einsprechen
from .zeiger import Zeiger
from .zeitleiste import Zeitleiste

WERKZEUGE = (("teilen", tr("Teilen"), "edit-cut-symbolic", "T", tr("Clip an Abspielposition teilen")),
             ("zoom", tr("Zoom"), "zoom-in-symbolic", "Z", tr("Heranzoomen")),
             ("text", tr("Text"), "insert-text-symbolic", "X", tr("Textfeld hinzufügen")),
             ("hinweis", tr("Pfeil"), "document-edit-symbolic", "H", tr("Pfeil zeichnen; Linie, Rechteck und Kreis in der Leiste rechts")),
             ("fokus", tr("Callout"), "find-location-symbolic", "F", tr("Callout hinzufügen: Umgebung des Mauszeigers abdunkeln")),
             ("pixel", tr("Verpixeln"), "view-conceal-symbolic", "P", tr("Bereich unkenntlich machen")),
             ("medien", tr("Medien"), "folder-pictures-symbolic", "M", tr("Freie Medien oder eigene Dateien einsetzen")))


class Editor(Adw.ApplicationWindow):
    def __init__(self, app, ordner):
        p = Projekt(ordner)                 # vor dem Fenster: Was sich nicht lesen lässt, hinterlässt keins
        super().__init__(application=app, default_width=1280, default_height=760)
        self.wandelt = set()                # Fäden, in denen gerade ffmpeg für den Projektordner arbeitet
        self.versucht = set()               # Marken träger Videos, die in dieser Sitzung schon dran waren
        try:
            self.richte_ein(p)
            GLib.idle_add(self.reiche_nach)
            p.bei_sichern = self.folge_sichern
            self.folge_sichern()
        except BaseException:               # ein halbes, nie gezeigtes Fenster hielte LiFlow unsichtbar am Leben
            for teil in ("spieler", "leinwand"):
                if hasattr(self, teil):
                    getattr(self, teil).zu()
            self.destroy()
            raise

    def richte_ein(self, p):
        self.add_css_class("liflow")
        self.p = p
        self.zeiger = Zeiger.fuer(self.p)
        self.auswahl = None                 # ("clip", nr) oder ("effekt", nr)
        self.rauten = []                    # gewählte Keyframes der Auswahl, als Zeiten in ihrer Quelle
        self.kurve_offen = False
        self.mehr = []                      # Nummern weiterer gewählter Clips
        self.bereich = None                 # (Anfang, Ende) zwischen I und O
        self.kopiert = None                 # aus Strg+C: ("rauten", {…}) oder ("clips", [Clips], gewählter Clip)
        self.kurve_fuer = None              # zuletzt gewählter Wert im Kurvenabschnitt
        self.quelle = 0.0                   # Aufnahmezeit an der Abspielposition, None ohne Aufnahme
        self.letzte_aenderung = None
        self.spieler = Spieler(self.p, self.knopf_stand)
        self.takt_nr = self.sprecher = self.meldung = None
        self.exportiert = False
        self.leinwand = Leinwand(self)
        self.zeitleiste = Zeitleiste(self)
        self.bauen()
        self.waehle(None)
        if not self.p.clips:                    # womit man anfangen kann
            self.inspektor.reiter.set_active_name("medien")
        self.geaendert(sichern=False)
        tasten = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        tasten.connect("key-pressed", self.taste)
        self.add_controller(tasten)
        self.connect("close-request", self.schliessen)
        ablegen = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        ablegen.connect("drop", self.abgelegt)
        self.add_controller(ablegen)

    # ---- Aufbau ----
    def bauen(self):
        kopf = Adw.HeaderBar()
        self.zurueck = Gtk.Button(icon_name="edit-undo-symbolic", tooltip_text=tr("Rückgängig (Strg+Z)"))
        self.zurueck.connect("clicked", lambda *_: self.widerrufen())
        self.vor = Gtk.Button(icon_name="edit-redo-symbolic", tooltip_text=tr("Wiederholen (Umschalt+Strg+Z)"))
        self.vor.connect("clicked", lambda *_: self.widerrufen(False))
        neu = Gtk.Button(icon_name="document-new-symbolic", tooltip_text=tr("Neues Projekt (Strg+N)"), action_name="app.neu")
        for k in (neu, self.zurueck, self.vor):
            kopf.pack_start(k)
        self.titel = Gtk.EditableLabel(text=self.p.name, tooltip_text=tr("Projekt umbenennen"), halign=Gtk.Align.CENTER)
        self.titel.connect("notify::editing", self.umbenennen)
        kopf.set_title_widget(self.titel)
        self.set_title(self.p.name)
        self.export_knopf = Gtk.Button(label=tr("Exportieren …"), tooltip_text=tr("Strg+E"))
        self.export_knopf.add_css_class("suggested-action")
        self.export_knopf.connect("clicked", lambda *_: self.export_dialog())
        self.letzte = Gio.Menu()
        self.projekt_knopf = Gtk.MenuButton(icon_name="open-menu-symbolic", tooltip_text=tr("Projekt"), menu_model=self.projektmenue())
        self.projekt_knopf.set_create_popup_func(lambda *_: self.fuelle_letzte())
        kopf.pack_end(self.projekt_knopf)
        kopf.pack_end(self.export_knopf)
        k = Gtk.Button(icon_name="emblem-system-symbolic", tooltip_text=tr("Einstellungen"))
        k.connect("clicked", lambda *_: Einstellungen(lambda: self.geaendert(sichern=False)).present(self))
        kopf.pack_end(k)

        self.format_knopf = Gtk.MenuButton(icon_name="liflow-zuschneiden-symbolic", tooltip_text=tr("Arbeitsbereich beschneiden"),
                                           menu_model=self.menue("format", [(tr("Original"), "original"), *((n, n) for n in FORMATE),
                                                                            (tr("Benutzerdefiniert …"), "frei")], self.format_waehlen))
        kopf.pack_end(self.format_knopf)
        self.mass_knopf = Gtk.MenuButton(label="100 %", tooltip_text=tr("Größe der Vorschau (Strg+Mausrad)"), menu_model=self.menue(
            "vorschau", [(tr("Einpassen"), "0"), *((f"{n} %", str(n)) for n in (25, 50, 75, 100, 150, 200))],
            lambda n: self.leinwand.setze_mass(int(n) / 100 / self.get_scale_factor() if int(n) else None)))
        self.mass_knopf.add_css_class("mass")
        kopf.pack_end(self.mass_knopf)

        buehne = Gtk.Overlay(child=self.leinwand)
        buehne.add_css_class("buehne")
        for adj, richtung, lage in ((self.leinwand.waag, Gtk.Orientation.HORIZONTAL, {"valign": Gtk.Align.END}),
                                    (self.leinwand.senk, Gtk.Orientation.VERTICAL, {"halign": Gtk.Align.END})):
            leiste = Gtk.Scrollbar(adjustment=adj, orientation=richtung, visible=False, **lage)
            adj.connect("changed", lambda a, l=leiste: l.set_visible(a.get_upper() > a.get_page_size() + 1))
            buehne.add_overlay(leiste)
        self.zaehler = Gtk.Label(visible=False, can_target=False, halign=Gtk.Align.CENTER, margin_bottom=14)
        buehne.add_overlay(self.zaehler)
        self.schnittleiste = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER, visible=False)      # an der Stelle der Abspielleiste
        self.schnittleiste.add_css_class("leiste")
        self.schnittmass = Gtk.Label(width_chars=12)
        self.schnittleiste.append(self.schnittmass)
        for text, ja in ((tr("Abbrechen"), False), (tr("Fertig"), True)):
            k = Gtk.Button(label=text)
            if ja:
                k.add_css_class("suggested-action")
            k.connect("clicked", lambda _k, ja=ja: self.schnitt_ende(ja))
            self.schnittleiste.append(k)
        self.inspektor = Inspektor(self)
        oben = Gtk.Box(vexpand=True)
        oben.append(buehne)
        oben.append(self.inspektor)

        self.abspielleiste = Abspielleiste(self)
        fuss = Gtk.CenterBox()
        fuss.add_css_class("leiste")
        links = Gtk.Box(spacing=2)
        for art, name, bild, taste, hilfe in WERKZEUGE:
            k = Gtk.Button(child=Adw.ButtonContent(icon_name=bild, label=name), tooltip_text=f"{hilfe} ({taste})")
            k.add_css_class("flat")
            k.add_css_class("werkzeug")
            k.connect("clicked", lambda _k, a=art: self.werkzeug(a))
            links.append(k)
        fuss.set_start_widget(links)
        self.dauer = Gtk.Label(margin_start=10, margin_end=10)
        self.dauer.add_css_class("dauertext")
        fuss.set_center_widget(self.dauer)
        rechts = Gtk.Box(spacing=6)
        rechts.append(Gtk.Image(icon_name="zoom-out-symbolic"))
        self.massstab = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 1, 0.01)
        self.massstab.set_size_request(130, -1)
        self.massstab.set_tooltip_text(tr("Zeitleiste-Zoom"))
        self.massstab.connect("value-changed", lambda *_: self.zeitleiste_groesse())
        rechts.append(self.massstab)
        rechts.append(Gtk.Image(icon_name="zoom-in-symbolic"))
        for name, bild, hilfe in (("miniaturen", "image-x-generic-symbolic", tr("Miniaturansichten anzeigen")),
                                  ("einrasten", "liflow-magnet-symbolic", tr("Andocken"))):
            k = Gtk.ToggleButton(icon_name=bild, tooltip_text=hilfe, active=einstellungen.WERTE[name], valign=Gtk.Align.CENTER)
            k.update_property([Gtk.AccessibleProperty.LABEL], [hilfe])
            k.connect("toggled", lambda k, n=name: (einstellungen.setze(n, k.get_active()), self.zeitleiste.queue_draw()))
            k.add_css_class("schalter")
            rechts.append(k)
        self.raten_knopf = Gtk.MenuButton(tooltip_text=tr("Zeitleiste-Bildrate"), valign=Gtk.Align.CENTER, direction=Gtk.ArrowType.UP, menu_model=self.menue(
            "bildrate", [(tr("{n} Bilder/s", n=n), str(n)) for n in BILDRATEN], lambda n: self.aendere(self.p.werte, "fps", int(n))))
        self.raten_knopf.add_css_class("schalter")
        rechts.append(self.raten_knopf)
        fuss.set_end_widget(rechts)

        schicht = Gtk.Overlay(child=self.zeitleiste)
        schicht.add_overlay(self.zeitleiste.kopf)
        self.rollen = Gtk.ScrolledWindow(child=schicht, height_request=150)
        self.rollen.add_css_class("zeitachse")
        self.rollen.get_hadjustment().connect("notify::page-size", lambda *_: GLib.idle_add(self.zeitleiste_groesse))
        for adj in (self.rollen.get_hadjustment(), self.rollen.get_vadjustment()):
            adj.connect("value-changed", lambda *_: (self.zeitleiste.queue_draw(), self.zeitleiste.kopf.queue_draw()))
        unten = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        unten.append(self.abspielleiste)
        unten.append(self.schnittleiste)
        self.koepfe = Spurkoepfe(self)
        achse = Gtk.Box(vexpand=True)
        achse.append(self.koepfe)
        achse.append(self.rollen)
        unten.append(achse)
        unten.append(fuss)
        self.rollen.set_hexpand(True)
        alles = Gtk.Paned(orientation=Gtk.Orientation.VERTICAL, start_child=oben, end_child=unten, resize_end_child=False,
                          shrink_start_child=False, shrink_end_child=False)
        unten.set_size_request(-1, 230)
        self.teiler = alles
        alles.add_tick_callback(self.anfangshoehe)
        self.meldungen = Adw.ToastOverlay(child=alles)
        ansicht = Adw.ToolbarView(content=self.meldungen)
        ansicht.add_top_bar(kopf)
        self.hinweisleiste = Adw.Banner(use_markup=False)
        self.hinweisleiste.connect("button-clicked", lambda *_: self.p.sichern())
        ansicht.add_top_bar(self.hinweisleiste)
        self.nochmal = 0
        self.set_content(ansicht)
        self.beim_schnitt_gesperrt = (self.inspektor, achse, fuss, self.export_knopf, self.zurueck, self.vor, self.format_knopf, self.mass_knopf, self.projekt_knopf)

    def menue(self, name, eintraege, tat):
        """Menü, in dem genau ein Eintrag gewählt ist."""
        m = Gio.Menu()
        for titel, wert in eintraege:
            m.append(titel, f"win.{name}::{wert}")
        a = Gio.SimpleAction.new_stateful(name, GLib.VariantType("s"), GLib.Variant("s", eintraege[0][1]))
        a.connect("activate", lambda _a, w: tat(w.get_string()))
        self.add_action(a)
        return m

    def zeige_mass(self, m, eingepasst):
        """Aktuelle Größe der Vorschau in Prozent; 100 % = ein Punkt des Films auf einem Punkt des Bildschirms."""
        n = round(m * self.get_scale_factor() * 100)
        self.mass_knopf.set_label(f"{n} %")
        self.lookup_action("vorschau").set_state(GLib.Variant("s", "0" if eingepasst else str(n)))

    # ---- Format des Films ----
    vor_schnitt = None

    def format_waehlen(self, name):
        self.halt()
        if name == "frei":
            self.schnitt_beginnen()
            return
        self.p.merken()
        self.p.zuschneiden_roh(None if name == "original" else self.p.format_ausschnitt(name))
        self.geaendert()
        self.baue_inspektor()

    def schnitt_beginnen(self):
        """Ausschnitt frei ziehen. Solange zeigt die Vorschau die ganze Aufnahme; gesichert wird erst am Ende."""
        self.waehle(None)
        self.vor_schnitt = self.p.stand()
        rahmen = list(self.p.ausschnitt())
        self.p.zuschneiden_roh(None)
        self.leinwand.setze_mass(None)
        self.leinwand.setze_schnitt(rahmen)
        self.schnittleiste.set_visible(True)
        self.abspielleiste.set_visible(False)
        for w in self.beim_schnitt_gesperrt:
            w.set_sensitive(False)

    def schnitt_ende(self, ja):
        if not self.vor_schnitt:
            return
        rahmen, stand = self.leinwand.schnitt, self.vor_schnitt
        self.vor_schnitt = None
        self.p._setze(stand)
        self.leinwand.setze_schnitt(None)
        self.schnittleiste.set_visible(False)
        self.abspielleiste.set_visible(True)
        for w in self.beim_schnitt_gesperrt:
            w.set_sensitive(True)
        if ja and rahmen != self.p.ausschnitt():
            self.p.merken()
            self.p.zuschneiden_roh(rahmen)
        self.geaendert()
        self.baue_inspektor()

    def anfangshoehe(self, *_):
        """Beim Öffnen so viel Platz, dass möglichst alle Spuren zu sehen sind; danach frei verstellbar."""
        hoch = self.teiler.get_height()
        if hoch < 300:
            return True
        ziel = int(max(hoch * 0.5, hoch - 112 - self.zeitleiste.spur_y(len(self.p.spuren))))
        GLib.idle_add(lambda: self.teiler.set_position(ziel) and False)
        return False

    def zeitleiste_groesse(self):
        breite = self.rollen.get_hadjustment().get_page_size() or 800
        z = self.zeitleiste
        z.sichtbar = breite
        v = self.massstab.get_value()
        z.pps = 0 if v == 0 else z.einpassen() * (400 / z.einpassen()) ** v if z.einpassen() < 400 else 0
        z.masse(breite)
        self.koepfe.zeige()
        z.queue_draw()
        z.kopf.queue_draw()                             # der Maßstab kann sich geändert haben
        return False

    # ---- Zustand ----
    def neu_zeichnen(self):
        self.leinwand.queue_draw()
        self.zeitleiste.queue_draw()
        self.zeitleiste.kopf.queue_draw()
        self.inspektor.folge()

    def geaendert(self, sichern=True):
        """Nach jeder Änderung an Projekt oder Schnitt."""
        self.lookup_action("format").set_state(GLib.Variant("s", self.p.format()))
        self.lookup_action("bildrate").set_state(GLib.Variant("s", str(self.p.werte["fps"])))
        self.raten_knopf.set_label(str(self.p.werte["fps"]))
        self.leinwand.rolle()
        if sichern:
            self.p.sichern()
        self.spieler.t = min(self.spieler.t, self.p.gesamt)
        if self.bereich and self.bereich[1] > self.p.laenge + 0.02:
            self.bereich = (self.bereich[0], self.p.laenge) if self.bereich[0] < self.p.laenge - 0.02 else None
        self.spieler.mischen()
        self.zeitleiste_groesse()
        self.zeige_dauer()
        self.neu_zeichnen()
        self.knopf_stand()

    def knopf_stand(self):
        self.zurueck.set_sensitive(bool(self.p.zurueck))
        self.vor.set_sensitive(bool(self.p.vor))
        an = self.spieler.laeuft or self.spieler.warten
        self.abspielleiste.zeige(self.spieler.t, an)
        if an:
            self.abspielleiste.pegel.zeige(self.spieler.spitzen())
        else:
            self.abspielleiste.pegel.ausklingen()

    def zeige_dauer(self):
        """Länge der Auswahl und des ganzen Films."""
        a, gesamt = self.auswahl, dauer(self.p.gesamt)
        c = self.p.clip(a[1]) if a and a[0] == "clip" else None
        e = self.p.effekt(a[1]) if a and a[0] == "effekt" else None
        n = self.p.laenge_von(c) if c else sum(b - x for _c, x, b in self.p.abschnitte(e["von"], e["bis"])) if e else None
        if self.mehr:
            clips = self.gewaehlte()
            self.dauer.set_label(tr("{count} Clips, {dauer} von {gesamt}", count=len(clips), dauer=dauer(max(map(self.p.ende, clips)) - min(c['ab'] for c in clips)), gesamt=gesamt))
            return
        if n is None and self.bereich:
            self.dauer.set_label(tr("Bereich: {dauer} von {gesamt}", dauer=dauer(self.bereich[1] - self.bereich[0]), gesamt=gesamt))
            return
        self.dauer.set_label(tr("Länge: {gesamt}", gesamt=gesamt) if n is None else tr("Auswahl: {dauer} von {gesamt}", dauer=dauer(n), gesamt=gesamt))

    def nichts(self):
        """Esc: erst die Auswahl aufheben, dann den Bereich."""
        if not self.auswahl:
            self.bereich = None
        self.waehle(None)

    def spielen(self, tempo=1, stumm=False):
        if self.sprecher and not stumm:
            self.halt()
            return
        if self.spieler.laeuft or self.spieler.warten:
            self.halt()
            return
        if not self.p.clips:
            return
        self.spieler.start(tempo, stumm)
        if self.takt_nr is None:
            self.takt_nr = self.add_tick_callback(self.takt)
        self.knopf_stand()

    def halt(self):
        self.spieler.halt()
        self.knopf_stand()
        self.neu_zeichnen()
        if self.sprecher:                       # was auch immer angefasst wird, beendet das Einsprechen
            s, self.sprecher = self.sprecher, None
            s.ende()

    def einsprechen(self):
        """Nach 3 s läuft der Film stumm ab und das Mikrofon wird aufgenommen, bis man anhält oder der Film endet."""
        if self.sprecher:
            self.halt()
            return
        self.halt()
        if self.leer_gemeldet():
            return

        def zeige(n):
            self.zaehler.set_visible(n is not None)
            self.zaehler.set_label(str(n) if n else tr("● Aufnahme · Leertaste beendet"))
            self.zaehler.set_valign(Gtk.Align.CENTER if n else Gtk.Align.END)
            for name, an in (("countdown", bool(n)), ("sprecher", not n)):
                (self.zaehler.add_css_class if an else self.zaehler.remove_css_class)(name)

        def fertig(*werte):
            c = self.p.neue_sprache(*werte)
            self.waehle(("clip", c["nr"]))
            self.geaendert()
            self.baue_inspektor()

        def fehler(text):
            self.sprecher = None
            self.halt()
            self.melde(text)
            self.baue_inspektor()
        self.sprecher = Einsprechen(self, zeige, fertig, fehler)
        self.baue_inspektor()

    def takt(self, *_):
        if not (self.spieler.laeuft or self.spieler.warten):
            self.takt_nr = None
            return False
        weiter = self.spieler.takt()
        self.knopf_stand()
        self.leinwand.queue_draw()
        self.zeitleiste.kopf.queue_draw()
        self.inspektor.folge(True)
        self.sichtbar_halten()
        if not weiter:
            self.takt_nr = None
            if self.sprecher:
                self.halt()
        return weiter

    def sichtbar_halten(self):
        adj, x = self.rollen.get_hadjustment(), self.zeitleiste.x(self.spieler.t)
        if x > adj.get_value() + adj.get_page_size() - 20 or x < adj.get_value():
            adj.set_value(x - 60)

    def gehe(self, t):
        if self.sprecher:
            self.halt()
        self.spieler.gehe(t)
        self.knopf_stand()
        self.neu_zeichnen()

    def gewaehlter(self):
        """Der gewählte Clip oder Effekt oder None."""
        a = self.auswahl
        return a and (self.p.clip(a[1]) if a[0] == "clip" else self.p.effekt(a[1]))

    def gewaehlte(self):
        """Alle gewählten Clips, der zuletzt gewählte zuerst."""
        a = self.auswahl
        return [c for nr in (a[1], *self.mehr) if (c := self.p.clip(nr))] if a and a[0] == "clip" else []

    def alles_waehlen(self):
        if not self.p.clips:
            return
        c = (self.gewaehlte() or self.p.gestapelt()[::-1])[0]
        self.waehle(("clip", c["nr"]), mehr=[d["nr"] for d in self.p.clips if d is not c])

    def waehle(self, was, rauten=(), mehr=()):
        if hasattr(self, "leinwand") and self.leinwand.bilder.roh is not None:      # die Farbwahl für den Greenscreen ist damit abgebrochen
            self.leinwand.bilder.roh = None
            self.neu_zeichnen()
        neu = was != self.auswahl
        self.auswahl, self.rauten, self.mehr = was, sorted(rauten), list(mehr)
        if neu and was and was[0] == "effekt" and not self.spieler.laeuft:      # an den Effekt springen, wenn man ihn nicht sieht
            e = self.p.effekt(was[1])
            wo = self.p.abschnitte(e["von"], e["bis"])
            if wo and not any(a <= self.spieler.t < b for _c, a, b in wo):
                self.gehe((wo[0][1] + wo[0][2]) / 2)
        self.baue_inspektor()
        self.zeige_dauer()
        self.neu_zeichnen()

    # ---- Werkzeuge ----
    def werkzeug(self, art):
        self.halt()
        if art == "medien":
            self.medienfenster = Medienfenster(self)
            self.medienfenster.present(self)
            return
        if art == "teilen":
            self.teilen()
            return
        t = min(self.spieler.t, self.p.laenge - 0.01)
        if art == "text":
            c = self.p.neuer_text(t)
            self.waehle(("clip", c["nr"]))
            self.inspektor.reiter.set_active_name("text")
            self.textfeld.grab_focus()
            puffer = self.textfeld.get_buffer()
            puffer.select_range(*puffer.get_bounds())
        elif art == "hinweis":
            self.neuer_hinweis("pfeil", t)
        else:
            film, q = self.p.film_bei(t)
            if not film:
                self.melde(tr("An dieser Stelle ist keine Aufnahme."))
                return
            werte = {}
            if art == "zoom" and (o := self.zeiger.ort(q)):                 # dorthin, wo der Zeiger gerade ist
                a = self.p.aufnahme(q)
                werte = {"x": min(1, max(0, o[0] / a.b)), "y": min(1, max(0, o[1] / a.h))}
            self.quelle = q
            self.waehle(("effekt", self.p.neuer_effekt(art, t, **werte)["nr"]))
        self.geaendert()

    def pipette(self, c):
        """Der nächste Klick in die Vorschau wählt die Hintergrundfarbe; so lange ist der Clip unbearbeitet zu sehen."""
        self.halt()
        self.leinwand.bilder.roh = None if self.leinwand.bilder.roh == c["nr"] else c["nr"]
        if self.leinwand.bilder.roh is not None:
            self.melde(tr("Klicke in der Vorschau auf die Farbe, die verschwinden soll."))
        self.neu_zeichnen()

    def pipette_fertig(self, treffer):
        nr, self.leinwand.bilder.roh = self.leinwand.bilder.roh, None
        c, farbe = treffer
        if c and c["nr"] == nr:
            self.aendere(self.p.clip(nr), "gs_farbe", farbe)
            self.inspektor.fuelle()
        self.neu_zeichnen()

    def setze_marke(self):
        """Marke an die Abspielposition; auch während der Wiedergabe. Steht dort schon eine, wird sie benannt."""
        t = min(self.spieler.t, self.p.laenge)
        m = self.p.marke_bei(t)
        if not m:
            m = self.p.neue_marke(t)
            self.geaendert()
        if not self.spieler.laeuft:
            self.zeitleiste.benenne(m["nr"])

    def zur_marke(self, richtung):
        t = self.spieler.t
        ziele = [m["t"] for m in self.p.marken if (m["t"] - t) * richtung > 0.01]
        if ziele:
            self.gehe(min(ziele) if richtung > 0 else max(ziele))

    def neuer_untertitel(self):
        self.halt()
        c = self.p.neuer_untertitel(self.spieler.t)
        if not c:
            self.melde(tr("Hier ist kein Platz für einen Untertitel."))
            return
        self.waehle(("clip", c["nr"]))
        self.geaendert()
        self.gehe(c["ab"])
        self.inspektor.reiter.set_active_name("text")
        self.textfeld.grab_focus()
        puffer = self.textfeld.get_buffer()
        puffer.select_range(*puffer.get_bounds())

    def lade_untertitel(self, pfad):
        try:
            liste = untertitel.lies(Path(pfad).read_bytes())
        except OSError as e:
            self.melde(tr("Die Datei lässt sich nicht lesen: {strerror}", strerror=e.strerror))
            return
        self.halt()
        n = self.p.untertitel_laden(liste)
        if not n:
            self.melde(tr("In der Datei stehen keine Untertitel für diesen Film."))
            return
        self.waehle(None)
        self.geaendert()
        self.baue_inspektor()
        fehlt = len(liste) - n
        self.melde(tr("{n} Untertitel importiert.", n=n) + (tr(" {fehlt} lägen hinter dem Filmende.", fehlt=fehlt) if fehlt else ""))

    def untertitel_datei(self, sichern):
        """Dateiauswahl zum Laden oder Sichern als SRT."""
        self.halt()
        filt = Gtk.FileFilter(name=tr("Untertitel (SRT)") if sichern else tr("Untertitel (SRT, VTT)"))
        for endung in ("srt",) if sichern else ("srt", "vtt"):
            filt.add_suffix(endung)
        wahl = Gtk.FileDialog(title=tr("Nach SRT exportieren") if sichern else tr("Aus SRT importieren"), default_filter=filt)
        if sichern:
            wahl.set_initial_name(self.p.name + ".srt")

        def gewaehlt(d, ergebnis):
            try:
                pfad = Path((d.save_finish if sichern else d.open_finish)(ergebnis).get_path())
            except GLib.Error:
                return
            if not sichern:
                self.lade_untertitel(pfad)
                return
            try:
                (pfad if pfad.suffix.lower() == ".srt" else pfad.with_name(pfad.name + ".srt")).write_text(untertitel.schreibe(self.p.untertitel()))
                self.melde(tr("Untertitel exportiert."))
            except OSError as e:
                self.fehler(tr("Sichern fehlgeschlagen"), e.strerror)
        (wahl.save if sichern else wahl.open)(self, None, gewaehlt)

    def neuer_hinweis(self, form, t=None):
        """Neuer Pfeil, Rahmen usw.; er zeigt dorthin, wo der Zeiger gerade ist."""
        self.halt()
        t = min(self.spieler.t, self.p.laenge - 0.01) if t is None else t
        wo = (0.5, 0.5)
        film, q = self.p.film_bei(t)
        if film and (o := self.zeiger.ort(q)):
            B, H = self.p.breite, self.p.hoehe
            f, zx, zy = zoom(self.p.effekte_bei(q), q)
            x, y, b, h = bildkasten(film, B, H)
            a = self.p.aufnahme(q)
            ziel = (x + ((o[0] / a.b - zx) * f + 0.5) * b) / B, (y + ((o[1] / a.h - zy) * f + 0.5) * h) / H
            wo = ziel if all(0.03 < z < 0.97 for z in ziel) else wo
        c = self.p.neuer_hinweis(t, form, *wo)
        self.waehle(("clip", c["nr"]))
        self.geaendert()

    def teilen(self):
        """Den gewählten Clip teilen; ohne Auswahl die Aufnahme, sonst den vordersten Clip an dieser Stelle."""
        t, a = self.spieler.t, self.auswahl
        c = self.p.clip(a[1]) if a and a[0] == "clip" else None
        if not c or not c["ab"] < t < self.p.ende(c):
            c = self.p.film_bei(t)[0] or next(iter(self.p.sichtbare(t)[::-1]), None) or \
                next((d for d in self.p.clips if d["ab"] < t < self.p.ende(d)), None)
        if not self.frei(c):
            return
        neu = c and self.p.teilen(c, t)
        if not neu:
            self.melde(tr("Hier lässt sich nichts teilen."))
            return
        self.waehle(("clip", neu["nr"]))
        self.geaendert()

    # ---- Medien ----
    def eigene_datei(self):
        def gewaehlt(dialog, ergebnis):
            try:
                datei = dialog.open_finish(ergebnis)
            except GLib.Error:
                return
            pfad = Path(datei.get_path())
            self.medium_holen(lambda _f: pfad, pfad.stem)
        Gtk.FileDialog(title=tr("Datei öffnen")).open(self, None, gewaehlt)

    def abgelegt(self, _ziel, liste, _x, _y):
        for d in liste.get_files():
            if d.get_path():
                pfad = Path(d.get_path())
                self.medium_holen(lambda _f, p=pfad: p, pfad.stem)
        return True

    def medium_holen(self, quelle, titel, angabe=None, herkunft=None):
        """Laden und umwandeln im Hintergrund, dann an der Stelle einfügen, an der die Abspielposition beim Auswählen stand."""
        t = min(self.spieler.t, self.p.laenge)
        meldung = neuer_hinweis(tr("„{value}“ wird vorbereitet …", value=titel[:40]), 0)
        self.meldungen.add_toast(meldung)
        self.holt += 1

        ab = []
        meldung.set_button_label(tr("Abbrechen"))
        meldung.connect("button-clicked", ab.append)

        def fortschritt(p, n):
            if ab or self.geschlossen:
                raise frei.Abgebrochen
            GLib.idle_add(lambda: meldung.set_title(tr("„{value}“ wird geladen: {round} % von {mb} MB", value=titel[:40], round=round(p * 100), mb=max(1, round(n / 1e6)))))

        def vorbereitet(p):
            if ab or self.geschlossen:
                raise frei.Abgebrochen
            self.wandelt.add(threading.current_thread())
            if p:
                GLib.idle_add(lambda: meldung.set_title(tr("„{value}“ wird vorbereitet: {round} %", value=titel[:40], round=round(p * 100))))

        def fertig(daten, fehler):
            self.holt -= 1
            meldung.dismiss()
            if ab and daten:                    # erst beim Umwandeln abgebrochen; die Fassung im Projekt ist neu angelegt und noch nirgends benutzt
                rest = self.p.ordner / "medien" / daten["datei"]
                shutil.rmtree(rest) if rest.is_dir() else rest.unlink(missing_ok=True)
            if self.geschlossen or ab:
                return False
            if fehler:
                self.fehler(tr("Das Medium ließ sich nicht einsetzen"), fehler)
                return False
            traege = daten.pop("traege", False)
            daten.update(titel=titel)
            if angabe:
                daten["quelle"] = angabe
            if herkunft:                        # nur fürs Projekt, nie im Quellenhinweis des Films
                daten["herkunft"] = herkunft
            self.schnitt_ende(False)
            self.halt()
            c = self.p.neues_medium(t, daten)
            self.gehe(t)
            self.waehle(("clip", c["nr"]))
            self.geaendert()
            if traege:
                try:
                    (self.p.ordner / "medien" / (daten["datei"] + ".traege")).touch()
                except OSError:
                    traceback.print_exc()
                self.reiche_nach()
            return False

        def arbeit():
            try:
                daten, fehler = uebernehmen(self.p, quelle(fortschritt), vorbereitet), None
            except Exception as e:
                daten, fehler = None, str(e) or type(e).__name__
            self.wandelt.discard(threading.current_thread())
            GLib.idle_add(fertig, daten, fehler)
            frei.raeume_auf()
            medienserver.raeume_auf()
        threading.Thread(target=arbeit, daemon=True).start()

    def reiche_nach(self):
        """Träge Videos sind schon im Projekt und haben eine Marke „….traege“ daneben. Eins nach dem anderen bekommt im Hintergrund die Fassung, in der das
        Springen schnell geht; die Marke übersteht Schließen, Umziehen und Kopieren. Klappt es nicht, bleibt alles, wie es ist."""
        ordner = self.p.ordner
        marke = next((m for m in sorted((ordner / "medien").glob("*.traege")) if m not in self.versucht and m.with_suffix("").exists()), None)
        if self.reicht_nach or self.geschlossen or not marke:
            return False
        self.versucht.add(marke)
        self.reicht_nach = True
        datei = marke.with_suffix("")
        vorbei = lambda: self.geschlossen or self.p.ordner != ordner        # nach einem Umzug beginnt es dort von vorn

        def weiter(_p):
            if vorbei():
                raise frei.Abgebrochen

        def fertig(neu):
            if neu and not vorbei() and (self.spieler.laeuft or self.kopie and not self.kopie["fertig"]):
                return True                                 # gleich noch einmal: erst, wenn niemand liest
            self.reicht_nach = False
            try:
                if neu and vorbei():
                    neu.unlink(missing_ok=True)
                elif neu:
                    neu.replace(datei)
                    marke.unlink(missing_ok=True)
                    self.leinwand.bilder.zu()
                    self.zeitleiste.bilder.fertig.pop((datei, 0), None)     # mit mehr Schlüsselbildern werden auch die kleinen Bilder genauer
                    self.zeitleiste.queue_draw()
                    self.neu_zeichnen()
            except OSError:
                traceback.print_exc()
            self.reiche_nach()
            return False

        def arbeit():
            neu = None
            self.wandelt.add(threading.current_thread())
            try:
                neu = reiche_nach(datei, weiter)
            except Exception:
                if not vorbei():
                    traceback.print_exc()
            self.wandelt.discard(threading.current_thread())
            GLib.idle_add(lambda: fertig(neu) and GLib.timeout_add(500, fertig, neu) and False)
        threading.Thread(target=arbeit, daemon=True).start()
        return False

    reicht_nach = False
    geschlossen = False
    kopie = None                                # läuft gerade „Sichern unter …“: {"ab": abbrechen, …}
    holt = 0                                    # Medien, die gerade in den Projektordner kommen

    def markiere(self, anfang):
        """I und O: Anfang oder Ende des Bereichs an die Abspielposition setzen."""
        t = min(self.spieler.t, self.p.laenge)
        a, b = self.bereich or (0.0, self.p.laenge)
        a, b = (t, b if b > t else self.p.laenge) if anfang else (a if a < t else 0.0, t)
        self.waehle(None)                                   # Entf meint jetzt den Bereich
        self.bereich = (a, b) if b - a > 0.02 else None
        self.zeige_dauer()
        self.neu_zeichnen()

    def kuerzen(self, links):
        """W und E: Anfang oder Ende der gewählten Clips an die Abspielposition; ohne Auswahl der Aufnahme dort."""
        t = self.spieler.t
        clips = [c for c in self.gewaehlte() if self.p.teilbar(c, t)] or [c for c in (self.p.film_bei(t)[0],) if c and not self.auswahl]
        clips = [c for c in clips if self.p.teilbar(c, t)]
        if not clips:
            self.melde(tr("Hier lässt sich nichts kürzen."))
            return
        if not self.frei(*clips):
            return
        self.halt()
        self.p.merken()
        fertig = set()
        for c in clips:
            mit = [d for d in self.p.kante(c, links) if d["nr"] not in fertig]
            if c["nr"] not in fertig and mit:
                self.p.kuerzen_roh({d["nr"]: dict(d) for d in mit}, t - (c["ab"] if links else self.p.ende(c)), links)
            fertig |= {d["nr"] for d in mit}
        self.geaendert()
        self.baue_inspektor()

    def spulen(self, richtung):
        """J und L: rückwärts oder vorwärts, jeder weitere Druck doppelt so schnell; K hält an."""
        s = self.spieler
        jetzt = s.tempo if s.laeuft or s.warten else 0
        tempo = 0 if not richtung else max(-8, min(8, jetzt * 2)) if jetzt * richtung > 0 else richtung
        t = s.t
        self.halt()
        if tempo:
            s.t = t
            self.spielen(tempo)

    def kopieren(self, ausschneiden=False):
        if self.rauten:
            if not ausschneiden:
                self.rauten_kopieren()
            return
        clips = self.gewaehlte()
        if not clips:
            return
        if ausschneiden and not self.frei(*clips):
            return
        kopie = "clips", self.p.kopiere(clips), copy.deepcopy(clips[0])
        if ausschneiden and not self.p.loeschen(clips, True):
            self.melde(tr("Der letzte Clip bleibt erhalten."))
            return
        self.kopiert = kopie
        if ausschneiden:
            self.waehle(None)
            self.geaendert()
        n = len(clips)
        if n == 1:
            self.melde(tr("Clip ausgeschnitten.") if ausschneiden else tr("Clip kopiert."))
        else:
            self.melde(tr("{n} Clips ausgeschnitten.", n=n) if ausschneiden else tr("{n} Clips kopiert.", n=n))

    def einfuegen(self):
        if not self.kopiert:
            return
        if self.kopiert[0] == "rauten":
            self.rauten_einfuegen()
            return
        self.halt()
        neu = self.p.einfuegen(self.kopiert[1], self.spieler.t)
        self.waehle(("clip", neu[0]["nr"]), mehr=[c["nr"] for c in neu[1:]])
        self.geaendert()

    def einstellungen_einfuegen(self):
        """Aussehen, Ton und Bewegung des kopierten Clips auf die gewählten übertragen."""
        ziele = self.gewaehlte()
        if not self.kopiert or self.kopiert[0] != "clips" or not ziele:
            self.melde(tr("Kopiere erst einen Clip und wähle dann die Ziele."))
            return
        if not self.frei(*ziele):
            return
        self.halt()
        self.p.uebertragen(self.kopiert[2], ziele)
        self.rauten = []
        self.geaendert()
        self.baue_inspektor()

    def loeschen(self, luecke=False):
        a = self.auswahl
        if not a and self.bereich:
            self.halt()
            if not self.p.bereich_loeschen(*self.bereich, luecke):
                self.melde(tr("Der letzte Clip bleibt erhalten."))
                return
            t = self.bereich[0]
            self.bereich = None
            self.geaendert()
            self.gehe(t)
            return
        if not a or not self.frei(self.gewaehlter(), *self.gewaehlte()):
            return
        self.halt()
        if self.rauten:
            self.rauten_loeschen()
            return
        if a[0] == "clip":
            if not self.p.loeschen(self.gewaehlte(), luecke):
                self.melde(tr("Der letzte Clip bleibt erhalten."))
                return
        else:
            self.p.effekt_loeschen(a[1])
        self.waehle(None)
        self.geaendert()

    def klicks_freigeben(self):
        """Regel für Maus und Trackpad einrichten; das System fragt nach dem Passwort."""
        def fertig(prozess, ergebnis):
            try:
                gut = prozess.wait_check_finish(ergebnis)
            except GLib.Error:
                gut = False
            self.melde(tr("Freigegeben. Neue Aufnahmen enthalten Klicks.") if gut else tr("Maus und Trackpad sind weiter gesperrt."))
            self.baue_inspektor()
        try:
            Gio.Subprocess.new(["pkexec", "sh", "-c", 'install -m 644 "$1" /etc/udev/rules.d/ && udevadm control --reload && '
                                "udevadm trigger --settle --subsystem-match=input --action=change", "liflow", str(umgebung.KLICKREGEL)],
                               Gio.SubprocessFlags.NONE).wait_check_async(None, fertig)
        except GLib.Error as e:
            self.fehler(tr("LiFlow hat keinen Zugriff bekommen"), e.message)

    def uebergang(self, c, links, art, fuer=0.5):
        if not self.frei(c, (self.p.davor if links else self.p.danach)(c, 0.02)):
            return
        self.halt()
        if not self.p.uebergang_setzen(c, links, art, fuer):
            self.melde(tr("Zum Überlappen fehlt Material. Nur dieser Clip blendet."))
        self.geaendert()
        self.baue_inspektor()

    def frei(self, *clips):
        """Dürfen diese Clips und alles Verbundene geändert werden? Sonst eine Meldung."""
        if any(c.get("fest") for d in clips if d and "spur" in d for c in self.p.verbunden(d)):
            self.melde(tr("Der Clip ist gesperrt."))
            return False
        return True

    def sperren(self):
        """Gewählte Clips sperren; sind alle gesperrt, wieder freigeben."""
        clips = self.gewaehlte()
        if clips:
            self.halt()
            self.p.merken()
            fest = not all(c.get("fest") for c in clips)
            for c in clips:
                if fest:
                    c["fest"] = True
                else:
                    c.pop("fest", None)
            self.geaendert()
            self.baue_inspektor()

    def rueckwaerts(self, c, an=None):
        if self.frei(c):
            self.halt()
            self.p.merken()
            self.p.rueckwaerts_roh(c, not c.get("rueck") if an is None else an)
            self.geaendert()
            self.baue_inspektor()

    def weitere_aufnahme(self, ordner, t):
        """Eine eben beendete Aufnahme an der Stelle t in dieses Projekt setzen."""
        self.halt()
        c = self.p.aufnahme_einfuegen(ordner, t)
        self.waehle(("clip", c["nr"]))
        self.geaendert()
        self.gehe(t)

    def standbild(self):
        """An der Abspielposition 2 s anhalten: der gewählte Clip, sonst die Aufnahme dort."""
        t, c = self.spieler.t, self.gewaehlter()
        if not c or "spur" not in c or not c["ab"] <= t <= self.p.ende(c):
            c = self.p.film_bei(t)[0]
        if not self.frei(c):
            return
        self.halt()
        neu = c and self.p.standbild(c, t)
        if not neu:
            self.melde(tr("Hier gibt es kein Bild zum Anhalten."))
            return
        self.waehle(("clip", neu["nr"]))
        self.geaendert()

    def ton_abtrennen(self, c):
        if self.frei(c):
            self.halt()
            neu = self.p.ton_abtrennen(c)
            self.waehle(("clip", neu["nr"]))
            self.geaendert()

    # ---- Keyframes ----
    def springe(self, e, q):
        """Abspielposition auf eine Zeit des Clips oder Effekts setzen, auf das nächstgelegene Vorkommen."""
        wo = self.p.stellen(e, min(q, e["bis"] - 0.001))
        if wo:
            self.halt()
            self.gehe(min(wo, key=lambda t: abs(t - self.spieler.t)))

    def bewegen(self):
        e = self.gewaehlter()
        if e and self.p.liegt_an(e, self.spieler.t):
            self.bewegung(e)
        else:
            self.melde(tr("Wähle einen Clip am Abspielzeiger."))

    def raute(self, e, werte):
        """Keyframe mit allen Werten an der Abspielposition setzen oder, wenn dort einer ist, löschen. werte: Namen, die auf jeden Fall dazugehören"""
        if not self.frei(e):
            return
        self.halt()
        self.p.merken()
        q = self.p.schreibstelle(e, self.spieler.t)
        if da := [n for n in e.get("kf", {}) if bewegung.bei(e, n, q)]:
            for n in da:
                bewegung.loesche(e, n, q)
        else:
            self.p.halte(e, q, auch=werte)
        self.rauten = []
        self.geaendert()

    def bewegung(self, e, zurueck=False):
        """Anfang und Ende einer Bewegung ab der Abspielposition anlegen und ans Ende springen; dort stellt man nur noch das Ziel ein.
        zurueck: zum Stand vor der letzten Bewegung."""
        if not self.frei(e):
            return
        p, q = self.p, self.p.schreibstelle(e, self.spieler.t)
        ziel = bewegung.davor(e, q) if zurueck else {}
        if zurueck and not ziel:
            self.melde(tr("Vor dieser Stelle bewegt sich nichts."))
            return
        tempo = e.get("tempo", 1.0)
        b = min(e["bis"], q + tempo)                        # eine Sekunde, am Ende des Clips kürzer
        a = max(e["von"], min(q, b - 0.25 * tempo))
        self.halt()
        p.merken()
        jetzt = p.zur_zeit(e, self.spieler.t)
        p.halte(e, a, b)
        for n in e["kf"]:
            bewegung.beginne(e, n, a, b, wert(jetzt, n) if "spur" in e else jetzt[n])
            if n in ziel:
                bewegung.setze(e, n, b, ziel[n])
        self.kurve_fuer = None
        self.rauten = [b]
        self.springe(e, b)
        self.geaendert()
        self.baue_inspektor()

    def rauten_loeschen(self):
        e = self.gewaehlter()
        self.p.merken()
        for t in self.rauten:
            for n in list(e.get("kf", {})):
                bewegung.loesche(e, n, t)
        self.rauten = []
        self.geaendert()

    def rauten_kopieren(self):
        e = self.gewaehlter()
        if e and self.rauten:
            e = dict(e)
            self.p.halte(e)
            self.kopiert = "rauten", bewegung.kopiere(e, self.rauten, e.get("tempo", 1.0))
            self.melde(tr("Keyframe kopiert.") if len(self.rauten) == 1 else tr("{count} Keyframes kopiert.", count=len(self.rauten)))

    def rauten_einfuegen(self):
        """Ab der Abspielposition in den gewählten Clip oder Effekt; was er nicht kennt oder nicht mehr hineinpasst, entfällt."""
        e = self.gewaehlter()
        if not e or not self.p.liegt_an(e, self.spieler.t):
            self.melde(tr("Wähle einen Clip am Abspielzeiger."))
            return
        self.halt()
        ab, geht = self.p.schreibstelle(e, self.spieler.t), self.p.beweglich(e)
        neu = [(n, ab + d * e.get("tempo", 1.0), w, k) for n, liste in self.kopiert[1].items() if n in geht for d, w, k in liste]
        neu = [x for x in neu if x[1] <= e["bis"] + 1e-6]
        if not neu:
            self.melde(tr("Diese Keyframes passen nicht zum Clip."))
            return
        if not self.frei(e):
            return
        self.p.merken()
        namen = {n: 0 for n, *_x in neu}
        self.p.halte(e, auch=namen)
        for name in namen:
            bewegung.fuege_ein(e, name, [x[1:] for x in neu if x[0] == name])
        self.p.halte(e)
        self.rauten = [t for t in bewegung.zeiten(e) if any(abs(t - x[1]) < bewegung.GLEICH for x in neu)]
        self.geaendert()

    def widerrufen(self, zurueck=True):
        self.halt()
        if self.p.widerrufen() if zurueck else self.p.wiederholen():
            self.letzte_aenderung = None
            a, da = self.auswahl, [c["nr"] for c in self.gewaehlte()]           # was es noch gibt, bleibt gewählt
            if a and a[0] == "clip":
                self.waehle(("clip", da[0]) if da else None, mehr=da[1:])
            else:
                self.waehle(a if self.gewaehlter() else None)
            self.geaendert(sichern=False)

    def taste(self, _c, wert, _code, mod):
        fokus = self.get_focus()
        if mod & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SUPER_MASK) and Gdk.keyval_to_lower(wert) == Gdk.KEY_s and \
                not self.get_visible_dialog() and not self.vor_schnitt:        # auch mitten im Schreiben eines Textes
            self.sichern_unter() if mod & Gdk.ModifierType.SHIFT_MASK else self.sichern()
            return True
        if isinstance(fokus, (Gtk.Text, Gtk.TextView)) or self.get_visible_dialog():
            if wert == Gdk.KEY_Escape and isinstance(fokus, (Gtk.TextView, Gtk.Text)):
                self.leinwand.grab_focus()
                self.set_focus(None)
                return True
            return False
        if self.vor_schnitt:
            if wert in (Gdk.KEY_Escape, Gdk.KEY_Return, Gdk.KEY_KP_Enter):
                self.schnitt_ende(wert != Gdk.KEY_Escape)
            return True
        strg = bool(mod & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SUPER_MASK))
        gross = bool(mod & Gdk.ModifierType.SHIFT_MASK)
        k = Gdk.keyval_name(Gdk.keyval_to_lower(wert))
        if strg:
            tat = {"z": lambda: self.widerrufen(not gross), "c": self.kopieren, "x": lambda: self.kopieren(True),
                   "v": self.einstellungen_einfuegen if gross else self.einfuegen, "a": self.alles_waehlen,
                   "e": self.export_dialog, "w": self.close,
                   "r": (lambda: self.get_application().zeige_start(self)) if gross else None}.get(k)       # Strg+N gilt in der ganzen App
        else:
            tat = {"space": self.spielen, "Delete": lambda: self.loeschen(gross), "BackSpace": lambda: self.loeschen(gross),
                   "Left": lambda: self.gehe(self.spieler.t - (1 if gross else 1 / self.p.werte["fps"])),
                   "Right": lambda: self.gehe(self.spieler.t + (1 if gross else 1 / self.p.werte["fps"])),
                   "Home": lambda: self.gehe(0), "End": lambda: self.gehe(self.p.gesamt),
                   "u": self.neuer_untertitel, "n": self.setze_marke, "comma": lambda: self.zur_marke(-1), "period": lambda: self.zur_marke(1), "Escape": self.nichts, "b": self.bewegen, "w": lambda: self.kuerzen(True), "e": lambda: self.kuerzen(False),
                   "i": lambda: self.markiere(True), "o": lambda: self.markiere(False),
                   "j": lambda: self.spulen(-1), "k": lambda: self.spulen(0), "l": lambda: self.spulen(1),
                   **{w[3].lower(): (lambda a=w[0]: self.werkzeug(a)) for w in WERKZEUGE}}.get(k)
        if tat:
            tat()
            return True
        return False

    def melde(self, text):
        if self.meldung:                        # die neue zählt, alte stauen sich nicht
            self.meldung.dismiss()
        self.meldung = neuer_hinweis(text, 3)
        self.meldungen.add_toast(self.meldung)

    # ---- Einstellungen rechts ----
    def aendere(self, ziel, name, wert):
        if ziel.get("fest") and name != "marke":
            self.melde(tr("Der Clip ist gesperrt."))
            self.inspektor.folge()
            return
        bewegt = self.p.bewegt(ziel, name)
        if bewegt:                              # die Abspielposition bestimmt, welcher Keyframe gemeint ist
            self.halt()
        jetzt = self.p.zur_zeit(ziel, self.spieler.t) if bewegt else ziel
        if name in jetzt and jetzt[name] == wert:
            return
        marke = (id(ziel), name, self.spieler.t if bewegt else None)
        jetzt = GLib.get_monotonic_time()
        if not self.letzte_aenderung or self.letzte_aenderung[0] != marke or jetzt - self.letzte_aenderung[1] > 1500000:
            self.p.merken()                 # ein Zug am Regler = ein Schritt beim Widerrufen
        self.letzte_aenderung = marke, jetzt
        if name == "tempo":
            self.p.tempo_roh(ziel, wert)
        else:
            self.p.schreibe(ziel, name, wert, self.spieler.t)
        self.geaendert()

    def baue_inspektor(self):
        self.inspektor.zeige()

    @property
    def textfeld(self):
        return self.inspektor.textfeld

    # ---- Umbenennen, Export, Schließen ----
    def umbenennen(self, *_):
        if self.titel.get_editing():
            return
        name = self.titel.get_text().strip().replace("/", "-").lstrip(".")
        ziel = self.p.ordner.with_name(name + ".liflow")
        if not name or name == self.p.name:
            self.titel.set_text(self.p.name)
            return
        if self.beschaeftigt():
            self.titel.set_text(self.p.name)
            return
        try:
            if ziel.exists():
                raise OSError(0, tr("Dieser Name ist schon vergeben."))
            self.p.ordner.rename(ziel)
        except OSError as e:
            self.melde(ablegen.grund(e))
            self.titel.set_text(self.p.name)
            return
        self.umgezogen(ziel)

    def umgezogen(self, ordner):
        """Das Projekt liegt jetzt dort und trägt einen selbst gewählten Namen."""
        self.p.umgezogen(ordner)
        self.p.benannt = True
        ablegen.merke(ordner)
        self.leinwand.bilder.zu()           # merkt sich Pfade
        self.zeitleiste.neue_pfade()
        self.spieler.kennung = None         # der Mischer könnte mitten im Lesen gewesen sein
        self.titel.set_text(self.p.name)
        self.set_title(self.p.name)
        self.set_focus(None)
        self.geaendert()
        self.versucht.clear()
        self.reiche_nach()

    # ---- Sichern und Öffnen ----
    def projektmenue(self):
        for name, tat in (("sichern", self.sichern), ("sichern-unter", self.sichern_unter), ("zeigen", self.ordner_zeigen)):
            a = Gio.SimpleAction.new(name, None)
            a.connect("activate", lambda _a, _p, tat=tat: tat())
            self.add_action(a)

        def teil(*eintraege):
            m = Gio.Menu()
            for titel, aktion, taste in eintraege:
                i = Gio.MenuItem.new(titel, aktion)
                if taste:                       # nur zur Anzeige; die Tasten selbst nimmt taste() an
                    i.set_attribute_value("accel", GLib.Variant("s", taste))
                m.append_item(i)
            return m
        oben = teil((tr("Öffnen …"), "app.waehlen", None))
        oben.append_submenu(tr("Letzte Projekte"), self.letzte)
        menue = Gio.Menu()
        for m in (oben, teil((tr("Sichern"), "win.sichern", "<Control>s"), (tr("Sichern unter …"), "win.sichern-unter", "<Shift><Control>s")),
                  teil((tr("Projektordner zeigen"), "win.zeigen", None))):
            menue.append_section(None, m)
        return menue

    def fuelle_letzte(self):
        self.letzte.remove_all()
        for o in [o for o in ablegen.letzte() if o != self.p.ordner][:10]:
            i = Gio.MenuItem.new(o.name.removesuffix(".liflow").replace("_", "__"), None)
            i.set_action_and_target_value("app.oeffnen", GLib.Variant("s", str(o)))
            self.letzte.append_item(i)

    def ordner_zeigen(self):
        Gtk.FileLauncher.new(Gio.File.new_for_path(str(self.p.ordner))).open_containing_folder(self, None, None)

    def beschaeftigt(self):
        """Solange etwas in den Projektordner geschrieben wird, bleibt er, wo er ist."""
        ziel = self.get_application().ziel
        if self.sprecher or ziel and ziel[0] is self:
            self.melde(tr("Beende zuerst die Aufnahme."))
        elif self.holt:
            self.melde(tr("Warte, bis das Medium eingesetzt ist."))
        else:
            return False
        return True

    NOCHMAL = 5                                                 # Sekunden

    def folge_sichern(self):
        """Der Hinweis steht, solange der letzte Stand nicht gesichert ist, und LiFlow versucht es von selbst weiter."""
        warum = self.p.ungesichert
        if warum == "voll":
            text = tr("Der Speicher ist voll. Deine letzten Änderungen sind noch nicht gesichert. Gib Speicherplatz frei und lass {app} so lange offen.", app="LiFlow")
        elif warum == "ordner":
            text = tr("Der Ordner für „{name}“ ist nicht mehr da. Deine letzten Änderungen sind noch nicht gesichert.", name=self.p.name)
        else:
            text = tr("Deine letzten Änderungen lassen sich gerade nicht sichern. Lass {app} offen und versuch es noch einmal.", app="LiFlow")
        if warum:
            self.hinweisleiste.set_title(text)
            self.hinweisleiste.set_button_label(tr("Noch einmal") if warum == "anders" else None)
        self.hinweisleiste.set_revealed(bool(warum))
        if warum and not self.nochmal and not self.geschlossen:
            def versuche():
                if not self.geschlossen and not self.p.sichern():
                    return True
                self.nochmal = 0
                return False
            self.nochmal = GLib.timeout_add_seconds(self.NOCHMAL, versuche)

    def sage_geholt(self):
        """Die neueste Datei war beschädigt: sagen, von wann der geöffnete Stand ist."""
        if self.p.geholt:
            self.fehler(tr("„{name}“ war beschädigt.", name=self.p.name),
                        tr("{app} hat den letzten guten Stand geöffnet, von {moment}. Was danach kam, fehlt.", app="LiFlow", moment=zeitpunkt(self.p.geholt)))
            self.p.geholt = None

    def frage_schliessen(self):
        d = self.dialog = Adw.AlertDialog(heading=tr("{app} trotzdem schließen?", app="LiFlow"),
                                          body=tr("Die letzten Änderungen an „{name}“ sind noch nicht gesichert und gehen dabei verloren.", name=self.p.name))
        d.add_response("offen", tr("Offen lassen"))
        d.add_response("zu", tr("Trotzdem schließen"))
        d.set_response_appearance("zu", Adw.ResponseAppearance.DESTRUCTIVE)
        d.set_default_response("offen")
        d.set_close_response("offen")

        def antwort(_d, a):
            if a == "zu":
                self.trotzdem = True
                GLib.idle_add(lambda: self.close() and False)      # erst ist die Frage zu, dann das Fenster
        d.connect("response", antwort)
        d.present(self)

    def sichern(self):
        """Sofort sichern. Trägt das Projekt noch den Namen, den LiFlow ihm gab, einmal nach Name und Ort fragen."""
        if self.titel.get_editing():
            self.titel.stop_editing(True)
        try:
            self.p.sichern(streng=True)
        except OSError as e:
            self.fehler(tr("Sichern fehlgeschlagen"), ablegen.grund(e))
            return
        if self.p.benannt or not ablegen.VON_SELBST.fullmatch(self.p.name):
            self.melde(tr("Gesichert"))
        elif not self.beschaeftigt():
            self.frage_ablage(False)

    def sichern_unter(self):
        if not self.beschaeftigt():
            self.frage_ablage(True)

    def frage_ablage(self, kopie):
        """Name und Ort. kopie: Das Projekt bleibt, wie es ist, und es geht in der Kopie weiter; sonst zieht es um."""
        self.halt()
        d = self.dialog = Adw.AlertDialog(heading=tr("Sichern unter …") if kopie else tr("Projekt sichern"),
                                          body=tr("Legt eine vollständige Kopie an und arbeitet darin weiter.") if kopie else "")
        ort = [self.p.ordner.parent]
        gruppe = Adw.PreferencesGroup()
        d.name = Adw.EntryRow(title=tr("Name"), text=self.p.name, activates_default=True)
        wo = Adw.ActionRow(title=tr("Ort"), subtitle_lines=1, activatable=True)
        wo.add_suffix(Gtk.Image(icon_name="folder-open-symbolic"))
        hinweis = Gtk.Label(wrap=True, xalign=0, visible=False, margin_top=8)
        hinweis.add_css_class("error")
        gruppe.add(d.name)
        gruppe.add(wo)
        kasten = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        kasten.append(gruppe)
        kasten.append(hinweis)
        d.set_extra_child(kasten)
        d.add_response("nein", tr("Abbrechen"))
        d.add_response("ja", tr("Sichern"))
        d.set_response_appearance("ja", Adw.ResponseAppearance.SUGGESTED)
        d.set_default_response("ja")
        d.set_close_response("nein")

        def ziel():
            return ort[0] / (ablegen.dateiname(d.name.get_text()) + ".liflow")

        def pruefe(*_):
            wo.set_subtitle(GLib.markup_escape_text(str(ort[0]).replace(str(Path.home()), "~", 1)))
            leer = not ablegen.dateiname(d.name.get_text())
            vergeben = not leer and ziel().exists() and (kopie or ziel() != self.p.ordner)
            hinweis.set_label(tr("Dieser Name ist schon vergeben."))
            hinweis.set_visible(vergeben)
            d.set_response_enabled("ja", not leer and not vergeben)

        def setze_ort(pfad):
            innen = ablegen.projekt_zu(pfad)        # nicht in ein Projekt hinein
            ort[0] = innen.parent if innen else Path(pfad)
            pruefe()
        d.setze_ort = setze_ort

        def waehlen(*_):
            wahl = Gtk.FileDialog(title=tr("Ort"), initial_folder=Gio.File.new_for_path(str(ort[0])))

            def gewaehlt(w, ergebnis):
                try:
                    pfad = w.select_folder_finish(ergebnis).get_path()
                except GLib.Error:
                    return
                if pfad:
                    setze_ort(pfad)
            wahl.select_folder(self, None, gewaehlt)
        wo.connect("activated", waehlen)
        d.name.connect("changed", pruefe)
        pruefe()
        d.connect("response", lambda _d, a: a == "ja" and self.lege_ab(ziel(), kopie))
        d.present(self)
        d.name.grab_focus()

    def lege_ab(self, ziel, kopie):
        """Umbenennen geht sofort; eine Kopie und der Umzug auf einen anderen Datenträger laufen mit Fortschritt im Hintergrund."""
        alt = self.p.ordner
        try:
            self.p.sichern(streng=True)
            if not kopie:
                if ziel != alt:
                    if ziel.exists():
                        raise OSError(0, tr("Dieser Name ist schon vergeben."))
                    alt.rename(ziel)
                self.umgezogen(ziel)
                self.melde(tr("Gesichert"))
                return
        except OSError as e:
            if e.errno != errno.EXDEV:              # anderer Datenträger: kopieren
                self.fehler(tr("Sichern fehlgeschlagen"), ablegen.grund(e))
                return
        balken = Gtk.ProgressBar(show_text=True)
        d = self.dialog = Adw.AlertDialog(heading=tr("Projekt wird gesichert …"), extra_child=balken)
        d.add_response("nein", tr("Abbrechen"))
        d.set_close_response("nein")
        zustand = self.kopie = {"ab": False, "fertig": False}
        app = self.get_application()
        app.halte()                         # auch wenn das Fenster zugeht, wird noch aufgeräumt

        def antwort(*_):
            zustand["ab"] = not zustand["fertig"]
        d.connect("response", antwort)

        def ende(fehler):
            zustand["fertig"] = True
            app.lass()
            d.force_close()
            if self.geschlossen or isinstance(fehler, ablegen.Abgebrochen):
                return False
            if fehler:
                self.fehler(tr("Sichern fehlgeschlagen"), ablegen.grund(fehler) if isinstance(fehler, OSError) else str(fehler))
                return False
            unberuehrt = self.p.unberuehrt()
            self.umgezogen(ziel)
            if unberuehrt:
                Projekt(alt).entferne_unberuehrtes()
            elif not kopie and not in_papierkorb(alt):
                self.melde(tr("Gesichert. Das bisherige Projekt ließ sich nicht in den Papierkorb legen."))
                return False
            self.melde(tr("Gesichert"))
            return False

        def arbeit():
            stand = [-1]

            def fortschritt(p):
                if int(p * 100) != stand[0]:
                    stand[0] = int(p * 100)
                    GLib.idle_add(lambda: balken.set_fraction(p) and False)
            try:
                ablegen.kopiere(alt, ziel, fortschritt, lambda: zustand["ab"])
                fehler = None
            except Exception as e:
                fehler = e
            GLib.idle_add(ende, fehler)
        threading.Thread(target=arbeit, daemon=True).start()
        d.present(self)

    def leer_gemeldet(self):
        if not self.p.clips:
            self.melde(tr("Das Projekt ist noch leer."))
        return not self.p.clips

    def export_dialog(self):
        self.halt()
        if self.leer_gemeldet():
            return
        d = Adw.Dialog(title=tr("Exportieren"), content_width=400)
        gruppe = Adw.PreferencesGroup()

        def liste(titel, werte, jetzt=0):
            """Auswahlzeile; .wert() gibt den Schlüssel der gewählten Zeile."""
            z = Adw.ComboRow(title=titel, model=Gtk.StringList.new([w[1] for w in werte]), selected=jetzt)
            z.wert = lambda: werte[z.get_selected()][0]
            gruppe.add(z)
            return z
        mass = lambda k: "{} × {}".format(*ausgabe.masse(self.p, k))
        kurz = min(ausgabe.masse(self.p, "original"))
        groessen = [("original", tr("Original ({mass})", mass=mass('original')))] + [(k, f"{k}p ({mass(k)})") for k in ("1080", "720") if int(k) != kurz]
        kleine = [(k, f"{k}p ({mass(k)})") for k in ("720", "480", "360") if int(k) < kurz] or groessen[:1]
        art = liste(tr("Art"), ((".mp4", tr("Film (MP4)")), (".gif", "GIF"), ("ton", tr("Nur Audio")), (".png", tr("Einzelbild sichern (PNG)"))))
        groesse, gifgroesse = liste(tr("Größe"), groessen), liste(tr("Größe"), kleine, min(1, len(kleine) - 1))
        bilder = liste(tr("Bildrate"), [(n, str(n)) for n in BILDRATEN], BILDRATEN.index(self.p.werte["fps"]))
        gifbilder = liste(tr("Bildrate"), [(n, str(n)) for n in (10, 15, 20, 25)], 1)
        guete = liste(tr("Qualität"), ((16, tr("Sehr hoch")), (21, tr("Hoch")), (27, tr("Kleine Datei"))), 1)
        tonart = liste(tr("Format"), ((".m4a", "M4A"), (".mp3", "MP3"), (".wav", tr("WAV, unkomprimiert"))))
        worte = liste(tr("Untertitel"), (("bild", tr("Untertitel fest ins Bild schreiben")), ("spur", tr("Untertitelspur hinzufügen")), ("ohne", tr("Ohne"))))
        worte2 = liste(tr("Untertitel"), (("bild", tr("Untertitel fest ins Bild schreiben")), ("ohne", tr("Ohne"))))
        nur = Adw.SwitchRow(title=tr("Ausgewählten Bereich exportieren"), active=True)
        if self.bereich:
            nur.set_subtitle(dauer(self.bereich[1] - self.bereich[0]))
        gruppe.add(nur)

        def passend(*_):
            a, ut = art.wert(), bool(self.p.untertitel())
            for z, an in ((groesse, a in (".mp4", ".png")), (gifgroesse, a == ".gif"), (bilder, a == ".mp4"), (gifbilder, a == ".gif"), (guete, a == ".mp4"),
                          (tonart, a == "ton"), (worte, ut and a == ".mp4"), (worte2, ut and a in (".gif", ".png")), (nur, bool(self.bereich) and a != ".png")):
                z.set_visible(an)
        art.connect("notify::selected", passend)
        passend()

        def endung():
            return tonart.wert() if art.wert() == "ton" else art.wert()

        def einstellung():
            a = art.wert()
            w = {"untertitel": (worte if a == ".mp4" else worte2).wert(), "zeit": self.spieler.t}
            if self.bereich and a != ".png" and nur.get_active():
                w["bereich"] = [max(0.0, self.bereich[0]), min(self.p.gesamt, self.bereich[1])]
            return (gifgroesse if a == ".gif" else groesse).wert(), (gifbilder if a == ".gif" else bilder).wert(), guete.wert(), w
        self._exportwahl = art, einstellung
        los = Gtk.Button(label=tr("Exportieren"), halign=Gtk.Align.CENTER)
        los.add_css_class("suggested-action")
        los.add_css_class("pill")
        balken = Gtk.ProgressBar(show_text=True, visible=False)
        kasten = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18, margin_top=6, margin_bottom=20, margin_start=20, margin_end=20)
        for w in (gruppe, balken, los):
            kasten.append(w)
        ansicht = Adw.ToolbarView(content=kasten)
        ansicht.add_top_bar(Adw.HeaderBar())
        d.set_child(ansicht)
        zustand = {"ab": False}

        def fortschritt(p):
            GLib.idle_add(lambda: (balken.set_fraction(p), balken.set_text(f"{round(p * 100)} %"))[0])
            return not zustand["ab"]

        def arbeit(ziel, *arg):
            fehler = None
            try:
                ausgabe.im_eigenen_prozess(self.p, ziel, *arg[:3], fortschritt, arg[3])
            except ausgabe.Abbruch:
                fehler = ""
            except Exception as e:
                fehler = str(e) or type(e).__name__
            GLib.idle_add(fertig, ziel, fehler)

        def fertig(ziel, fehler):
            zustand["laeuft"] = False
            d.set_can_close(True)
            d.force_close()
            if fehler:
                self.fehler(tr("Export fehlgeschlagen"), fehler)
            elif fehler is None:
                t = neuer_hinweis(tr("„{name}“ ist fertig.", name=ziel.name), 0, tr("Im Ordner zeigen"))
                t.connect("button-clicked", lambda *_: Gtk.FileLauncher.new(Gio.File.new_for_path(str(ziel))).open_containing_folder(
                    self, None, None))
                self.meldungen.add_toast(t)
            return False

        def beginne(ziel):
            zustand["laeuft"] = True
            d.set_can_close(False)
            gruppe.set_sensitive(False)
            balken.set_visible(True)
            los.set_label(tr("Abbrechen"))
            los.remove_css_class("suggested-action")
            threading.Thread(target=arbeit, daemon=True, args=(ziel, *einstellung())).start()
        self._beginne = beginne

        def gewaehlt(dialog, ergebnis):
            try:
                datei = dialog.save_finish(ergebnis)
            except GLib.Error:
                return
            ziel = Path(datei.get_path())
            beginne(ziel if ziel.suffix.lower() == endung() else ziel.with_name(ziel.name + endung()))

        def klick(*_):
            if zustand.get("laeuft"):
                zustand["ab"] = True
                return
            wahl = Gtk.FileDialog(title=tr("Exportieren"), initial_name=self.p.name + endung(),
                                  initial_folder=Gio.File.new_for_path(str(umgebung.videos())))
            wahl.save(self, None, gewaehlt)
        los.connect("clicked", klick)
        d.connect("close-attempt", lambda *_: zustand.update(ab=True))
        d.present(self)
        self.dialog = d

    def fehler(self, titel, text):
        a = Adw.AlertDialog(heading=titel, body=text)
        a.add_response("ok", "OK")
        a.present(self)

    trotzdem = False                                            # ohne den letzten Stand schließen

    def schliessen(self, *_):
        if not self.trotzdem:
            try:
                self.schnitt_ende(False)
            except Exception:
                traceback.print_exc()
            if not self.p.sichern():
                self.frage_schliessen()
                return True
        app = self.get_application()
        GLib.idle_add(app.editor_zu, self)                  # zuerst: Auch wenn unten etwas scheitert, ist das Fenster zu
        self.geschlossen = True
        self.p.bei_sichern = None
        if self.nochmal:
            GLib.source_remove(self.nochmal)
            self.nochmal = 0
        if self.kopie:
            self.kopie["ab"] = True

        def raeume():
            ende = time.monotonic() + 1.5
            for f in list(self.wandelt):                    # ffmpeg endet sofort; hier nur warten, bis die halbe Datei weg ist
                f.join(max(0, ende - time.monotonic()))
            for d in (self.p.ordner / "medien").glob("m*.mp4.neu"):
                d.unlink(missing_ok=True)
            if not (app.ziel and app.ziel[0] is self):      # dorthin wird gerade aufgenommen
                self.p.entferne_unberuehrtes()
        for tat in (lambda: self.schnitt_ende(False), self.halt, self.p.sichern, self.spieler.zu, self.leinwand.zu, self.zeitleiste.bilder.zu, raeume):
            try:
                tat()
            except Exception:
                traceback.print_exc()
        return False


def zeitpunkt(t):
    """„heute um 14:20 Uhr“"""
    z, heute = time.localtime(t), time.strftime("%Y-%m-%d")
    uhr = time.strftime("%H:%M", z)
    return tr("heute um {zeit} Uhr", zeit=uhr) if time.strftime("%Y-%m-%d", z) == heute else tr("{tag} um {zeit} Uhr", tag=time.strftime("%d.%m.%Y", z), zeit=uhr)


def in_papierkorb(ordner):
    try:
        Gio.File.new_for_path(str(ordner)).trash(None)
    except GLib.Error:
        return False
    return True

