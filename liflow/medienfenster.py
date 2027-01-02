"""„Medien“: freie Videos, Fotos, GIFs, Musik und Klänge suchen und einfügen, oder eine eigene Datei nehmen."""
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor

from gi.repository import Adw, Gdk, Gio, GLib, Gst, Gtk, Pango

from .i18n import SPRACHEN, tr
from . import VERSION, bestandteile, einstellungen, frei, medienserver, quellen
from .hinweis import neuer_hinweis
from .serverfenster import Ausschnitt, Eintragen, im_hintergrund, teil
from .zeitleiste import zeit


ZUSTIMMUNG = 2          # 1 (True): nur Commons und Openverse; mehr Quellen, also noch einmal fragen


BILDER = ("video", "bild", "gif")


class Gruppe(Gtk.Box):
    """Treffer einer Quelle. Mit kopf: Überschrift, „Alle anzeigen“ und nur die ersten; der Platz ist von Anfang an belegt, damit darunter nichts springt."""

    def __init__(self, fenster, art, kopf=None, alle=None, hoechstens=0):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.f, self.hoechstens, self.gesehen, self.knopf = fenster, hoechstens, set(), None
        self.kachelig = art in BILDER
        if kopf:
            zeile = Gtk.Box(spacing=8)
            name = Gtk.Label(label=kopf, xalign=0, hexpand=True, accessible_role=Gtk.AccessibleRole.HEADING)
            name.add_css_class("heading")
            zeile.append(name)
            k = Gtk.Button(label=tr("Alle anzeigen"))
            k.add_css_class("flat")
            k.connect("clicked", lambda *_: alle())
            zeile.append(k)
            self.append(zeile)
        self.innen = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, height_request=(168 if self.kachelig else 172) if kopf else -1)
        self.append(self.innen)
        self.rad = Adw.Spinner(height_request=32, vexpand=not kopf, valign=Gtk.Align.CENTER, margin_top=0 if kopf else 90)
        self.innen.append(self.rad)
        if self.kachelig:
            self.gitter = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True, max_children_per_line=4, min_children_per_line=4,
                                      column_spacing=10, row_spacing=12, valign=Gtk.Align.START, visible=False)
        else:
            self.gitter = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, valign=Gtk.Align.START, visible=False)
            self.gitter.add_css_class("boxed-list")
        self.innen.append(self.gitter)
        self.text = Gtk.Label(xalign=0, wrap=True, visible=False)
        self.text.add_css_class("leise")
        self.innen.append(self.text)
        fenster.ergebnis.append(self)

    def zeige(self, treffer, text=""):
        self.rad.set_visible(False)
        for t in treffer:
            if t["id"] not in self.gesehen and not (self.hoechstens and len(self.gesehen) >= self.hoechstens):
                self.gesehen.add(t["id"])
                self.gitter.append(self.f.kachel(t) if self.kachelig else self.f.tonzeile(t))
        self.gitter.set_visible(bool(self.gesehen))
        self.text.set_label(text)
        self.text.set_visible(bool(text))

    def mehr(self, was):
        if self.knopf:
            self.innen.remove(self.knopf)
            self.knopf = None
        if was and not self.hoechstens:
            self.knopf = Gtk.Button(label=tr("Mehr laden"), halign=Gtk.Align.CENTER)
            self.knopf.add_css_class("pill")
            self.knopf.connect("clicked", lambda k: (k.set_sensitive(False), was()))
            self.innen.append(self.knopf)


