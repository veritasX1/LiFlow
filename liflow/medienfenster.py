"""„Medien“: freie Videos, Fotos, GIFs, Musik und Klänge suchen und einfügen, oder eine eigene Datei nehmen."""
import threading
from concurrent.futures import ThreadPoolExecutor

from gi.repository import Adw, Gdk, Gio, GLib, Gst, Gtk, Pango

from .i18n import SPRACHEN, tr
from . import VERSION, einstellungen, frei
from .zeitleiste import zeit


class Medienfenster(Adw.Dialog):
    def __init__(self, editor):
        super().__init__(title=tr("Medien"), content_width=860, content_height=600)
        self.ed = editor
        self.auftrag = 0
        self.gesehen = set()
        self.helfer = ThreadPoolExecutor(4)
        self.spieler = self.spielknopf = None
        kopf = Adw.HeaderBar()
        eigene = Gtk.Button(label=tr("Medien einsetzen …"))
        eigene.connect("clicked", lambda *_: (self.close(), self.ed.eigene_datei()))
        kopf.pack_start(eigene)
        self.arten = Adw.ToggleGroup(halign=Gtk.Align.CENTER)
        for art, name in frei.ARTEN:
            self.arten.add(Adw.Toggle(name=art, label=name))
        self.arten.connect("notify::active-name", lambda *_: self.neue_art())
        self.feld = Gtk.SearchEntry(placeholder_text=tr("Freie Medien suchen"), hexpand=True)
        self.feld.connect("activate", lambda *_: self.suche(self.feld.get_text()))
        self.themen = Gtk.Box(spacing=6)
        self.ergebnis = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.info = Gtk.Label(wrap=True, xalign=0)
        self.info.add_css_class("leise")
        kasten = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_start=20, margin_end=20, margin_bottom=16)
        for w in (self.arten, self.feld, Gtk.ScrolledWindow(child=self.themen, vscrollbar_policy=Gtk.PolicyType.NEVER),
                  Gtk.ScrolledWindow(child=self.ergebnis, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER), self.info):
            kasten.append(w)
        ansicht = Adw.ToolbarView(content=kasten)
        ansicht.add_top_bar(kopf)
        self.set_child(ansicht)
        self.connect("closed", self.zu)
        self.neue_art()

    def neue_art(self):
        self.halt()
        while k := self.themen.get_first_child():
            self.themen.remove(k)
        art = self.arten.get_active_name()
        for name, q in frei.KATEGORIEN[art]:
            k = Gtk.Button(label=name)
            k.add_css_class("pill")
            k.add_css_class("thema")
            k.connect("clicked", lambda _k, q=q: (self.feld.set_text(""), self.suche(q)))
            self.themen.append(k)
        if frei.direkt():                       # ohne Heimserver geht nichts ins Netz, bevor man selbst sucht
            self.auftrag += 1
            self.leeren()
            self.info.set_label(tr("Gib einen Suchbegriff ein oder wähle ein Thema."))
        else:
            self.suche(self.feld.get_text() or frei.KATEGORIEN[art][0][1])

    # ---- Suche ----
    def suche(self, q):
        if not q.strip():
            return
        if frei.direkt() and einstellungen.WERTE["netz"] and not einstellungen.WERTE["direkt_gefragt"]:
            self.frage_direkt(q)
            return
        self.halt()
        self.auftrag += 1
        nr, art = self.auftrag, self.arten.get_active_name()
        self.leeren()
        rad = Adw.Spinner(height_request=32, vexpand=True)
        self.ergebnis.append(rad)
        self.info.set_label(tr("Suche läuft …"))

        def arbeit():
            try:
                liste, fehler = frei.suche(q.strip(), art, lambda t: GLib.idle_add(self.zeige, nr, art, t, False)), None
            except frei.NetzFehler as e:
                liste, fehler = [], str(e)
            except Exception as e:
                liste, fehler = [], tr("Die Suche hat nicht geklappt: {e}", e=e)
            GLib.idle_add(self.zeige, nr, art, liste, True, fehler)
        threading.Thread(target=arbeit, daemon=True).start()

    def frage_direkt(self, q):
        """Einmal vor der ersten direkten Suche; Abbrechen sendet nichts und fragt beim nächsten Mal wieder."""
        d = self.frage = Adw.AlertDialog(heading=tr("Direkt im Internet suchen?"), body=Einstellungen.weg())
        d.add_response("nein", tr("Abbrechen"))
        d.add_response("ja", tr("Suchen"))
        d.set_response_appearance("ja", Adw.ResponseAppearance.SUGGESTED)
        d.set_default_response("ja")
        d.set_close_response("nein")

        def antwort(_d, a):
            if a == "ja":
                einstellungen.setze("direkt_gefragt", True)
                self.suche(q)
        d.connect("response", antwort)
        d.present(self)

    def leeren(self):
        while k := self.ergebnis.get_first_child():
            self.ergebnis.remove(k)
        self.gesehen = set()
        self.gitter = None

    def zeige(self, nr, art, liste, fertig, fehler=None):
        if nr != self.auftrag:
            return False
        if not self.gitter:
            self.leeren()
            if art in ("musik", "geraeusch"):
                self.gitter = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, valign=Gtk.Align.START)
                self.gitter.add_css_class("boxed-list")
            else:
                self.gitter = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True, max_children_per_line=4, min_children_per_line=4,
                                          column_spacing=10, row_spacing=12, valign=Gtk.Align.START)
            self.ergebnis.append(self.gitter)
        for t in liste:
            if t["id"] not in self.gesehen:
                self.gesehen.add(t["id"])
                self.gitter.append(self.tonzeile(t) if art in ("musik", "geraeusch") else self.kachel(t))
        self.gitter.set_visible(bool(self.gesehen))
        self.info.set_label(fehler or (tr("Weitere Quellen werden durchsucht …") if not fertig else
                                       tr("Nur Medien mit freier Lizenz.") if self.gesehen else tr("Nichts gefunden.")))
        return False

    def kachel(self, t):
        bild = Gtk.Picture(content_fit=Gtk.ContentFit.COVER, height_request=110, width_request=150)
        bild.add_css_class("kachelbild")
        ueber = Gtk.Overlay(child=bild, overflow=Gtk.Overflow.HIDDEN)
        if t["dauer"]:
            d = Gtk.Label(label=zeit(t["dauer"]), halign=Gtk.Align.END, valign=Gtk.Align.END, margin_end=6, margin_bottom=6)
            d.add_css_class("dauer")
            ueber.add_overlay(d)
        kasten = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        kasten.append(ueber)
        for text, klasse in ((t["titel"], None), (f"{t['urheber']} · {t['lizenz']}", "leise")):
            z = Gtk.Label(label=text, xalign=0, ellipsize=Pango.EllipsizeMode.END, max_width_chars=10, hexpand=True)
            z.add_css_class("klein")
            if klasse:
                z.add_css_class(klasse)
            kasten.append(z)
        k = Gtk.Button(child=kasten, tooltip_text=f"{t['titel']}\n{t['urheber']}, {t['lizenz']}\n{frei.angabe(t).rsplit(', ', 1)[-1]}")
        k.add_css_class("flat")
        k.add_css_class("kachel")
        k.connect("clicked", lambda *_: self.nimm(t))

        def lade():
            pfad = frei.vorschau(t)
            if not pfad:
                return
            try:
                textur = Gdk.Texture.new_from_filename(str(pfad))
            except GLib.Error:
                return
            GLib.idle_add(lambda: bild.set_paintable(textur) and False)
        self.helfer.submit(lade)
        return k

    def tonzeile(self, t):
        z = Adw.ActionRow(title=GLib.markup_escape_text(t["titel"]), subtitle=GLib.markup_escape_text(
            " · ".join(filter(None, (zeit(t["dauer"]) if t["dauer"] else "", t["urheber"], t["lizenz"])))), title_lines=1, subtitle_lines=1)
        k = Gtk.Button(icon_name="media-playback-start-symbolic", valign=Gtk.Align.CENTER, tooltip_text=tr("Anhören"))
        k.add_css_class("flat")
        k.connect("clicked", lambda *_: self.hoere(t, k))
        z.add_prefix(k)
        n = Gtk.Button(label=tr("Einsetzen@@medium"), valign=Gtk.Align.CENTER)
        n.connect("clicked", lambda *_: self.nimm(t))
        z.add_suffix(n)
        return z

    # ---- Anhören ----
    def halt(self):
        if self.spieler:
            self.spieler.set_state(Gst.State.NULL)
            self.spieler = None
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

        def los(pfad, fehler):
            self.info.set_label(fehler or tr("Nur Medien mit freier Lizenz."))
            if self.spielknopf is not knopf:
                return False
            if fehler:
                self.halt()
                return False
            self.spieler = Gst.ElementFactory.make("playbin")
            self.spieler.set_property("uri", pfad.as_uri())
            bus = self.spieler.get_bus()
            bus.add_signal_watch()
            bus.connect("message::eos", lambda *_: self.halt())
            self.spieler.set_state(Gst.State.PLAYING)
            return False

        def arbeit():
            try:
                GLib.idle_add(los, frei.lade(t), None)
            except Exception as e:
                GLib.idle_add(los, None, str(e))
        threading.Thread(target=arbeit, daemon=True).start()

    # ---- Einfügen ----
    def nimm(self, t):
        quelle = None if frei.gemeinfrei(t) else frei.angabe(t)
        self.close()
        self.ed.medium_holen(lambda fortschritt: frei.lade(t, fortschritt), t["titel"], quelle)

    def zu(self, *_):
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
        self.server = Adw.EntryRow(title=tr("Adresse des Heimservers (freiwillig)"), text=einstellungen.WERTE["server"], show_apply_button=True)
        self.server.connect("apply", self.adresse)
        g.add(self.server)
        self.code = Adw.EntryRow(title=tr("Verbunden – Code zum neuen Verbinden") if einstellungen.zeichen() else tr("Code vom Heimserver"),
                                 show_apply_button=True)
        self.code.connect("apply", self.koppeln)
        g.add(self.code)
        seite.add(g)
        g = Adw.PreferencesGroup()
        g.add(Adw.ActionRow(title=f"LiFlow {VERSION}", subtitle=tr("Freie Software unter der GPL 3, ohne Gewähr.")))
        seite.add(g)
        self.add(seite)

    @staticmethod
    def weg():
        return tr("Die Suche geht direkt zu Wikimedia Commons und Openverse. Sie sehen deine Internetadresse und den Suchbegriff. Beim Laden sehen auch die Seiten, auf denen die Dateien liegen, deine Internetadresse, etwa Flickr.") if frei.direkt() else \
            tr("Die Suche läuft über deinen Heimserver.")

    def adresse(self, *_):
        """Neue Adresse merken; ein anderer Server braucht einen neuen Code, das prüft das angeheftete Zertifikat."""
        if not self.server.get_text().strip():          # leer: wieder direkt suchen
            einstellungen.setze("server", "")
            self.netz.set_subtitle(self.weg())
            return False
        try:
            neu = frei.adresse(self.server.get_text())
        except frei.NetzFehler as e:
            self.add_toast(Adw.Toast(title=str(e)))
            return False
        einstellungen.setze("server", neu)
        self.server.set_text(neu)
        self.netz.set_subtitle(self.weg())
        return True

    def koppeln(self, *_):
        if not self.adresse():
            if frei.direkt():
                self.add_toast(Adw.Toast(title=tr("Trage in den Einstellungen die Adresse deines Heimservers ein.")))
            return
        try:
            frei.koppeln(self.code.get_text())
            text = tr("LiFlow ist mit deinem Heimserver verbunden.")
            self.code.set_text("")
        except Exception as e:
            text = str(e)
        self.add_toast(Adw.Toast(title=text))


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
