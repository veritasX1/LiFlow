"""Fenster rund um eigene Medienserver: eintragen (Eingabemaske) und Ausschnitt eines Films oder Musikstücks wählen."""
import subprocess
import threading

from gi.repository import Adw, Gdk, GLib, Gtk

from . import medienserver, umgebung
from .i18n import tr, zahl
from .medien import Teil, _pruefe, hdr_filter
from .zeitleiste import zeit


def im_hintergrund(arbeit, fertig):
    """fertig(ergebnis, fehlertext) läuft wieder in der Oberfläche."""
    def lauf():
        try:
            aus = arbeit(), None
        except Exception as e:
            aus = None, str(e) or type(e).__name__
        GLib.idle_add(lambda: fertig(*aus) and False)
    threading.Thread(target=lauf, daemon=True).start()


class Eintragen(Adw.Dialog):
    """Adresse und Zugang → „Verbindung prüfen“ → „Hinzufügen“. Gemerkt wird erst beim Hinzufügen."""

    def __init__(self, fertig):
        super().__init__(title=tr("Medienserver hinzufügen"), content_width=460)
        self.fertig, self.ergebnis, self.nr = fertig, None, 0
        g = Adw.PreferencesGroup()
        self.adresse = Adw.EntryRow(title=tr("Adresse, etwa 192.168.1.10:8096"), input_purpose=Gtk.InputPurpose.URL)
        self.name = Adw.EntryRow(title=tr("Name (freiwillig)"))
        for w in (self.adresse, self.name):
            g.add(w)
        self.weg = Adw.ToggleGroup(halign=Gtk.Align.CENTER)
        self.weg.add(Adw.Toggle(name="benutzer", label=tr("Benutzer und Passwort")))
        self.weg.add(Adw.Toggle(name="schluessel", label=tr("API-Schlüssel")))
        zugang = Adw.PreferencesGroup()
        self.benutzer = Adw.EntryRow(title=tr("Benutzername"))
        self.passwort = Adw.PasswordEntryRow(title=tr("Passwort"))
        self.schluessel = Adw.PasswordEntryRow(title=tr("API-Schlüssel"))
        self.auswahl = Adw.ComboRow(title=tr("Benutzer"), subtitle=tr("Zeigt nur, was dieser Benutzer sehen darf."), visible=False)
        for w in (self.benutzer, self.passwort, self.schluessel, self.auswahl):
            zugang.add(w)
        self.meldung = Gtk.Label(wrap=True, xalign=0)
        self.meldung.add_css_class("leise")
        self.knopf = Gtk.Button()
        self.knopf.add_css_class("suggested-action")
        self.knopf.add_css_class("pill")
        self.knopf.connect("clicked", lambda *_: self.los())
        kasten = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16, margin_start=16, margin_end=16, margin_top=8, margin_bottom=20)
        for w in (g, self.weg, zugang, self.meldung, self.knopf):
            kasten.append(w)
        ansicht = Adw.ToolbarView(content=Gtk.ScrolledWindow(child=kasten, propagate_natural_height=True, hscrollbar_policy=Gtk.PolicyType.NEVER))
        ansicht.add_top_bar(Adw.HeaderBar())
        self.set_child(ansicht)
        for w in (self.adresse, self.benutzer, self.passwort, self.schluessel):
            w.connect("changed", lambda *_: self.neu())
            w.connect("entry-activated", lambda *_: self.los())
        self.weg.connect("notify::active-name", lambda *_: self.neu())
        self.connect("closed", lambda *_: self.verwirf())
        self.neu()

    def mit_schluessel(self):
        return self.weg.get_active_name() == "schluessel"

    def verwirf(self):
        """Eine geprüfte, aber nicht übernommene Anmeldung wieder beenden."""
        self.nr += 1
        if self.ergebnis:
            e, zeichen, _a = self.ergebnis
            self.ergebnis = None
            threading.Thread(target=medienserver.vergiss, args=(e, zeichen), daemon=True).start()

    def neu(self):
        self.verwirf()
        for w in (self.benutzer, self.passwort):
            w.set_visible(not self.mit_schluessel())
        self.schluessel.set_visible(self.mit_schluessel())
        self.auswahl.set_visible(False)
        self.sage(tr("Den Schlüssel legst du auf dem Server an, bei Immich unter Kontoeinstellungen → API-Schlüssel. Dort genügen die Rechte asset.read, asset.view und asset.download, für Alben und Personen dazu album.read und person.read.")
                  if self.mit_schluessel() else tr("Das Passwort wird nicht gespeichert, der Zugang liegt im Schlüsselbund. Immich braucht einen API-Schlüssel."))
        self.knopf.set_label(tr("Verbindung prüfen"))
        self.knopf.set_sensitive(bool(self.adresse.get_text().strip() and (self.schluessel if self.mit_schluessel() else self.benutzer).get_text().strip()))

    def sage(self, text, art=None):
        self.meldung.set_label(text)
        for k in ("leise", "error", "success"):
            (self.meldung.add_css_class if k == (art or "leise") else self.meldung.remove_css_class)(k)

    def los(self):
        if not self.knopf.get_sensitive():
            return
        if self.ergebnis:
            self.fuege_hinzu()
            return
        self.nr += 1
        nr, zugang = self.nr, {"schluessel": self.schluessel.get_text().strip()} if self.mit_schluessel() else \
            {"benutzer": self.benutzer.get_text().strip(), "passwort": self.passwort.get_text()}
        ort = self.adresse.get_text()
        self.knopf.set_sensitive(False)
        self.sage(tr("Verbindung wird geprüft …"))

        def fertig(ergebnis, fehler):
            if nr != self.nr:
                if ergebnis:
                    threading.Thread(target=medienserver.vergiss, args=ergebnis[:2], daemon=True).start()
                return
            self.knopf.set_sensitive(True)
            if fehler:
                self.sage(fehler, "error")
                return
            self.ergebnis = ergebnis
            e, _z, auswahl = ergebnis
            if auswahl:
                self.auswahl.set_model(Gtk.StringList.new([n for _i, n in auswahl]))
                self.auswahl.set_visible(True)
            self.sage(tr("Verbunden mit {art} {version}.", art=e["name"], version=e["version"]) + (" " + e.pop("hinweis") if e.get("hinweis") else ""), "success")
            self.knopf.set_label(tr("Hinzufügen"))
        im_hintergrund(lambda: medienserver.pruefe(ort, **zugang), fertig)

    def fuege_hinzu(self):
        e, zeichen, auswahl = self.ergebnis
        if auswahl:
            e["benutzer"], e["nutzer"] = auswahl[self.auswahl.get_selected()]
        try:
            e = medienserver.eintragen(e, zeichen, self.name.get_text())
        except Exception:
            self.sage(tr("Der Schlüsselbund hat den Zugang nicht gespeichert. Entsperre ihn und versuche es noch einmal."), "error")
            return
        self.ergebnis = None
        self.close()
        self.fertig(e)