class Medienfenster(Adw.Dialog):
    offene = []                                 # für Einstellungen, die eine laufende Suche betreffen

    def __init__(self, editor):
        super().__init__(title=tr("Medien"), content_width=860, content_height=600)
        self.ed = editor
        self.auftrag = 0
        self.gesehen = set()
        self.helfer = ThreadPoolExecutor(4)
        self.spieler = self.spielknopf = None
        kopf = Adw.HeaderBar()
        eigene = Gtk.Button(label=tr("Öffnen …"), tooltip_text=tr("Eigene Datei vom Rechner einsetzen"))
        eigene.connect("clicked", lambda *_: (self.close(), self.ed.eigene_datei()))
        kopf.pack_start(eigene)
        self.ist_zu, self.baut, self.bereich, self.gruppe = False, False, None, None
        self.wahlknoepfe = Adw.ToggleGroup(halign=Gtk.Align.CENTER)
        self.wahlknoepfe.update_property([Gtk.AccessibleProperty.LABEL], [tr("Quelle")])
        self.wahlknoepfe.connect("notify::active-name", self.waehle_quelle)
        self.arten = Adw.ToggleGroup(halign=Gtk.Align.CENTER)
        self.arten.connect("notify::active-name", lambda *_: self.neue_art())
        self.feld = Gtk.SearchEntry(placeholder_text=tr("Freie Medien suchen"), hexpand=True)
        self.feld.connect("activate", lambda *_: self.suche(self.feld.get_text()))
        self.themen = Gtk.Box(spacing=6)
        self.ergebnis = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        self.info = Gtk.Label(wrap=True, xalign=0)
        self.info.add_css_class("leise")
        kasten = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_start=20, margin_end=20, margin_bottom=16)
        wahl = Gtk.ScrolledWindow(child=self.wahlknoepfe, vscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_width=True, halign=Gtk.Align.CENTER)
        for w in (self.arten, wahl, self.feld, Gtk.ScrolledWindow(child=self.themen, vscrollbar_policy=Gtk.PolicyType.NEVER),
                  Gtk.ScrolledWindow(child=self.ergebnis, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER), self.info):
            kasten.append(w)
        ansicht = Adw.ToolbarView(content=kasten)
        ansicht.add_top_bar(kopf)
        self.set_child(ansicht)
        self.connect("closed", self.zu)
        self.gesucht = None
        self.offene.append(self)
        self.baue_wahl()

    # ---- Quelle: alle, nur freie Medien oder ein eigener Server ----
    def baue_wahl(self):
        """Ohne eigenen Server gibt es nichts zu wählen."""
        eigene = medienserver.liste()
        namen = {"alle": tr("Alle"), "frei": tr("Frei")} | {e["id"]: e["name"] for e in eigene}
        self.wahl = einstellungen.WERTE["medienquelle"] if eigene and einstellungen.WERTE["medienquelle"] in namen else "alle" if eigene else "frei"
        self.baut = True
        self.wahlknoepfe.remove_all()
        for nummer, name in namen.items():
            self.wahlknoepfe.add(Adw.Toggle(name=nummer, label=name))
        self.wahlknoepfe.set_active_name(self.wahl)
        self.wahlknoepfe.get_parent().set_visible(bool(eigene))
        self.baut = False
        self.baue_arten()

    def waehle_quelle(self, *_):
        neu = self.wahlknoepfe.get_active_name()
        if self.baut or not neu or neu == self.wahl:
            return
        self.wahl = neu
        einstellungen.setze("medienquelle", neu)
        self.baue_arten()

    def baue_arten(self):
        """Nur die Arten, die es in der gewählten Quelle gibt."""
        e = self.eigener()
        kann = medienserver.KLASSEN[e["art"]].arten if e else [a for a, _n in frei.ARTEN]
        vorher = self.arten.get_active_name()
        self.baut = True
        self.arten.remove_all()
        for art, name in frei.ARTEN:
            if art in kann:
                self.arten.add(Adw.Toggle(name=art, label=name))
        self.arten.set_active_name(vorher if vorher in kann else kann[0])
        self.baut = False
        self.feld.set_placeholder_text(tr("In „{name}“ suchen", name=e["name"]) if e else tr("Medien suchen") if self.wahl == "alle" else tr("Freie Medien suchen"))
        self.neue_art()

    def eigener(self):
        return next((e for e in medienserver.liste() if e["id"] == self.wahl), None)

    def neue_art(self):
        if self.baut:
            return
        self.halt()
        self.bereich = None
        self.baue_themen()
        self.gesucht = None
        if self.wahl == "alle":
            self.suche(self.feld.get_text(), leer=True)
        elif self.eigener():
            self.suche(self.feld.get_text(), leer=True)
        elif frei.direkt():                     # ohne Heimserver geht nichts ins Netz, bevor man selbst sucht
            self.auftrag += 1
            self.leeren()
            self.info.set_label(tr("Gib einen Suchbegriff ein oder wähle ein Thema."))
        else:
            self.suche(self.feld.get_text() or frei.KATEGORIEN[self.arten.get_active_name()][0][1])

    def baue_themen(self):
        while k := self.themen.get_first_child():
            self.themen.remove(k)
        art, e = self.arten.get_active_name(), self.eigener()

        def knopf(name, was):
            k = Gtk.Button(label=name)
            k.add_css_class("pill")
            k.add_css_class("thema")
            k.connect("clicked", lambda *_: was())
            self.themen.append(k)
            return k
        if not e:
            for name, q in frei.KATEGORIEN[art]:
                knopf(name, lambda q=q, name=name: (self.feld.set_text(""), self.suche(q, name)))
            return

        def nimm(nummer):
            self.bereich = nummer
            self.suche(self.feld.get_text(), leer=True)
        knopf(tr("Neueste"), lambda: (self.feld.set_text(""), nimm(None)))

        def zeige(bereiche, _fehler):
            if self.eigener() == e and self.arten.get_active_name() == art and not self.ist_zu:
                for nummer, name, *liste in bereiche or ():
                    if liste:
                        self.themen.append(self.menue(name, liste[0], nimm))
                    else:
                        knopf(name, lambda nummer=nummer: nimm(nummer))
        im_hintergrund(lambda: medienserver.server(e["id"]).bereiche(art), zeige)

    @staticmethod
    def menue(name, eintraege, nimm):
        """Knopf mit einer Liste, etwa alle Alben."""
        liste = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        liste.add_css_class("navigation-sidebar")
        for _n, text in eintraege:
            liste.append(Gtk.Label(label=text, xalign=0, ellipsize=Pango.EllipsizeMode.END, max_width_chars=34))
        blase = Gtk.Popover(child=Gtk.ScrolledWindow(child=liste, propagate_natural_height=True, propagate_natural_width=True, max_content_height=320, hscrollbar_policy=Gtk.PolicyType.NEVER))
        liste.connect("row-activated", lambda _l, z: (blase.popdown(), nimm(eintraege[z.get_index()][0])))
        k = Gtk.MenuButton(label=name, popover=blase)
        k.add_css_class("thema")
        return k

    # ---- Suche ----
    def nochmal(self):
        """Dieselbe Suche mit geänderten Einstellungen."""
        if self.gesucht:
            self.suche(*self.gesucht)

    def suche(self, q, name=None, leer=False):
        """name: So heißt das Thema in der Sprache des Benutzers, danach suchen eigene Server. leer: ohne Suchwort Neuestes zeigen, wo es geht."""
        q = q.strip()
        if not q and not leer:
            if self.wahl == "frei":
                return
            leer = True
        e, server = self.eigener(), medienserver.liste() if self.wahl == "alle" else []
        ins_netz = not e and bool(q)
        if ins_netz and frei.direkt() and einstellungen.WERTE["netz"] and einstellungen.WERTE["direkt_gefragt"] != ZUSTIMMUNG:
            self.frage_direkt(q, name)
            return
        self.halt()
        self.gesucht = q, name, leer
        self.auftrag += 1
        nr, art = self.auftrag, self.arten.get_active_name()
        self.leeren()
        self.info.set_label("")
        if e:
            self.info.set_label(tr("Suche läuft …"))
            self.suche_server(nr, art, e, name or q, Gruppe(self, art), 0)
            return
        for x in server:
            if art in medienserver.KLASSEN[x["art"]].arten:
                self.suche_server(nr, art, x, name or q, Gruppe(self, art, x["name"], lambda x=x: self.wahlknoepfe.set_active_name(x["id"]), 4 if art in BILDER else 3), 0)
        self.gruppe = g = Gruppe(self, art, tr("Freie Medien"), lambda: self.wahlknoepfe.set_active_name("frei"), 12) if self.wahl == "alle" else Gruppe(self, art)
        if not ins_netz:
            if not frei.direkt() and einstellungen.WERTE["netz"]:       # wie immer mit Heimserver: gleich das erste Thema
                q = frei.KATEGORIEN[art][0][1]
            else:
                g.zeige([], tr("Gib einen Suchbegriff ein oder wähle ein Thema."))
                return
        self.info.set_label(tr("Suche läuft …"))

        def arbeit():
            try:
                liste, fehler = frei.suche(q, art, lambda t: GLib.idle_add(self.zeige, nr, t, False), ab=lambda: nr != self.auftrag), None
            except frei.NetzFehler as e:
                liste, fehler = [], str(e)
            except Exception as e:
                liste, fehler = [], tr("Die Suche hat nicht geklappt: {e}", e=e)
            GLib.idle_add(self.zeige, nr, liste, True, fehler)
        threading.Thread(target=arbeit, daemon=True).start()

    def suche_server(self, nr, art, e, q, g, seite):
        bereich = self.bereich if self.eigener() else None

        def fertig(ergebnis, fehler):
            if nr != self.auftrag:
                return
            treffer, mehr = ergebnis or ([], False)
            g.zeige(treffer, fehler or ("" if treffer or seite else tr("Nichts gefunden.")))
            g.mehr(mehr and (lambda: self.suche_server(nr, art, e, q, g, seite + 1)))
            if self.eigener():
                self.info.set_label("" if fehler or not treffer else tr("Aus deinem Medienserver „{name}“. LiFlow ändert dort nichts.", name=e["name"]))
        im_hintergrund(lambda: medienserver.server(e["id"]).suche(q, art, bereich, seite), fertig)

    def frage_direkt(self, q, name=None):
        """Einmal vor der ersten direkten Suche; Abbrechen sendet nichts und fragt beim nächsten Mal wieder."""
        d = self.frage = Adw.AlertDialog(heading=tr("Direkt im Internet suchen?"), body=Einstellungen.weg())
        d.add_response("nein", tr("Abbrechen"))
        d.add_response("ja", tr("Suchen"))
        d.set_response_appearance("ja", Adw.ResponseAppearance.SUGGESTED)
        d.set_default_response("ja")
        d.set_close_response("nein")

        def antwort(_d, a):
            if a == "ja":
                einstellungen.setze("direkt_gefragt", ZUSTIMMUNG)
                self.suche(q, name)
        d.connect("response", antwort)
        d.present(self)

    def leeren(self):
        while k := self.ergebnis.get_first_child():
            self.ergebnis.remove(k)
        self.gruppe = None

    def zeige(self, nr, liste, fertig, fehler=None):
        if nr != self.auftrag:
            return False
        g = self.gruppe
        g.zeige(liste, (fehler if self.wahl == "alle" else "") or ("" if g.gesehen or liste or not fertig or fehler else tr("Nichts gefunden.")))
        self.info.set_label((fehler if self.wahl != "alle" else "") or (tr("Weitere Quellen werden durchsucht …") if not fertig else tr("Nur Medien mit freier Lizenz.") if g.gesehen and self.wahl != "alle" else ""))
        return False

    def kachel(self, t):
        bild = Gtk.Picture(content_fit=Gtk.ContentFit.COVER, height_request=110, width_request=150)
        bild.add_css_class("kachelbild")
        ueber = Gtk.Overlay(child=bild, overflow=Gtk.Overflow.HIDDEN)
        if t["dauer"]:
            d = Gtk.Label(label=zeit(t["dauer"]), halign=Gtk.Align.END, valign=Gtk.Align.END, margin_end=6, margin_bottom=6)
            d.add_css_class("dauer")
            ueber.add_overlay(d)
        q = Gtk.Label(label=frei.herkunft(t), halign=Gtk.Align.START, valign=Gtk.Align.START, margin_start=6, margin_top=6, ellipsize=Pango.EllipsizeMode.END, max_width_chars=17)
        q.add_css_class("dauer")
        ueber.add_overlay(q)
        kasten = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        kasten.append(ueber)
        dazu = " · ".join(filter(None, (t["urheber"], t["lizenz"])))
        for text, klasse in ((t["titel"], None), (dazu, "leise")):
            z = Gtk.Label(label=text, xalign=0, ellipsize=Pango.EllipsizeMode.END, max_width_chars=10, hexpand=True)
            z.add_css_class("klein")
            if klasse:
                z.add_css_class(klasse)
            kasten.append(z)
        k = Gtk.Button(child=kasten, tooltip_text="\n".join(filter(None, (t["titel"], dazu, frei.herkunft(t, False)))))
        k.add_css_class("flat")
        k.add_css_class("kachel")
        k.connect("clicked", lambda *_: self.nimm(t))

        def lade():
            pfad = medienserver.vorschau(t) if t.get("server") else frei.vorschau(t)
            if not pfad:
                return
            try:
                textur = Gdk.Texture.new_from_filename(str(pfad))
            except GLib.Error:                  # etwa WebP ohne passende Erweiterung im System
                e = subprocess.run(["ffmpeg", "-v", "quiet", "-nostdin", "-i", str(pfad), "-frames:v", "1", "-f", "image2pipe", "-c:v", "png", "-"], capture_output=True)
                try:
                    textur = Gdk.Texture.new_from_bytes(GLib.Bytes.new(e.stdout))
                except GLib.Error:
                    return
            GLib.idle_add(lambda: bild.set_paintable(textur) and False)
        self.helfer.submit(lade)
        return k

    def tonzeile(self, t):
        z = Adw.ActionRow(title=GLib.markup_escape_text(t["titel"]), subtitle=GLib.markup_escape_text(
            " · ".join(filter(None, (zeit(t["dauer"]) if t["dauer"] else "", t["urheber"], t["lizenz"], frei.herkunft(t))))), title_lines=1, subtitle_lines=1)
        k = Gtk.Button(icon_name="media-playback-start-symbolic", valign=Gtk.Align.CENTER, tooltip_text=tr("Anhören"))
        k.add_css_class("flat")
        k.connect("clicked", lambda *_: self.hoere(t, k))
        z.add_prefix(k)
        n = Gtk.Button(label=tr("Einsetzen@@medium"), valign=Gtk.Align.CENTER)
        n.connect("clicked", lambda *_: self.nimm(t))
        z.add_suffix(n)
        return z

    # ---- Anhören ----
    bruecke = None

    def halt(self):
        if self.spieler:
            self.spieler.set_state(Gst.State.NULL)
            self.spieler = None
        if self.bruecke:
            self.bruecke.zu()
            self.bruecke = None
        if self.spielknopf:
            self.spielknopf.set_icon_name("media-playback-start-symbolic")
            self.spielknopf = None

    def hoere(self, t, knopf):
        schon = self.spielknopf is knopf
        self.halt()
        if schon:
            return
        self.spielknopf = knopf
        knopf.set_icon_name("media-playback-stop-symbolic")
        self.info.set_label(tr("Wird geladen …"))

        def los(ort, fehler):
            self.info.set_label(fehler or ("" if t.get("server") else tr("Nur Medien mit freier Lizenz.")))
            if self.spielknopf is not knopf:
                if hasattr(ort, "zu"):
                    ort.zu()
                return False
            if fehler:
                self.halt()
                return False
            self.spieler = Gst.ElementFactory.make("playbin")
            self.bruecke = ort if hasattr(ort, "zu") else None
            self.spieler.set_property("uri", ort.url if self.bruecke else ort.as_uri())
            bus = self.spieler.get_bus()
            bus.add_signal_watch()
            bus.connect("message::eos", lambda *_: self.halt())
            self.spieler.set_state(Gst.State.PLAYING)
            return False

        def arbeit():
            try:
                GLib.idle_add(los, medienserver.oeffne(t) if t.get("server") else frei.lade(t), None)
            except Exception as e:
                GLib.idle_add(los, None, str(e))
        threading.Thread(target=arbeit, daemon=True).start()

    # ---- Einfügen ----
    def nimm(self, t):
        if t.get("server"):
            self.halt()

            def hole(t, ab=None, laenge=None, groesse=0):
                self.close()
                self.ed.medium_holen(lambda fortschritt: teil(t, ab, laenge, groesse, self.ed.p, fortschritt), t["titel"], herkunft=t["quelle"])
            if t.get("bewegung"):
                self.frage_bewegung(t, hole)
            elif t["art"] == "bild":
                hole(t)
            else:
                self.ausschnitt = Ausschnitt(t, hole)
                self.ausschnitt.present(self)
            return
        quelle = None if frei.gemeinfrei(t) else frei.angabe(t)
        self.close()
        self.ed.medium_holen(lambda fortschritt: frei.lade(t, fortschritt), t["titel"], quelle)

    def frage_bewegung(self, t, hole):
        """Live-Foto: das Bild oder die kurze Bewegung dazu"""
        d = self.frage = Adw.AlertDialog(heading=tr("Live-Foto einsetzen"), body=t["titel"])
        d.add_response("nein", tr("Abbrechen"))
        d.add_response("bewegung", tr("Als Video"))
        d.add_response("bild", tr("Als Foto"))
        d.set_default_response("bild")
        d.set_close_response("nein")
        d.connect("response", lambda _d, a: a == "bild" and hole(t) or a == "bewegung" and hole(t | {"nr": t["bewegung"], "art": "video"}))
        d.present(self)

    def zu(self, *_):
        if self in self.offene:
            self.offene.remove(self)
        self.ist_zu = True
        self.halt()
        self.auftrag += 1
        self.helfer.shutdown(wait=False, cancel_futures=True)


