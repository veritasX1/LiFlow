"""Rechte Leiste: Reiter mit den Werten des gewählten Clips oder Effekts. Jeder Regler hat ein Zahlenfeld; Doppelklick auf den Namen setzt zurück."""
import re
import time

from gi.repository import Adw, Gdk, GLib, Gtk, Pango

from .i18n import tr, zahl
from . import bewegung
from .aufnahme import Klicks
from .ausgabe import tonquelle
from .bild import farbe, kasten
from .kurvenfenster import Kurvenwahl
from .projekt import BILDER, EFFEKTE, FORMEN, STRICHE, TEXT, TEXTSTUECKE, UEBERGAENGE, endlos, vorgabe, wert
from .zeitleiste import CLIPFARBEN, NAMEN, clipfarbe

REITER = (("video", tr("Video"), "video-x-generic-symbolic"), ("ton", tr("Audio"), "audio-speakers-symbolic"),
          ("zeiger", tr("Mauszeiger"), "find-location-symbolic"), ("effekte", tr("Effekte"), "zoom-in-symbolic"),
          ("text", tr("Text"), "insert-text-symbolic"), ("hinweis", tr("Anmerkungen"), "document-edit-symbolic"),
          ("medien", tr("Medien"), "folder-pictures-symbolic"))
# Wo der volle Name nicht passt, steht die Kurzform, der volle im Tooltip
KURZ = {tr("Aufbau-Animation"): tr("Aufbau@@kurz"), tr("Abbau-Animation"): tr("Abbau@@kurz"), tr("Eckenrundung"): tr("Rundung@@kurz"),
        tr("Kurventyp"): tr("Kurve@@kurz")}
ZEIGER = {"zeiger": 1.5}


def ohne_groesse(schrift):
    """Name der Schrift mit Schnitt; die Größe hat einen eigenen Regler."""
    s = schrift.copy()
    s.unset_fields(Pango.FontMask.SIZE)
    return s.to_string()


class Einheit:
    """Wie ein Wert im Zahlenfeld steht."""

    def __init__(self, zeichen="", mal=1.0, stellen=0):
        self.zeichen, self.mal, self.stellen = zeichen, mal, stellen

    def text(self, v):
        s = f"{v * self.mal:.{self.stellen}f}"
        if self.stellen:
            s = s.rstrip("0").rstrip(".")
        return zahl("0" if s == "-0" else s) + self.zeichen

    def lies(self, text):
        m = re.search(r"-?\d+(?:[.,]\d+)?|-?[.,]\d+", text.replace("−", "-"))
        return float(m[0].replace(",", ".")) / self.mal if m else None


PROZENT, MAL, GRAD, PUNKTE = Einheit(" %", 100), Einheit("×", 1, 2), Einheit("°", 1, 1), Einheit("", 1, 0)


class Zahlenfeld(Gtk.Entry):
    """Eintippen und Eingabetaste, oder Pfeil hoch/runter (mit Umschalt zehnfach)."""

    def __init__(self, name, einheit, wert, von, bis, schritt, geaendert):
        super().__init__(width_chars=6, max_width_chars=6, xalign=1, valign=Gtk.Align.CENTER)
        self.add_css_class("feld")
        self.update_property([Gtk.AccessibleProperty.LABEL], [name])
        self.einheit, self.von, self.bis, self.schritt, self.geaendert = einheit, von, bis, schritt, geaendert
        self.zeige(wert)
        self.connect("activate", lambda *_: (self.uebernimm(), self.select_region(0, -1)))
        fokus = Gtk.EventControllerFocus()
        fokus.connect("leave", lambda *_: self.uebernimm())
        self.add_controller(fokus)
        tasten = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        tasten.connect("key-pressed", self.taste)
        self.add_controller(tasten)

    def zeige(self, v):
        self.wert = v
        self.set_text(self.einheit.text(v))

    def uebernimm(self, neu=None):
        if neu is None:
            if self.get_text() == self.einheit.text(self.wert):
                return
            neu = self.einheit.lies(self.get_text())
        neu = self.wert if neu is None else max(self.von, min(self.bis, neu))
        anders = abs(neu - self.wert) > 1e-9
        self.zeige(neu)
        if anders:
            self.geaendert(neu)

    def taste(self, _c, taste, _code, mod):
        if taste not in (Gdk.KEY_Up, Gdk.KEY_Down):
            return False
        weit = self.schritt * (10 if mod & Gdk.ModifierType.SHIFT_MASK else 1)
        self.uebernimm(self.wert + (weit if taste == Gdk.KEY_Up else -weit))
        return True