def zeitpunkt(text):
    """„90“, „1:30“ oder „1:02:03,5“ → Sekunden, None bei etwas anderem."""
    try:
        t = 0.0
        teile = text.strip().replace(",", ".").split(":")
        for x in teile:
            t = t * 60 + float(x)
        return t if len(teile) <= 3 and 0 <= t < 1e7 else None
    except ValueError:
        return None


class Ausschnitt(Adw.Dialog):
    """Anfang und Ende wählen. Geholt wird nur dieser Teil der Datei."""

    def __init__(self, t, fertig):
        super().__init__(title=tr("Ausschnitt wählen"), content_width=620)
        self.t, self.fertig, self.dauer = t, fertig, 0.0
        self.bruecke, self.zeiten, self.stand, self.wecker, self.laeuft = None, [0.0, 0.0], [None, None], None, False
        self.zu_ist = False
        titel = Gtk.Label(label=t["titel"] + (f" · {t['urheber']}" if t["urheber"] else ""), ellipsize=3, xalign=0)
        titel.add_css_class("heading")
        self.bilder, self.felder, self.regler = [], [], []
        spalten = Gtk.Box(spacing=16, homogeneous=True)
        for i, name in enumerate((tr("Anfang"), tr("Ende"))):
            s = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            bild = Gtk.Picture(content_fit=Gtk.ContentFit.CONTAIN, height_request=160, alternative_text=name)
            bild.add_css_class("kachelbild")
            r = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 1, 1)
            r.set_draw_value(False)
            r.update_property([Gtk.AccessibleProperty.LABEL], [name])
            r.connect("value-changed", lambda r, i=i: self.setze(i, r.get_value(), r))
            f = Gtk.Entry(width_chars=9, max_width_chars=9, xalign=1)
            f.update_property([Gtk.AccessibleProperty.LABEL], [name])
            f.connect("activate", lambda f, i=i: self.lies(i))
            wache = Gtk.EventControllerFocus()
            wache.connect("leave", lambda _w, i=i: self.lies(i))
            f.add_controller(wache)
            zeile = Gtk.Box()
            zeile.append(Gtk.Label(label=name, xalign=0, hexpand=True))
            zeile.append(f)
            for w in ((bild,) if t["art"] == "video" else ()) + (r, zeile):
                s.append(w)
            spalten.append(s)
            self.bilder.append(bild)
            self.felder.append(f)
            self.regler.append(r)
        self.info = Gtk.Label(label=tr("Wird geladen …"), xalign=0, wrap=True)
        self.info.add_css_class("leise")
        self.knopf = Gtk.Button(label=tr("Einsetzen@@medium"), sensitive=False, halign=Gtk.Align.END)
        self.knopf.add_css_class("suggested-action")
        self.knopf.connect("clicked", lambda *_: self.nimm())
        unten = Gtk.Box(spacing=12)
        self.info.set_hexpand(True)
        unten.append(self.info)
        unten.append(self.knopf)
        kasten = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16, margin_start=20, margin_end=20, margin_top=4, margin_bottom=20)
        for w in (titel, spalten, unten):
            kasten.append(w)
        self.spalten = spalten
        spalten.set_sensitive(False)
        ansicht = Adw.ToolbarView(content=kasten)
        ansicht.add_top_bar(Adw.HeaderBar())
        self.set_child(ansicht)
        self.connect("closed", self.zu)
        im_hintergrund(lambda: medienserver.server(t["server"]).einzelheiten(t), self.bereit)

    def bereit(self, t, fehler):
        if self.zu_ist:
            return
        if fehler or t["dauer"] < 0.1:
            self.info.set_label(fehler or tr("Der Server nennt keine Dauer für diese Datei."))
            return
        self.t, self.dauer = t, t["dauer"]
        for r in self.regler:
            r.set_range(0, self.dauer)
            r.set_increments(1, 10)
        self.spalten.set_sensitive(True)
        self.setze(1, self.dauer if self.dauer <= 60 else 30.0)

    def lies(self, i):
        t = zeitpunkt(self.felder[i].get_text())
        if t is not None and abs(t - self.zeiten[i]) > 0.05:
            self.setze(i, t)
        elif self.dauer:
            self.felder[i].set_text(zeit(self.zeiten[i], True))

    def setze(self, i, t, von=None):
        if not self.dauer or (von and abs(t - self.zeiten[i]) < 1e-6):
            return
        a, b = self.zeiten
        kurz = min(0.5, self.dauer)
        if i == 0:
            a = max(0.0, min(t, self.dauer - kurz))
            b = b if b >= a + kurz else min(self.dauer, a + 30)
        else:
            b = max(kurz, min(t, self.dauer))
            a = a if a <= b - kurz else max(0.0, b - 30)
        self.zeiten = [a, b]
        for r, f, x in zip(self.regler, self.felder, self.zeiten):
            r.set_value(x)
            f.set_text(zeit(x, True))
        gross = self.t["groesse"]
        text = tr("Ausschnitt: {laenge}", laenge=zeit(b - a, True))
        if gross:
            text = tr("Ausschnitt: {laenge}, etwa {teil} von {ganz}", laenge=zeit(b - a, True), teil=menge(self.bytes()), ganz=menge(gross))
        self.info.set_label(text)
        self.knopf.set_sensitive(True)
        if self.t["art"] == "video":
            if self.wecker:
                GLib.source_remove(self.wecker)
            self.wecker = GLib.timeout_add(350, self.zeige_bilder)

    def bytes(self):
        a, b = self.zeiten
        return round(self.t["groesse"] * (b - a) / self.dauer)

    def zeige_bilder(self):
        """Bild an Anfang und Ende, eins nach dem anderen; gelesen werden nur die Stellen darum herum."""
        self.wecker = None
        if self.laeuft or self.zu_ist:
            return False
        i = next((i for i in (0, 1) if self.stand[i] != self.zeiten[i]), None)
        if i is None:
            return False
        self.laeuft, t = True, self.zeiten[i]
        stelle = max(0.0, min(t, self.dauer - 0.3))

        def hole():
            if not self.bruecke:
                self.bruecke = medienserver.oeffne(self.t)
                self.kennlinie = _pruefe(self.bruecke.url)[4]
            e = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-ss", f"{stelle:.3f}", "-i", self.bruecke.url, "-map", "0:v:0", "-frames:v", "1", "-vf", "scale=480:-2," + (hdr_filter(self.kennlinie) or "null"), "-f",
                                "image2pipe", "-c:v", "png", "-"], capture_output=True, timeout=30)
            return e.stdout

        def fertig(daten, _fehler):
            self.laeuft, self.stand[i] = False, t
            if self.zu_ist:
                self.zu()
                return
            if daten:
                try:
                    self.bilder[i].set_paintable(Gdk.Texture.new_from_bytes(GLib.Bytes.new(daten)))
                except GLib.Error:
                    pass
            if not self.wecker:
                self.zeige_bilder()
        im_hintergrund(hole, fertig)
        return False

    def nimm(self):
        for i in (0, 1):
            self.lies(i)
        a, b = self.zeiten
        self.fertig(self.t, None if b - a > self.dauer - 0.05 else a, b - a, self.bytes())
        self.close()

    def zu(self, *_):
        self.zu_ist = True
        if self.wecker:
            GLib.source_remove(self.wecker)
            self.wecker = None
        if self.bruecke:
            bruecke, self.bruecke = self.bruecke, None
            threading.Thread(target=bruecke.zu, daemon=True).start()


def menge(n):
    return tr("{n} GB", n=zahl(f"{n / 1e9:.1f}")) if n >= 1e9 else tr("{n} MB", n=max(1, round(n / 1e6)))


def teil(t, ab, laenge, groesse, projekt, fortschritt):
    """Läuft im Hintergrund: Platz prüfen und die Datei öffnen."""
    if t["art"] == "bild":
        groesse = medienserver.server(t["server"]).einzelheiten(t)["groesse"]
    if umgebung.frei(projekt.ordner) < max(groesse, 1_500_000 * (laenge or 0)) + umgebung.MIN_FREI // 5:
        raise medienserver.ServerFehler(tr("Die Datei hat {mb} MB, dafür ist zu wenig Speicherplatz frei.", mb=max(1, round(groesse / 1e6))))
    return Teil(medienserver.oeffne(t), ab, laenge, groesse, fortschritt)