class Einstellungen(Adw.PreferencesDialog):
    def __init__(self, geaendert=lambda: None):
        super().__init__(title=tr("Einstellungen"), content_width=480)
        seite = Adw.PreferencesPage()
        g = Adw.PreferencesGroup()
        q = Adw.SwitchRow(title=tr("Quellenhinweis im Film"), subtitle=tr("Nennt am Filmende, von wem freie Medien stammen."),
                          active=einstellungen.WERTE["quellenhinweis"])
        q.connect("notify::active", lambda *_: (einstellungen.setze("quellenhinweis", q.get_active()), geaendert()))
        g.add(q)
        codes = [None, *SPRACHEN]
        jetzt = einstellungen.WERTE["sprache"]
        s = self.sprache = Adw.ComboRow(title=tr("Sprache"), subtitle=tr("Gilt nach dem nächsten Start von LiFlow."),
                                        model=Gtk.StringList.new([tr("Wie das System"), *SPRACHEN.values()]), selected=codes.index(jetzt) if jetzt in codes else 0)
        s.connect("notify::selected", lambda *_: einstellungen.setze("sprache", codes[s.get_selected()]))
        g.add(s)
        seite.add(g)
        g = Adw.PreferencesGroup(title=tr("Freie Medien"))
        n = Adw.SwitchRow(title=tr("Im Internet suchen"), subtitle=self.weg(), active=einstellungen.WERTE["netz"])
        n.connect("notify::active", lambda *_: einstellungen.setze("netz", n.get_active()))
        g.add(n)
        self.netz = n
        self.quellen, self.quellzeilen = Adw.ExpanderRow(title=tr("Quellen")), []
        self.zeige_quellen()
        g.add(self.quellen)
        x = self.sensibel = Adw.SwitchRow(title=tr("Sensible Inhalte anzeigen"), active=einstellungen.WERTE["sensibel"])
        x.connect("notify::active", lambda *_: (einstellungen.setze("sensibel", x.get_active()), [m.nochmal() for m in list(Medienfenster.offene)]))
        g.add(x)
        self.server = Adw.EntryRow(title=tr("Adresse des Heimservers (freiwillig)"), text=einstellungen.WERTE["server"], show_apply_button=True)
        self.server.connect("apply", self.adresse)
        g.add(self.server)
        self.code = Adw.EntryRow(title=tr("Verbunden – Code zum neuen Verbinden") if einstellungen.zeichen() else tr("Code vom Heimserver"),
                                 show_apply_button=True)
        self.code.connect("apply", self.koppeln)
        g.add(self.code)
        seite.add(g)
        self.medienserver = Adw.PreferencesGroup(title=tr("Medienserver"), description=tr("Eigene Filme, Fotos und Musik von Emby, Jellyfin oder Immich. LiFlow liest nur."))
        self.serverzeilen = []
        self.zeige_server()
        seite.add(self.medienserver)
        g = Adw.PreferencesGroup()
        g.add(Adw.ActionRow(title=f"LiFlow {VERSION}", subtitle=tr("Freie Software unter der GPL 3, ohne Gewähr.")))
        self.teile = Adw.ActionRow(title=tr("Bestandteile"), subtitle=tr("Genutzte Pakete und ihre Lizenzen"), activatable=True)
        self.teile.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
        self.teile.connect("activated", lambda *_: self.push_subpage(bestandteile.seite()))
        g.add(self.teile)
        seite.add(g)
        self.add(seite)

    def zeige_quellen(self):
        for z in self.quellzeilen:
            self.quellen.remove(z)
        self.quellzeilen = []
        for w in frei.alle_quellen():
            z = Adw.SwitchRow(title=w.titel, subtitle=", ".join(name for art, name in frei.ARTEN if art in w.arten), active=w.name not in einstellungen.WERTE["quellen_aus"])
            z.connect("notify::active", self.quelle_schalten, w.name)
            self.quellen.add_row(z)
            self.quellzeilen.append(z)

    def zeige_server(self):
        for z in self.serverzeilen:
            self.medienserver.remove(z)
        self.serverzeilen = []
        for e in medienserver.liste():
            z = Adw.ActionRow(title=GLib.markup_escape_text(e["name"]), subtitle=GLib.markup_escape_text(
                " · ".join(filter(None, ({"emby": "Emby", "jellyfin": "Jellyfin", "immich": "Immich"}[e["art"]], e["nutzer"], e["adresse"])))), subtitle_lines=1)
            k = Gtk.Button(icon_name="user-trash-symbolic", valign=Gtk.Align.CENTER, tooltip_text=tr("„{name}“ entfernen", name=e["name"]))
            k.add_css_class("flat")
            k.connect("clicked", lambda _k, e=e: self.entferne(e))
            z.add_suffix(k)
            self.serverzeilen.append(z)
        n = Adw.ButtonRow(title=tr("Medienserver hinzufügen …"), start_icon_name="list-add-symbolic")
        n.connect("activated", lambda *_: self.trage_ein())
        self.serverzeilen.append(n)
        for z in self.serverzeilen:
            self.medienserver.add(z)

    def server_neu(self, *_):
        self.zeige_server()
        for m in list(Medienfenster.offene):
            m.baue_wahl()

    def trage_ein(self):
        self.maske = Eintragen(self.server_neu)
        self.maske.present(self)

    def entferne(self, e):
        d = self.frage = Adw.AlertDialog(heading=tr("„{name}“ entfernen?", name=e["name"]), body=tr("LiFlow vergisst den Zugang und die Vorschaubilder. Eingesetzte Medien bleiben in deinen Projekten."))
        d.add_response("nein", tr("Abbrechen"))
        d.add_response("ja", tr("Entfernen"))
        d.set_response_appearance("ja", Adw.ResponseAppearance.DESTRUCTIVE)
        d.set_close_response("nein")
        d.connect("response", lambda _d, a: a == "ja" and (medienserver.entfernen(e["id"]), self.server_neu()))
        d.present(self)

    def quelle_schalten(self, zeile, _p, name):
        aus = [n for n in einstellungen.WERTE["quellen_aus"] if n != name]
        einstellungen.setze("quellen_aus", aus if zeile.get_active() else [*aus, name])
        self.netz.set_subtitle(self.weg())
        for m in list(Medienfenster.offene):
            m.nochmal()

    @staticmethod
    def weg():
        an = [w for w in frei.alle_quellen() if w.name not in einstellungen.WERTE["quellen_aus"]]
        namen = ", ".join(w.titel for w in an) or "–"
        if frei.direkt():
            return tr("Die Suche geht direkt zu diesen Quellen: {quellen}. Sie sehen deine Internetadresse und den Suchbegriff. Beim Laden sehen auch die Seiten, auf denen die Dateien liegen, deine Internetadresse, etwa Flickr oder der jeweilige PeerTube-Server.", quellen=namen)
        text = tr("Die Suche läuft über deinen Heimserver. Er fragt diese Quellen: {quellen}.", quellen=namen)
        if any(w.name == "peertube" for w in an):
            text += tr(" Bei PeerTube prüft er schon beim Suchen auf den einzelnen Servern, ob sich die Videos laden lassen. Diese Server sehen seine Internetadresse, nicht den Suchbegriff.")
        return text

    def adresse(self, *_):
        """Neue Adresse merken; ein anderer Server braucht einen neuen Code, das prüft das angeheftete Zertifikat."""
        if not self.server.get_text().strip():          # leer: wieder direkt suchen
            einstellungen.setze("server", "")
            self.netz.set_subtitle(self.weg())
            self.zeige_quellen()
            return False
        try:
            neu = frei.adresse(self.server.get_text())
        except frei.NetzFehler as e:
            self.add_toast(neuer_hinweis(e))
            return False
        einstellungen.setze("server", neu)
        self.server.set_text(neu)
        self.netz.set_subtitle(self.weg())
        self.zeige_quellen()
        return True

    def koppeln(self, *_):
        if not self.adresse():
            if frei.direkt():
                self.add_toast(neuer_hinweis(tr("Trage in den Einstellungen die Adresse deines Heimservers ein.")))
            return
        try:
            frei.koppeln(self.code.get_text())
            text = tr("LiFlow ist mit deinem Heimserver verbunden.")
            self.code.set_text("")
        except Exception as e:
            text = str(e)
        self.add_toast(neuer_hinweis(text))


def frage_quellenhinweis(fenster):
    """Beim ersten Start: Der Hinweis ist an; die Antwort gilt, bis man sie in den Einstellungen ändert."""
    if einstellungen.WERTE["quellen_gefragt"]:
        return None
    d = Adw.AlertDialog(heading=tr("Quellenhinweis aktiviert lassen?"),
                        body=tr("LiFlow nennt am Filmende, von wem freie Medien stammen. Viele freie Lizenzen verlangen das. Du kannst es jederzeit in den Einstellungen ändern."))
    d.add_response("aus", tr("Deaktivieren"))
    d.add_response("an", tr("Aktiviert lassen"))
    d.set_response_appearance("an", Adw.ResponseAppearance.SUGGESTED)
    d.set_default_response("an")
    d.set_close_response("spaeter")

    def antwort(_d, a):
        if a in ("an", "aus"):              # nur weggeklickt: bleibt an und wird beim nächsten Start noch einmal gefragt
            einstellungen.setze("quellenhinweis", a == "an")
            einstellungen.setze("quellen_gefragt", True)
    d.connect("response", antwort)
    d.present(fenster)
    return d