class Raute(Gtk.Box):
    """Keyframe eines Werts: Raute setzt oder löscht, die Pfeile springen zum vorigen und nächsten."""

    def __init__(self, editor, e, namen, hole):
        super().__init__(valign=Gtk.Align.CENTER)
        self.ed, self.e, self.namen = editor, e, namen
        self.stand = None
        self.davor, self.knopf, self.danach = (Gtk.Button(icon_name=s) for s in (
            "pan-start-symbolic", "liflow-raute-symbolic", "pan-end-symbolic"))
        for k, text, tat in ((self.davor, tr("Voriger Keyframe"), lambda: self.springe(-1)), (self.knopf, tr("Keyframe setzen"), lambda: editor.raute(e, hole())),
                             (self.danach, tr("Nächster Keyframe"), lambda: self.springe(1))):
            k.set_tooltip_text(text)
            k.add_css_class("raute")
            k.connect("clicked", lambda _k, tat=tat: tat())
            self.append(k)
        self.folge()

    def nachbar(self, richtung):
        q = self.ed.p.schreibstelle(self.e, self.ed.spieler.t)
        da = [t for t in bewegung.zeiten(self.e, *self.namen) if (t - q) * richtung >= bewegung.GLEICH and self.e["von"] - 1e-6 <= t <= self.e["bis"] + 1e-6]
        return min(da, key=lambda t: abs(t - q), default=None)

    def springe(self, richtung):
        q = self.nachbar(richtung)
        if q is not None:
            self.ed.springe(self.e, q)

    def folge(self):
        p, t, e = self.ed.p, self.ed.spieler.t, self.e
        hat = any(n in e.get("kf", {}) for n in self.namen)
        da = p.liegt_an(e, t)
        an = hat and da and any(bewegung.bei(e, n, p.schreibstelle(e, t)) for n in self.namen)
        stand = da, hat, an, hat and self.nachbar(-1) is not None, hat and self.nachbar(1) is not None
        if stand == self.stand:
            return
        self.stand = stand
        self.knopf.set_sensitive(da)
        self.knopf.set_icon_name("liflow-raute-voll-symbolic" if an else "liflow-raute-symbolic")
        self.knopf.set_tooltip_text(tr("Keyframe löschen") if an else tr("Keyframe setzen"))
        (self.knopf.add_css_class if hat else self.knopf.remove_css_class)("bewegt")
        for k, geht in ((self.davor, stand[3]), (self.danach, stand[4])):
            k.set_opacity(1 if hat else 0)
            k.set_sensitive(geht)


class Inspektor(Gtk.Box):
    def __init__(self, editor):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.ed, self.p = editor, editor.p
        self.offen = {tr("Farbe")}                          # aufgeklappte Gruppen
        self.gemeint = None                             # Auswahl, zu der der Reiter gewählt wurde
        self.textfeld = None
        self.folger, self.zuletzt = [], 0               # was der Abspielposition folgt: (Eintrag, Wertname, anzeigen); dazu die Rauten
        self.rauten, self.kurve, self.bewegen = [], None, []
        self.reiter = Adw.ToggleGroup(halign=Gtk.Align.CENTER, margin_top=8, margin_bottom=4)
        self.reiter.add_css_class("reiter")
        for name, titel, bild in REITER:
            self.reiter.add(Adw.Toggle(name=name, icon_name=bild, tooltip=titel))
        self.reiter.set_active_name("zeiger")
        self.reiter.connect("notify::active-name", lambda *_: self.fuelle())
        self.inhalt = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=8, margin_bottom=14, margin_start=12, margin_end=12)
        rahmen = Gtk.ScrolledWindow(child=self.inhalt, hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True, propagate_natural_width=False)
        self.append(self.reiter)
        self.append(rahmen)
        self.set_size_request(348, -1)
        self.set_hexpand(False)
        self.add_css_class("inspektor")

    # ---- Welcher Reiter, welcher Clip ----
    def gewaehlt(self):
        a = self.ed.auswahl
        c = self.p.clip(a[1]) if a and a[0] == "clip" else None
        return c, self.p.effekt(a[1]) if a and a[0] == "effekt" else None

    def bildclip(self, c):
        """Der Clip mit Bild: er selbst oder die Aufnahme, zu der er gehört."""
        return c if c["art"] in BILDER else next((d for d in self.p.verbunden(c) if d["art"] == "film"), None)

    def tonclips(self, c):
        """Alles Hörbare am Clip und an dem, was mit ihm verbunden ist."""
        return [d for d in ([c] if tonquelle(self.p, c) else self.p.verbunden(c)) if tonquelle(self.p, d)]

    def zeige(self):
        """Nach neuer Auswahl oder Änderung; wechselt nur dann den Reiter, wenn der jetzige nichts zum Clip zeigt."""
        c, e = self.gewaehlt()
        jetzt = self.reiter.get_active_name()
        ziel = jetzt
        if self.ed.auswahl != self.gemeint:
            self.gemeint = self.ed.auswahl
            if e:
                ziel = "effekte"
            elif c and c["art"] in ("text", "hinweis"):
                ziel = jetzt if jetzt == "video" else c["art"]
            elif c and c["art"] in BILDER:
                ziel = "ton" if jetzt == "ton" and self.tonclips(c) else "video"
            elif c:
                ziel = "ton"
        if ziel != jetzt:
            self.reiter.set_active_name(ziel)           # füllt selbst
        else:
            self.fuelle()

    def fuelle(self):
        self.ziel = self.inhalt
        while k := self.inhalt.get_first_child():
            self.inhalt.remove(k)
        self.textfeld = None
        self.folger, self.rauten = [], []
        c, e = self.gewaehlt()
        name = self.reiter.get_active_name()
        self.kurve, self.bewegen, self.uebergaenge, self.listen = None, [], {}, {}
        getattr(self, "reiter_" + name)(c, e)
        self.inhalt.set_sensitive(True)
        if c and c.get("fest"):                             # alles sichtbar, aber nur das Entsperren geht
            k = self.inhalt.get_first_child()
            while k:
                k.set_sensitive(False)
                k = k.get_next_sibling()
            self.knopf(tr("Clip entsperren"), self.ed.sperren, aendert=False)
            self.inhalt.reorder_child_after(self.inhalt.get_last_child(), None)
            return
        if self.ed.mehr:
            self.hinweis(tr("{value} Clips gewählt. Die Regler gelten für den zuletzt gewählten.", value=len(self.ed.mehr) + 1))
        if self.rauten:                                     # gleich unter die Überschrift
            self.kurve = Kurvenwahl(self.ed, list({r.e["nr"]: r.e for r in self.rauten}.values()))
            self.inhalt.insert_child_after(self.kurve, self.inhalt.get_first_child())
            if ziel := e or c and next((r.e for r in self.rauten if r.e is c), self.rauten[0].e):
                zeile = Gtk.Box(spacing=6, homogeneous=True)
                self.bewegen = []
                aktion = ((tr("Audio-Aktion"), tr("Audio-Aktion (B): Anfang und Ende setzen, dann das Ziel einstellen")) if name == "ton" else
                          (tr("Video-Aktion"), tr("Video-Aktion (B): Anfang und Ende setzen, dann das Ziel einstellen")))
                for text, tipp, zurueck in ((*aktion, False), (tr("SnapBack-Aktion"), tr("SnapBack-Aktion: zum Stand vor der letzten Aktion"), True)):
                    k = Gtk.Button(label=text, tooltip_text=tipp)
                    k.connect("clicked", lambda _k, z=zurueck: self.ed.bewegung(ziel, z))
                    self.bewegen.append(k)
                    zeile.append(k)
                self.bewegt = ziel
                self.inhalt.insert_child_after(zeile, self.inhalt.get_first_child())
                self.folge_bewegung()
        if name in ("video", "ton", "text", "hinweis") and c:
            self.clip_allgemein(c)
        if name != "medien" and self.p.luecken():
            self.trenner()
            k = self.knopf(tr("Lücken schließen"), lambda: (self.ed.halt(), self.p.luecken_schliessen()))
            k.set_tooltip_text(tr("Alles rückt so weit nach vorn, dass keine leeren Stellen bleiben"))

    # ---- Werte an der Abspielposition ----
    def jetzt(self, ziel, name, sonst=None):
        """Wert, wie er an der Abspielposition gilt."""
        z = self.p.zur_zeit(ziel, self.ed.spieler.t) if name in ziel.get("kf", {}) else ziel
        v = z[name] if name in z else sonst
        return vorgabe(ziel, name) if v is None and "spur" in ziel else v

    def folge(self, laeuft=False):
        """Regler und Rauten auf die Abspielposition nachziehen; während der Wiedergabe nur Bewegtes und zehnmal je Sekunde."""
        if laeuft:
            uhr = time.monotonic()
            if uhr - self.zuletzt < 0.1 or not any("kf" in z for z, _n, _t in self.folger):
                return
            self.zuletzt = uhr
        for ziel, name, zeige in self.folger:
            zeige(self.jetzt(ziel, name))
        for r in self.rauten:
            r.folge()
        if self.kurve:
            self.kurve.folge()
            self.folge_bewegung()

    def folge_bewegung(self):
        if self.bewegen:
            da = self.p.liegt_an(self.bewegt, self.ed.spieler.t)
            self.bewegen[0].set_sensitive(da)
            self.bewegen[1].set_sensitive(da and bool(bewegung.davor(self.bewegt, self.p.schreibstelle(self.bewegt, self.ed.spieler.t))))

    def raute(self, zeile, ziel, *namen, sonst=None):
        """Raute ans Ende der Zeile; Werte ohne Keyframes lassen den Platz frei, damit alles untereinander steht."""
        if "nr" not in ziel:
            return
        if not set(namen) <= self.p.beweglich(ziel):
            zeile.append(Gtk.Box(width_request=44))
            return
        r = Raute(self.ed, ziel, namen, lambda: {n: self.jetzt(ziel, n) or sonst or 0 for n in namen})
        self.rauten.append(r)
        zeile.append(r)
        zeile.raute = r

    # ---- Reiter ----
    def reiter_video(self, c, _e):
        c = c and self.bildclip(c)
        if not c:
            self.kopf(tr("Video"))
            self.hinweis(tr("Wähle einen Clip in der Zeitleiste oder in der Vorschau."))
            return
        self.kopf(NAMEN[c["art"]], self.ed.auswahl == ("clip", c["nr"]))
        if c["art"] == "kamera":
            self.schalter(tr("Kamera zeigen"), c, "zeigen")
        text = c["art"] == "text"
        if c["art"] == "hinweis":
            self.masse(c)
        else:
            self.regler(tr("Größe"), c, "groesse", *((0.02, 0.25) if text else (0.03, 2)), weit=(0.01, 1) if text else (0.01, 10))
        self.position(c)
        self.regler(tr("Drehung"), c, "dreh", -180, 180, GRAD, 1)
        self.regler(tr("Deckkraft"), c, "deckkraft", 0, 1)
        if text or c["art"] == "hinweis":
            return
        zeile = Gtk.Box(spacing=6)
        zeile.append(Gtk.Label(label=tr("Spiegeln"), xalign=0, hexpand=True))
        self.spiegel = []
        for text, waagerecht in ((tr("Horizontal"), True), (tr("Vertikal"), False)):
            k = Gtk.ToggleButton(label=text, active=wert(c, "spiegel_h" if waagerecht else "spiegel_v"))
            k.connect("toggled", lambda _k, w=waagerecht: self.ed.frei(c) and (self.p.spiegeln(c, w), self.ed.geaendert(), self.fuelle()))
            zeile.append(k)
            self.spiegel.append(k)
        self.ziel.append(zeile)
        self.regler(tr("Weichzeichnen"), c, "unscharf", 0, 0.05, Einheit(" %", 100, 1), 0.001, weit=(0, 0.5))
        with self.gruppe(tr("Chromakey"), c, "gs_farbe"):
            an = bool(wert(c, "gs_farbe"))
            zeile = Gtk.Box()
            zeile.append(Gtk.Label(label=tr("Hintergrund entfernen"), xalign=0, hexpand=True))
            s = self.greenscreen = Gtk.Switch(active=an, valign=Gtk.Align.CENTER)
            s.update_property([Gtk.AccessibleProperty.LABEL], [tr("Hintergrund entfernen")])
            s.connect("notify::active", lambda *_: (self.ed.halt(), self.ed.aendere(c, "gs_farbe", self.ed.leinwand.bilder.hintergrund(
                self.p.zur_zeit(c, self.ed.spieler.t), self.ed.spieler.t) if s.get_active() else None), self.fuelle()))
            zeile.append(s)
            self.ziel.append(zeile)
            if an:
                self.farbe(tr("Farbe"), c, "gs_farbe")
                self.knopf(tr("Farbe im Bild anklicken"), lambda: self.ed.pipette(c), aendert=False)
                self.regler(tr("Toleranz"), c, "gs_toleranz", 0, 1)
                self.regler(tr("Weiche Kante"), c, "gs_kante", 0, 0.5)
                self.schalter(tr("Farbsaum entfernen"), c, "gs_saum")
        with self.gruppe(tr("Beschneiden"), c, "zl", "zr", "zo", "zu"):
            for titel, k, gegen in ((tr("Links"), "zl", "zr"), (tr("Rechts"), "zr", "zl"), (tr("Oben"), "zo", "zu"), (tr("Unten"), "zu", "zo")):
                self.regler(titel, c, k, 0, 0.95, hoechstens=lambda g=gegen: 0.98 - self.jetzt(c, g))
        if c["art"] == "kamera":
            self.schalter(tr("Rund"), c, "rund", neu=True)
        if not c.get("rund"):
            self.regler(tr("Eckenrundung"), c, "ecken", 0, 1)
        with self.gruppe(tr("Schlagschatten"), c, "schatten", "s_deck", "s_weich", "s_abstand"):
            self.schalter(tr("Schlagschatten"), c, "schatten")
            self.regler(tr("Deckkraft"), c, "s_deck", 0, 1)
            self.regler(tr("Weichheit"), c, "s_weich", 0, 0.1)
            self.regler(tr("Abstand"), c, "s_abstand", 0, 0.1)
        with self.gruppe(tr("Farbe"), c, "saettigung", "helligkeit", "kontrast"):
            self.regler(tr("Sättigung"), c, "saettigung", 0, 2)
            self.regler(tr("Helligkeit"), c, "helligkeit", 0, 2)
            self.regler(tr("Kontrast"), c, "kontrast", 0, 2)

    def reiter_ton(self, c, _e):
        toene = self.tonclips(c) if c else []
        if not toene:
            self.kopf(tr("Audio"))
            self.hinweis(tr("Dieser Clip hat kein Audio.") if c else tr("Wähle einen Clip mit Audio in der Zeitleiste."))
        for d in toene:
            self.kopf(tr("Kommentar") if d.get("sprache") else NAMEN[d["art"]], self.ed.auswahl == ("clip", d["nr"]))
            self.regler(tr("Lautstärke"), d, "laut", 0, 2, weit=(0, 4))
            if d["art"] == "mikrofon" or d.get("sprache"):
                self.schalter(tr("Hintergrundrauschen unterdrücken"), self.p.werte, "rauschen")
        self.trenner()
        k = self.knopf(tr("Kommentar beenden") if self.ed.sprecher else tr("Kommentar"), self.ed.einsprechen, aendert=False)
        k.set_tooltip_text(tr("Mikrofon aufnehmen: Der Film läuft ab dem Abspielzeiger stumm mit"))
        self.schalter(tr("Ducking"), self.p.werte, "leiser", neu=True)
        if self.p.werte["leiser"]:
            self.regler(tr("Stärke"), self.p.werte, "leiser_um", 0, 1, anfang=0.7)

    def reiter_zeiger(self, _c, _e):
        w = self.p.werte
        self.kopf(tr("Mauszeiger"))
        self.schalter(tr("Mauszeiger anzeigen"), w, "zeiger_zeigen")
        self.regler(tr("Größe"), w, "zeiger", 0.5, 5, MAL, 0.1, anfang=ZEIGER["zeiger"])
        zeile = self.schalter(tr("Klick-Effekt"), w, "klicks")
        filme = [c for c in self.p.clips if c["art"] == "film"]
        if not filme and self.p.leer:
            return
        alle = [self.ed.zeiger.zu(c.get("still", c["von"]))[0] for c in filme] or [self.ed.zeiger]
        if any(z.klicks for z in alle):
            return
        zeile.set_sensitive(False)
        if not all(z.klicks_gesperrt for z in alle):
            self.hinweis(tr("In dieser Aufnahme gibt es keine Klicks."))
        elif Klicks.zugang():
            self.hinweis(tr("Bei dieser Aufnahme wurden keine Klicks aufgezeichnet. Neue Aufnahmen enthalten sie."))
        else:
            self.hinweis(tr("Klicks fehlen, weil LiFlow Maus und Trackpad nicht lesen darf. Tastaturen bleiben immer gesperrt."))
            self.knopf(tr("Maus und Trackpad freigeben …"), self.ed.klicks_freigeben, aendert=False)

    def reiter_effekte(self, _c, e):
        self.kopf(NAMEN[e["art"]] if e else tr("Effekte"), bool(e))
        if not e:
            for art, text in (("zoom", tr("Zoom hinzufügen")), ("fokus", tr("Callout hinzufügen")), ("pixel", tr("Verpixeln hinzufügen"))):
                self.knopf(text, lambda a=art: self.ed.werkzeug(a), aendert=False)
            return
        vor = EFFEKTE[e["art"]]
        if e["art"] == "zoom":
            self.regler(tr("Größe"), e, "faktor", 1.1, 6, MAL, 0.1, anfang=vor["faktor"])
        elif e["art"] == "fokus":
            self.regler(tr("Größe"), e, "radius", 0.05, 0.6, anfang=vor["radius"])
            self.regler(tr("Abdunkeln"), e, "dunkel", 0.1, 0.95, anfang=vor["dunkel"])
        else:
            self.regler(tr("Breite"), e, "b", 0.02, 1, anfang=vor["b"])
            self.regler(tr("Höhe"), e, "h", 0.02, 1, anfang=vor["h"])
        if e["art"] != "fokus":
            self.hinweis(tr("Rahmen in der Vorschau verschieben oder an der Ecke ziehen."))

    def reiter_text(self, c, _e):
        if not c or c["art"] != "text":
            self.kopf(tr("Text"))
            self.knopf(tr("Textfeld hinzufügen"), lambda: self.ed.werkzeug("text"), aendert=False)
            self.untertitelknoepfe()
            return
        self.kopf(tr("Untertitel") if c.get("untertitel") else tr("Text"), True)
        self.textfeld = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, top_margin=8, bottom_margin=8, left_margin=8, right_margin=8,
                                     height_request=72, accepts_tab=False)
        puffer = self.textfeld.get_buffer()
        puffer.set_text(c["text"])
        puffer.connect("changed", lambda b: self.textwert(c, "text", b.get_text(*b.get_bounds(), False)))
        self.ziel.append(self.textfeld)
        if c.get("untertitel"):
            self.untertitelknoepfe()
            self.trenner()
            self.hinweis(tr("Aussehen und Lage gelten für alle Untertitel."))
        self.regler(tr("Größe"), c, "groesse", 0.02, 0.25, weit=(0.01, 1), anfang=TEXT["groesse"])
        self.regler(tr("Ab 2. Zeile"), c, "zweite", 0.2, 1.5, weit=(0.1, 5))
        self.schrift(c)
        self.wahl(tr("Ausrichtung"), c, "ausrichtung", (("links", tr("Linksbündig"), "format-justify-left-symbolic"),
                                                    ("mitte", tr("Zentriert"), "format-justify-center-symbolic"),
                                                    ("rechts", tr("Rechtsbündig"), "format-justify-right-symbolic")))
        self.farbe(tr("Farbe"), c, "farbe")
        self.schalter(tr("Hintergrund"), c, "grund", neu=True)
        if c["grund"]:
            self.farbe(tr("Hintergrundfarbe"), c, "grundfarbe", "#000000" if sum(farbe(c["farbe"])[:3]) > 1.5 else "#ffffff")
            self.regler(tr("Deckkraft"), c, "grunddeck", 0, 1)
        self.schalter(tr("Zierlinie"), c, "linie", neu=True)
        if wert(c, "linie"):
            self.farbe(tr("Linienfarbe"), c, "linienfarbe")
        for seite, titel in (("ein", tr("Aufbau-Animation")), ("aus", tr("Abbau-Animation"))):
            self.trenner()
            self.textbewegung(c, seite, titel)

    def textbewegung(self, c, seite, titel):
        n = f"tb_{seite}"
        self.liste(titel, c, n, {None: tr("Einfach"), **TEXTSTUECKE}, neu=True)
        if not wert(c, n):
            return
        self.liste(tr("Von") if seite == "ein" else tr("Nach"), c, n + "_richtung",
                   {"unten": tr("Unten"), "oben": tr("Oben"), "links": tr("Links"), "rechts": tr("Rechts"), "keine": tr("Auf der Stelle")}, neu=True)
        self.regler(tr("Dauer"), c, n + "_dauer", 0.1, 5, Einheit(" s", 1, 2), 0.05, weit=(0.05, 60))
        if wert(c, n + "_richtung") != "keine":
            self.regler(tr("Abstand"), c, n + "_weg", 0, 5, weit=(0, 30))
        if wert(c, n) != "ganz":
            self.regler(tr("Überlappung"), c, n + "_ueber", 0, 0.95)
        self.liste(tr("Kurventyp"), c, n + "_kurve", {k: bewegung.KURVEN[k] for k in ("linear", "start", "ende", "sanft", "federn")})
        self.schalter(tr("Verblassen"), c, n + "_blass")

    def liste(self, text, ziel, name, werte, neu=False):
        """Eine von mehreren Möglichkeiten: {Wert: Name}."""
        k = list(werte)
        d = Gtk.DropDown(model=Gtk.StringList.new(list(werte.values())), selected=k.index(wert(ziel, name)), hexpand=True)
        d.update_property([Gtk.AccessibleProperty.LABEL], [text])
        d.connect("notify::selected", lambda *_: (self.ed.aendere(ziel, name, k[d.get_selected()]), neu and GLib.idle_add(lambda: self.fuelle() and False)))
        zeile = Gtk.Box(spacing=6)
        zeile.append(self.beschriftung(text))
        zeile.append(d)
        self.ziel.append(zeile)
        self.listen[name] = d

    def untertitelknoepfe(self):
        k = self.knopf(tr("Untertitel hinzufügen"), self.ed.neuer_untertitel, aendert=False)
        k.set_tooltip_text(tr("Am Abspielzeiger oder gleich hinter dem Untertitel dort (U)"))
        zeile = Gtk.Box(spacing=6, homogeneous=True)
        for text, sichern in ((tr("SRT importieren …"), False), (tr("SRT exportieren …"), True)):
            k = Gtk.Button(label=text, sensitive=not sichern or bool(self.p.untertitel()))
            k.set_tooltip_text(tr("Nach SRT exportieren") if sichern else tr("Aus SRT importieren"))
            k.connect("clicked", lambda _k, s=sichern: self.ed.untertitel_datei(s))
            zeile.append(k)
        self.ziel.append(zeile)

    def textwert(self, c, name, v):
        """Text ändern, ohne dass sein Rand wandert: Linksbündiger wächst nach rechts, rechtsbündiger nach links."""
        B, H = self.p.breite, self.p.hoehe
        vorher = kasten(None, c, B, H)[2]
        z = {"links": 1, "rechts": -1}.get(wert(c, "ausrichtung"), 0)
        self.ed.aendere(c, name, v)
        if z and (d := kasten(None, c, B, H)[2] - vorher):
            bewegung.rechne_um(c, "x", lambda v: v + z * d / 2 / B)
            self.ed.geaendert()

    def schrift(self, c):
        """Schriftart und Schnitt über die Schriftauswahl des Systems."""
        zeile = Gtk.Box()
        zeile.append(Gtk.Label(label=tr("Schrift"), xalign=0, hexpand=True))
        k = Gtk.FontDialogButton(dialog=Gtk.FontDialog(title=tr("Schrift wählen")), level=Gtk.FontLevel.FACE, use_font=True,
                                 font_desc=Pango.FontDescription(wert(c, "schrift")), tooltip_text=tr("Schriftart und Schnitt"))
        k.connect("notify::font-desc", lambda *_: self.textwert(c, "schrift", ohne_groesse(k.get_font_desc())))
        zeile.append(k)
        self.ziel.append(zeile)
        self.schriftknopf = k

    def reiter_hinweis(self, c, _e):
        da = c and c["art"] == "hinweis"
        self.kopf(FORMEN[c["form"]] if da else tr("Anmerkungen"), bool(da))
        if not da:
            for form, name in FORMEN.items():
                self.knopf(tr("{name} hinzufügen", name=name), lambda f=form: self.ed.neuer_hinweis(f), aendert=False)
            return
        gleich = [f for f in FORMEN if (f in STRICHE) == (c["form"] in STRICHE)]
        self.wahl(tr("Form"), c, "form", [(f, FORMEN[f], None) for f in gleich], neu=True)
        self.masse(c)
        self.regler(tr("Dicke"), c, "strich", 0.002, 0.05, Einheit(" %", 100, 1), 0.001, weit=(0.001, 0.2))
        self.farbe(tr("Farbe"), c, "farbe")
        if c["form"] not in STRICHE:
            self.schalter(tr("Gefüllt"), c, "gefuellt")
        if c["form"] == "rechteck":
            self.regler(tr("Eckenrundung"), c, "ecken", 0, 1)

    def masse(self, c):
        if c["form"] in STRICHE:
            self.regler(tr("Länge"), c, "b", 0.02, 1, weit=(0.01, 2))
        else:
            self.regler(tr("Breite"), c, "b", 0.02, 1, weit=(0.01, 2))
            self.regler(tr("Höhe"), c, "h", 0.02, 1, weit=(0.01, 2))

    def reiter_medien(self, _c, _e):
        self.kopf(tr("Medien"))
        self.knopf(tr("Freie Medien suchen …"), lambda: self.ed.werkzeug("medien"), aendert=False)
        self.knopf(tr("Öffnen …"), self.ed.eigene_datei, aendert=False).set_tooltip_text(tr("Eigene Datei vom Rechner einsetzen"))
        if quellen := self.p.quellen():
            self.trenner()
            self.kopf(tr("Quellen"))
            self.hinweis("\n".join(quellen))
            self.knopf(tr("Quellen kopieren"), lambda: (self.get_clipboard().set("\n".join(quellen)), self.ed.melde(tr("Quellen kopiert."))),
                       aendert=False)

    def clip_allgemein(self, c):
        self.trenner()
        if c.get("titel"):
            self.hinweis(c["titel"] + (f" · {c['herkunft']}" if c.get("herkunft") else ""))
        if not endlos(c):
            self.regler(tr("Tempo"), c, "tempo", 0.25, 4, MAL, 0.25, weit=(0.1, 16))
            zeile = Gtk.Box()
            zeile.append(Gtk.Label(label=tr("Clip rückwärts abspielen"), xalign=0, hexpand=True))
            s = Gtk.Switch(active=bool(c.get("rueck")), valign=Gtk.Align.CENTER)
            s.update_property([Gtk.AccessibleProperty.LABEL], [tr("Clip rückwärts abspielen")])
            s.connect("notify::active", lambda *_: s.get_active() != bool(c.get("rueck")) and GLib.idle_add(self.ed.rueckwaerts, c, s.get_active()))
            zeile.append(s)
            self.ziel.append(zeile)
        if c["art"] == "video" and c.get("hat_ton"):
            self.knopf(tr("Audio trennen"), lambda: self.ed.ton_abtrennen(c), aendert=False)
        with self.gruppe(tr("Übergänge"), c):
            for text, links in ((tr("Am Anfang"), True), (tr("Am Ende"), False)):
                self.uebergang(text, c, links)
        self.farbwahl(c)
        if c.get("quelle"):
            self.hinweis(c["quelle"])
        if len(self.p.verbunden(c)) > 1:
            self.hinweis(tr("Verbunden mit ") + ", ".join(NAMEN[d["art"]] for d in self.p.verbunden(c) if d is not c))
            self.knopf(tr("Verbindung lösen"), lambda: self.p.loesen(c))
        elif self.p.partner(c):
            self.knopf(tr("Mit der Aufnahme verbinden"), lambda: self.p.verbinden(c))

    # ---- Bausteine ----
    def kopf(self, text, loeschbar=False):
        zeile = Gtk.Box(height_request=30)
        label = Gtk.Label(label=text, xalign=0, hexpand=True)
        label.add_css_class("kopf")
        zeile.append(label)
        if loeschbar:
            k = Gtk.Button(icon_name="user-trash-symbolic", tooltip_text=tr("Bereich lückenlos entfernen (Entf), Löschen: Umschalt+Entf"))
            k.add_css_class("flat")
            k.connect("clicked", lambda *_: self.ed.loeschen())
            zeile.append(k)
        self.ziel.append(zeile)

    def gruppe(self, titel, c, *namen):
        """Einklappbarer Abschnitt, als with-Block. Ein Punkt zeigt, dass darin etwas verstellt ist."""
        kasten = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=6)
        anders = any(wert(c, n) != vorgabe(c, n) or n in c.get("kf", {}) for n in namen)
        e = Gtk.Expander(label=titel + (" •" if anders else ""), child=kasten, expanded=titel in self.offen)
        e.connect("notify::expanded", lambda *_: (self.offen.add if e.get_expanded() else self.offen.discard)(titel))
        self.ziel.append(e)
        return _Darin(self, kasten)

    def beschriftung(self, text, zuruecksetzen=None):
        label = Gtk.Label(label=KURZ.get(text, text), xalign=1, width_chars=10, max_width_chars=10, tooltip_text=text if text in KURZ else None)
        if zuruecksetzen:
            label.set_tooltip_text("\n".join((*((text,) if text in KURZ else ()), tr("Doppelklick setzt zurück"))))
            klick = Gtk.GestureClick()
            klick.connect("pressed", lambda _g, n, _x, _y: n == 2 and zuruecksetzen())
            label.add_controller(klick)
            label.zuruecksetzen = zuruecksetzen
        return label

    def regler(self, text, ziel, name, von, bis, einheit=PROZENT, schritt=0.01, weit=None, anfang=None, hoechstens=None):
        """Name, Schieber und Zahlenfeld in einer Zeile. weit: was sich darüber hinaus eintippen lässt."""
        anfang = vorgabe(ziel, name) if anfang is None else anfang
        jetzt = self.jetzt(ziel, name, anfang)
        s = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, von, bis, schritt)
        s.set_hexpand(True)
        s.set_value(jetzt)
        s.update_property([Gtk.AccessibleProperty.LABEL], [text])
        still = [False]

        def setze(v, aus_schieber=False):
            v = round(min(v, hoechstens()) if hoechstens else v, 4)
            still[0] = True
            feld.zeige(v)
            if not aus_schieber or s.get_value() > v:
                s.set_value(v)
            still[0] = False
            self.ed.aendere(ziel, name, v)
        feld = Zahlenfeld(text, einheit, jetzt, *(weit or (von, bis)), schritt, setze)
        s.connect("value-changed", lambda *_: still[0] or setze(s.get_value(), True))

        def zeige(v):
            if v is not None and abs(feld.wert - v) > 1e-9:
                still[0] = True
                feld.zeige(v)
                s.set_value(v)
                still[0] = False
        self.folger.append((ziel, name, zeige))
        zeile = Gtk.Box(spacing=4)
        for w in (self.beschriftung(text, lambda: setze(anfang)), s, feld):
            zeile.append(w)
        self.raute(zeile, ziel, name)
        zeile.setze, zeile.feld, zeile.schieber = setze, feld, s
        self.ziel.append(zeile)
        return zeile

    def position(self, c):
        """X und Y in Punkten des Films, gemessen von der Mitte."""
        zeile = Gtk.Box(spacing=4)
        felder = []
        for name, k, n in ((tr("Position X"), "x", self.p.breite), (tr("Position Y"), "y", self.p.hoehe)):
            f = Zahlenfeld(name, PUNKTE, (self.jetzt(c, k) - 0.5) * n, -4 * n, 4 * n, 1, lambda v, k=k, n=n: self.ed.aendere(c, k, 0.5 + v / n))
            f.set_hexpand(True)
            felder.append(f)
            self.folger.append((c, k, lambda v, f=f, n=n: abs(f.wert - (v - 0.5) * n) > 1e-6 and f.zeige((v - 0.5) * n)))

        def mitte():
            for f, k, n in zip(felder, ("x", "y"), (self.p.breite, self.p.hoehe)):
                f.uebernimm((vorgabe(c, k) - 0.5) * n)
        zeile.append(self.beschriftung(tr("Position"), mitte))
        for f in felder:
            zeile.append(f)
        self.raute(zeile, c, "x", "y")
        self.ziel.append(zeile)

    def schalter(self, text, ziel, name, neu=False):
        """neu: Leiste danach neu aufbauen, weil andere Regler davon abhängen."""
        zeile = Gtk.Box()
        zeile.append(Gtk.Label(label=text, xalign=0, hexpand=True))
        s = Gtk.Switch(active=ziel[name] if name in ziel else vorgabe(ziel, name), valign=Gtk.Align.CENTER)
        s.update_property([Gtk.AccessibleProperty.LABEL], [text])
        s.connect("notify::active", lambda *_: (self.ed.aendere(ziel, name, s.get_active()), neu and self.fuelle()))
        zeile.append(s)
        self.ziel.append(zeile)
        return zeile

    def wahl(self, text, ziel, name, werte, neu=False):
        """Eine von wenigen Möglichkeiten: (Wert, Name, Symbol oder None)."""
        zeile = Gtk.Box()
        zeile.append(Gtk.Label(label=text, xalign=0, hexpand=True))
        g = Adw.ToggleGroup()
        g.add_css_class("wahl")
        for w, titel, bild in werte:
            g.add(Adw.Toggle(name=w, icon_name=bild, tooltip=titel) if bild else Adw.Toggle(name=w, label=titel))
        g.set_active_name(wert(ziel, name))
        g.connect("notify::active-name", lambda *_: (self.ed.aendere(ziel, name, g.get_active_name()), neu and self.fuelle()))
        zeile.append(g)
        self.ziel.append(zeile)

    def farbe(self, text, ziel, name, sonst=None):
        """sonst: was gilt, solange nichts gewählt ist."""
        zeile = Gtk.Box()
        zeile.append(Gtk.Label(label=text, xalign=0, hexpand=True))

        def rgba(v):
            f = Gdk.RGBA()
            f.parse(v or sonst)
            return f

        def jetzt():
            return "#%02x%02x%02x" % tuple(round(getattr(k.get_rgba(), n) * 255) for n in ("red", "green", "blue"))
        still = [False]

        def zeige(v):
            if (v or sonst) and (v or sonst).lower() != jetzt():
                still[0] = True
                k.set_rgba(rgba(v))
                still[0] = False
        k = Gtk.ColorDialogButton(dialog=Gtk.ColorDialog(with_alpha=False), rgba=rgba(self.jetzt(ziel, name)))
        k.connect("notify::rgba", lambda *_: still[0] or self.ed.aendere(ziel, name, jetzt()))
        self.folger.append((ziel, name, zeige))
        zeile.append(k)
        self.raute(zeile, ziel, name, sonst=sonst)
        zeile.set_spacing(4)
        self.ziel.append(zeile)

    def uebergang(self, text, c, links):
        """Art und Dauer des Übergangs; Ton kennt nur das Überblenden."""
        art, dauer, nachbar = self.p.uebergang(c, links)
        arten = [None, *(UEBERGAENGE if c["art"] in BILDER else ("blende",))]
        jetzt = art if dauer > 0 else None
        d = Gtk.DropDown(model=Gtk.StringList.new([tr("Ohne"), *(UEBERGAENGE[a] for a in arten[1:])]), selected=arten.index(jetzt), hexpand=True)
        d.update_property([Gtk.AccessibleProperty.LABEL], [tr("Übergang {text}", text=text)])
        d.connect("notify::selected", lambda *_: arten[d.get_selected()] != jetzt and GLib.idle_add(
            lambda: self.ed.uebergang(c, links, arten[d.get_selected()], dauer or 0.5)))
        feld = Zahlenfeld(tr("Dauer {text}", text=text), Einheit(" s", 1, 2), dauer, 0.05, 10, 0.1, lambda v: self.ed.uebergang(c, links, jetzt, v))
        feld.set_sensitive(jetzt is not None)
        zeile = Gtk.Box(spacing=6)
        zeile.append(self.beschriftung(text))
        zeile.append(d)
        zeile.append(feld)
        zeile.wahl, zeile.feld = d, feld
        if nachbar:
            zeile.set_tooltip_text(tr("Übergang zum Nachbarn, so lang wie die Überlappung"))
        self.uebergaenge[links] = zeile
        self.ziel.append(zeile)

    def farbwahl(self, c):
        """Farbe der Titelzeile in der Zeitachse."""
        zeile = Gtk.Box(spacing=7)
        jetzt = "#%02x%02x%02x" % tuple(round(v * 255) for v in clipfarbe(c))
        gruppe = None
        for name, w in CLIPFARBEN:
            k = Gtk.ToggleButton(tooltip_text=name, active=w == jetzt, group=gruppe, valign=Gtk.Align.CENTER)
            gruppe = gruppe or k
            k.update_property([Gtk.AccessibleProperty.LABEL], [name])
            k.add_css_class("clipfarbe")
            k.add_css_class("f" + w[1:])
            k.connect("toggled", lambda k, w=w: k.get_active() and self.ed.aendere(c, "marke", w))
            zeile.append(k)
        self.ziel.append(Gtk.Label(label=tr("Farbe in der Zeitleiste"), xalign=0))
        self.ziel.append(zeile)

    def knopf(self, text, tat, aendert=True):
        k = Gtk.Button(label=text)
        k.connect("clicked", lambda *_: (tat(), aendert and (self.ed.geaendert(), self.fuelle())))
        self.ziel.append(k)
        return k

    def trenner(self):
        self.ziel.append(Gtk.Separator(margin_top=6, margin_bottom=2))

    def hinweis(self, text):
        label = Gtk.Label(label=text, wrap=True, xalign=0)
        label.add_css_class("leise")
        self.ziel.append(label)


class _Darin:
    def __init__(self, inspektor, kasten):
        self.i, self.kasten = inspektor, kasten

    def __enter__(self):
        self.vorher, self.i.ziel = self.i.ziel, self.kasten

    def __exit__(self, *_):
        self.i.ziel = self.vorher
