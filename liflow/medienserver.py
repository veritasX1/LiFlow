"""Eigene Medienserver (Emby, Jellyfin, Immich) als Quelle im Medienfenster. Es wird nur gelesen: nichts umwandeln lassen, keine Wiedergabe melden, nichts ändern.
Das Zugriffszeichen steht nur im GNOME-Schlüsselbund und im Kopf der Anfragen, nie in Adressen, Dateien oder Meldungen.
Eine weitere Serverart ist eine Klasse mit erkenne(), suche(), bereiche(), einzelheiten() und original()."""
import datetime
import hashlib
import http.client
import http.server
import ipaddress
import json
import re
import secrets
import shutil
import socket
import ssl
import threading
import time
import urllib.parse
import uuid

from gi.repository import GLib

from . import VERSION, einstellungen, umgebung
from .i18n import tr

SEITE = 30                          # Treffer je Anfrage


class ServerFehler(Exception):
    def __init__(self, text, status=0):
        super().__init__(text)
        self.status = status


# ---- Adresse ----
def _daheim(name):
    """Steht der Rechner im eigenen Netz? Nur dorthin geht etwas unverschlüsselt."""
    try:
        return all(not ipaddress.ip_address(a[4][0].split("%")[0]).is_global for a in socket.getaddrinfo(name, None))
    except (OSError, ValueError) as e:
        raise ServerFehler(tr("Diese Adresse gibt es nicht: {name}", name=name)) from e


def adresse(text):
    """„server“, „server:8096“ oder ganze Adresse → mögliche Adressen, die wahrscheinlichste zuerst."""
    text = text.strip().rstrip("/")
    try:
        z = urllib.parse.urlsplit(text if "://" in text else "x://" + text)
        port = z.port
    except ValueError:
        z = None
    if not z or z.scheme not in ("http", "https", "x") or not z.hostname or z.username or re.search(r"\s", text):
        raise ServerFehler(tr("Diese Adresse ist ungültig."))
    pfad = re.sub(r"/web(/.*)?$|/api$", "", z.path)             # so steht sie oft im Browser, samt „#…“ und „?…“
    ort = f"[{z.hostname}]" if ":" in z.hostname else z.hostname
    if z.scheme == "x":
        aus = [("http", port)] + [("https", port)] if port and _daheim(z.hostname) else [("http", 8096), ("http", 2283), ("https", 443)] if _daheim(z.hostname) else [("https", port or 443)]
    else:
        aus = [(z.scheme, port or (443 if z.scheme == "https" else 80))]
    if aus[0][0] == "http" and not _daheim(z.hostname):
        raise ServerFehler(tr("Außerhalb deines Heimnetzes geht es nur verschlüsselt. Nimm eine Adresse mit https."))
    # Hinter dem Rechnernamen steht entweder ein Unterordner (Proxy) oder nur eine Seite der Oberfläche, etwa /photos: erst mit, dann ohne probieren.
    return [f"{a}://{ort}:{p}{x}" for a, p in aus for x in dict.fromkeys((pfad.rstrip("/"), ""))]


# ---- Server ----
class Server:
    """Verbindung zu einem Server. eintrag: {"id", "art", "name", "adresse", "benutzer", "nutzer"}; das Zeichen getrennt davon."""
    ZUGLEICH = 1                    # Anfragen
    arten = ("video", "bild", "musik")
    nur_schluessel = False

    def __init__(self, eintrag, zeichen=""):
        self.e, self.zeichen = eintrag, zeichen
        self.ort = urllib.parse.urlsplit(eintrag["adresse"])
        self.platz, self.frei = threading.BoundedSemaphore(self.ZUGLEICH), []

    def verbindung(self, frist):
        if self.ort.scheme == "https":
            return http.client.HTTPSConnection(self.ort.hostname, self.ort.port, timeout=frist, context=ssl.create_default_context())
        if not _daheim(self.ort.hostname):                      # der Name kann inzwischen woanders hinzeigen
            raise ServerFehler(tr("Außerhalb deines Heimnetzes geht es nur verschlüsselt. Nimm eine Adresse mit https."))
        return http.client.HTTPConnection(self.ort.hostname, self.ort.port, timeout=frist)

    def anfrage(self, k, pfad, methode="GET", daten=None, kopf=()):
        k.request(methode, self.ort.path + pfad, None if daten is None else json.dumps(daten), {"User-Agent": f"LiFlow/{VERSION}", "Accept-Encoding": "identity"} | self.kopf() | (
            {"Content-Type": "application/json"} if daten is not None else {}) | dict(kopf))
        return k.getresponse()

    def hole(self, pfad, methode="GET", daten=None, frist=10, hoechstens=16 << 20):
        with self.platz:
            for frisch in (False, True):
                k = None if frisch or not self.frei else self.frei.pop()
                neu, k = k is None, k or self.verbindung(frist)
                try:
                    a = self.anfrage(k, pfad, methode, daten)
                    aus = a.read(hoechstens)
                    if a.will_close or not a.isclosed():
                        k.close()
                    else:
                        self.frei.append(k)
                    break
                except ssl.SSLCertVerificationError as e:
                    raise ServerFehler(tr("Das Zertifikat des Servers ist ungültig.")) from e
                except (OSError, http.client.HTTPException) as e:
                    k.close()
                    if neu:                                     # eine alte Verbindung darf der Server inzwischen geschlossen haben
                        raise ServerFehler(tr("Der Server antwortet nicht.")) from e
        pruefe_status(a)
        return aus

    def json(self, pfad, **kw):
        try:
            return json.loads(self.hole(pfad, **kw) or b"null")
        except ValueError as e:
            raise ServerFehler(tr("Unter dieser Adresse antwortet kein Medienserver. Stimmt sie?"), -1) from e

    def zu(self):
        while self.frei:
            self.frei.pop().close()


def pruefe_status(a):
    if a.status in (401, 403):
        raise ServerFehler(tr("Der Server lehnt die Anmeldung ab."), a.status)
    if 300 <= a.status < 400:
        ziel = urllib.parse.urlsplit(a.getheader("Location") or "")
        raise ServerFehler(tr("Der Server leitet weiter. Trage diese Adresse ein: {ort}", ort=f"{ziel.scheme}://{ziel.netloc}" if ziel.netloc else "?"), a.status)
    if a.status >= 400:
        raise ServerFehler(tr("Der Server meldet Fehler {status}.", status=a.status), a.status)


class Emby(Server):
    """Emby und Jellyfin: gleiche Abfragen, Emby liegt unter /emby."""
    TYPEN = {"video": "Movie,Episode,Video,MusicVideo", "bild": "Photo", "musik": "Audio"}
    BIBLIOTHEKEN = {"video": ("movies", "tvshows", "homevideos", "musicvideos", "", "mixed"), "bild": ("homevideos", "photos", "", "mixed"), "musik": ("music", "audiobooks", "", "mixed")}
    mit_benutzer = True

    @classmethod
    def erkenne(cls, s):
        """Angaben zum Server, wenn er einer von dieser Art ist, sonst None."""
        for vor in ("/emby", ""):
            try:
                d = s.json(vor + "/System/Info/Public", frist=5)
            except ServerFehler as e:
                if e.status and e.status != 401:
                    continue
                raise
            if isinstance(d, dict) and d.get("Id") and d.get("Version"):
                jelly = "jellyfin" in str(d.get("ProductName") or "").lower()
                return {"art": "jellyfin" if jelly else "emby", "name": "Jellyfin" if jelly else "Emby", "version": str(d["Version"]), "vor": "" if jelly else vor}
        return None

    def kopf(self):
        geraet = einstellungen.WERTE["geraet"]
        if not geraet:
            geraet = str(uuid.uuid4())
            einstellungen.setze("geraet", geraet)
        angabe = f'MediaBrowser Client="LiFlow", Device="Linux", DeviceId="{geraet}", Version="{VERSION}"' + (f', Token="{self.zeichen}"' if self.zeichen else "")
        return {"Authorization": angabe, "X-Emby-Authorization": angabe} | ({"X-Emby-Token": self.zeichen} if self.zeichen else {})

    # ---- Anmelden ----
    def anmelden(self, benutzer, passwort):
        """(Zeichen, Benutzernummer, Name). Das Passwort wird nur hier gebraucht."""
        try:
            d = self.json("/Users/AuthenticateByName", methode="POST", daten={"Username": benutzer, "Pw": passwort})
            return d["AccessToken"], d["User"]["Id"], d["User"].get("Name") or benutzer
        except ServerFehler as e:
            if e.status in (400, 401, 403):
                raise ServerFehler(tr("Benutzername oder Passwort stimmen nicht."), e.status) from e
            raise
        except (KeyError, TypeError) as e:
            raise ServerFehler(tr("Unter dieser Adresse antwortet kein Medienserver. Stimmt sie?")) from e

    def benutzer(self):
        """Mit einem API-Schlüssel: [(Nummer, Name)]"""
        try:
            return [(b["Id"], b.get("Name") or "?") for b in self.json("/Users")]
        except ServerFehler as e:
            raise ServerFehler(tr("Der API-Schlüssel stimmt nicht."), e.status) if e.status in (401, 403) else e

    def abmelden(self):
        self.hole("/Sessions/Logout", methode="POST", daten={}, frist=4)

    # ---- Suchen ----
    def bereiche(self, art):
        """Bibliotheken, die der Benutzer sehen darf: [(Nummer, Name)]"""
        if not hasattr(self, "_bibliotheken"):
            self._bibliotheken = self.json(f"/Users/{self.e['benutzer']}/Views").get("Items", [])
        return [(b["Id"], b.get("Name") or "?") for b in self._bibliotheken if (b.get("CollectionType") or "") in self.BIBLIOTHEKEN[art]]

    def suche(self, q, art, bereich=None, seite=0):
        """(Treffer, gibt es noch mehr?). Ohne Suchwort die neuesten."""
        p = {"Recursive": "true", "IncludeItemTypes": self.TYPEN[art], "ExcludeLocationTypes": "Virtual", "StartIndex": seite * SEITE, "Limit": SEITE,
             "EnableTotalRecordCount": "false", "EnableUserData": "false", "ImageTypeLimit": 1, "EnableImageTypes": "Primary,Backdrop,Thumb"}
        if q:
            p["SearchTerm"] = q
        else:
            p |= {"SortBy": "DateCreated,SortName", "SortOrder": "Descending"}
        if bereich:
            p["ParentId"] = bereich
        liste = self.json(f"/Users/{self.e['benutzer']}/Items?" + urllib.parse.urlencode(p)).get("Items", [])
        return [self.treffer(i, art) for i in liste if i.get("Id")], len(liste) == SEITE

    def treffer(self, i, art):
        titel, dazu = i.get("Name") or tr("Ohne Titel"), str(i.get("ProductionYear") or "")
        if i.get("Type") == "Episode":
            nummer = "".join(f"{b}{i[k]}" for b, k in (("S", "ParentIndexNumber"), ("E", "IndexNumber")) if i.get(k) is not None)
            dazu = " ".join(filter(None, (i.get("SeriesName"), nummer)))
        elif art == "musik":
            dazu = ", ".join(i.get("Artists") or []) or i.get("Album") or ""
        nr, bild = urllib.parse.quote(str(i["Id"])), None
        if i.get("BackdropImageTags") and art == "video":
            bild = f"/Items/{nr}/Images/Backdrop/0"
        elif "Primary" in (i.get("ImageTags") or {}):
            bild = f"/Items/{nr}/Images/Primary"
        return {"id": f"{self.e['id']}-{i['Id']}", "server": self.e["id"], "nr": str(i["Id"]), "art": art, "titel": titel, "urheber": dazu, "lizenz": "", "quelle": self.e["name"],
                "dauer": (i.get("RunTimeTicks") or 0) / 1e7, "vorschau": bild and bild + "?maxWidth=320&quality=80", "endung": ""}

    def einzelheiten(self, t):
        """Genaue Dauer und Größe der Datei; erst, wenn jemand sie einsetzen will."""
        d = self.json(f"/Users/{self.e['benutzer']}/Items/{urllib.parse.quote(t['nr'])}?Fields=MediaSources")
        quellen = [q for q in d.get("MediaSources") or [] if (q.get("Protocol") or "File") == "File"] or [{}]
        return t | {"dauer": (quellen[0].get("RunTimeTicks") or d.get("RunTimeTicks") or 0) / 1e7, "groesse": quellen[0].get("Size") or d.get("Size") or 0, "fassung": quellen[0].get("Id")}

    def original(self, t):
        """Pfad zur unveränderten Datei"""
        nr = urllib.parse.quote(t["nr"])
        if t["art"] == "bild":
            return f"/Items/{nr}/Download"
        return f"/{'Videos' if t['art'] == 'video' else 'Audio'}/{nr}/stream?static=true" + (f"&MediaSourceId={urllib.parse.quote(t['fassung'])}" if t.get("fassung") else "")


class Immich(Server):
    """Immich ab Fassung 1.106 (geprüft an der Beschreibung der API 3.2.2). Nur Aufnahmen, die auch in der Zeitleiste stehen: nie der gesperrte Ordner,
    nie der Papierkorb, Archiviertes nur auf Wunsch."""
    ZUGLEICH = 4
    arten = ("video", "bild")
    nur_schluessel = True
    NOETIG, WAHLWEISE = ("asset.read", "asset.view", "asset.download"), ("album.read", "person.read")
    LESBAR = ("image/jpeg", "image/png", "image/webp", "image/gif")

    @classmethod
    def erkenne(cls, s):
        try:
            if s.json("/api/server/ping", frist=5) != {"res": "pong"}:
                return None
            v = s.json("/api/server/version", frist=5)
        except ServerFehler as e:
            if e.status:
                return None
            raise
        return {"art": "immich", "name": "Immich", "version": ".".join(str(v.get(k, "?")) for k in ("major", "minor", "patch")), "vor": ""}

    def kopf(self):
        return {"x-api-key": self.zeichen} if self.zeichen else {}

    def pruefe_rechte(self):
        """Hinweis auf fehlende freiwillige Rechte; fehlt ein nötiges, ein Fehler, der es nennt."""
        try:
            hat = self.json("/api/api-keys/me").get("permissions") or []
        except ServerFehler as e:
            raise ServerFehler(tr("Der API-Schlüssel stimmt nicht."), e.status) if e.status in (400, 401, 403) else e
        fehlt = lambda rechte: [r for r in rechte if "all" not in hat and r not in hat]
        if f := fehlt(self.NOETIG):
            raise ServerFehler(tr("Dem API-Schlüssel fehlen Rechte: {rechte}", rechte=", ".join(f)))
        f = fehlt(self.WAHLWEISE)
        return tr("Alben und Personen erscheinen nur mit diesen Rechten: {rechte}", rechte=", ".join(f)) if f else ""

    # ---- Suchen ----
    def bereiche(self, art):
        """[(Nummer, Name)] oder [(None, Name des Menüs, [(Nummer, Name), …])]"""
        aus = [("favoriten", tr("Favoriten"))]

        def menue(name, hole):
            try:
                if eintraege := hole():
                    aus.append((None, name, eintraege))
            except ServerFehler as e:                       # Recht fehlt oder diese Fassung kennt es nicht
                if not e.status:
                    raise
        menue(tr("Monate"), lambda: [("m:" + b["timeBucket"][:7], monat(b["timeBucket"])) for b in self.json("/api/timeline/buckets?visibility=timeline&order=desc")])
        menue(tr("Alben"), lambda: [("a:" + a["id"], a.get("albumName") or "?") for a in sorted(self.json("/api/albums"), key=lambda a: a.get("endDate") or "", reverse=True) if a.get("assetCount")])
        menue(tr("Personen"), lambda: [("p:" + p["id"], p["name"]) for p in self.json("/api/people?withHidden=false&size=500").get("people", []) if p.get("name") and not p.get("isHidden")])
        return [*aus, ("archiv", tr("Archiv"))]

    def suche(self, q, art, bereich=None, seite=0):
        p = {"type": "VIDEO" if art == "video" else "IMAGE", "size": SEITE, "page": seite + 1, "visibility": "archive" if bereich == "archiv" else "timeline"}
        was, _, nummer = (bereich or "").partition(":")
        if was == "favoriten":
            p["isFavorite"] = True
        elif was in ("a", "p"):
            p["albumIds" if was == "a" else "personIds"] = [nummer]
        zeit = zeitraum(nummer) if was == "m" else None
        if q and not zeit and (zeit := zeitraum(q)):        # „2024“, „12.2024“ oder „24.12.2024“
            q = ""
        if zeit:
            p |= {"takenAfter": zeit[0], "takenBefore": zeit[1]}
        nach_namen = {"order": "desc", "withDeleted": False}
        if not q:
            return self.frage("metadata", p | nach_namen, art)
        if self.klug():
            try:
                return self.frage("smart", p | {"query": q}, art)
            except ServerFehler as e:
                if e.status < 500:                          # die Bilderkennung läuft oft getrennt und kann ausfallen
                    raise
        for feld in ("originalFileName", "city", "country"):
            aus = self.frage("metadata", p | nach_namen | {feld: q}, art)
            if aus[0]:
                break
        return aus

    def klug(self):
        if not hasattr(self, "_klug"):
            self._klug = bool(self.json("/api/server/features").get("smartSearch"))
        return self._klug

    def frage(self, wie, p, art):
        d = self.json("/api/search/" + wie, methode="POST", daten=p)["assets"]
        erlaubt = {p["visibility"], None}
        return [self.treffer(a, art) for a in d.get("items", []) if a.get("type") == p["type"] and not a.get("isTrashed") and a.get("visibility") in erlaubt], bool(d.get("nextPage"))

    def treffer(self, a, art):
        dauer = a.get("duration") or 0                      # früher „0:00:12.345“, jetzt Millisekunden
        if isinstance(dauer, str):
            dauer = sum(float(x) * 60 ** i for i, x in enumerate(reversed(dauer.split(":")))) if re.fullmatch(r"[\d:.]+", dauer) else 0
        else:
            dauer /= 1000
        nr, tag = urllib.parse.quote(a["id"]), str(a.get("localDateTime") or a.get("fileCreatedAt") or "")[:10]
        return {"id": f"{self.e['id']}-{a['id']}", "server": self.e["id"], "nr": a["id"], "art": art, "titel": re.sub(r"\.\w{2,5}$", "", a.get("originalFileName") or "") or tr("Ohne Titel"),
                "urheber": datum(tag), "lizenz": "", "quelle": self.e["name"], "dauer": dauer if art == "video" else 0, "vorschau": f"/api/assets/{nr}/thumbnail?size=thumbnail", "endung": "",
                "bewegung": a.get("livePhotoVideoId") if art == "bild" else None}

    def einzelheiten(self, t):
        d = self.json("/api/assets/" + urllib.parse.quote(t["nr"]))
        dauer = self.treffer(d, "video")["dauer"] or t["dauer"]
        return t | {"dauer": dauer, "groesse": (d.get("exifInfo") or {}).get("fileSizeInByte") or 0, "typ": d.get("originalMimeType") or ""}

    def original(self, t):
        nr = urllib.parse.quote(t["nr"])
        if t["art"] == "bild" and (t if "typ" in t else self.einzelheiten(t))["typ"] not in self.LESBAR:
            return f"/api/assets/{nr}/thumbnail?size=preview"       # HEIC, RAW und andere: die große Vorschau, die der Server schon hat
        return f"/api/assets/{nr}/original"

    def abmelden(self):
        pass


def zeitraum(text):
    """„2024“, „12.2024“, „2024-12“ oder „24.12.2024“ → (Anfang, Ende) als Zeitangaben, sonst None"""
    m = re.fullmatch(r"(?:(?:(\d{1,2})\.)?(\d{1,2})\.)?((?:18|19|20)\d\d)|((?:18|19|20)\d\d)-(\d\d)", text.strip())
    if not m:
        return None
    jahr, mon, tag = int(m[3] or m[4]), int(m[2] or m[5] or 0), int(m[1] or 0)
    try:
        ab = datetime.datetime(jahr, mon or 1, tag or 1)
    except ValueError:
        return None
    bis = ab + datetime.timedelta(days=1) if tag else datetime.datetime(jahr + (mon in (0, 12)), mon % 12 + 1 if mon else 1, 1)
    return f"{ab:%Y-%m-%dT%H:%M:%S}.000Z", f"{bis - datetime.timedelta(milliseconds=1):%Y-%m-%dT%H:%M:%S}.999Z"


def datum(tag):
    try:
        return time.strftime(tr("%d.%m.%Y, %H:%M").split(",")[0], time.strptime(tag, "%Y-%m-%d"))
    except ValueError:
        return ""


def monat(tag):
    try:
        return GLib.DateTime.new_local(*map(int, tag[:7].split("-")), 1, 0, 0, 0).format("%OB %Y")
    except (TypeError, ValueError, AttributeError):
        return tag[:7]


KLASSEN = {"emby": Emby, "jellyfin": Emby, "immich": Immich}


# ---- Eingetragene Server ----
_offen = {}


def liste():
    return einstellungen.WERTE["medienserver"]


def server(nummer):
    if nummer not in _offen:
        e = next((e for e in liste() if e["id"] == nummer), None)
        if not e:
            raise ServerFehler(tr("Dieser Medienserver ist nicht mehr eingetragen."))
        zeichen = einstellungen.geheim("medienserver-" + nummer)
        if not zeichen:
            raise ServerFehler(tr("Der Zugang zu „{name}“ fehlt im Schlüsselbund. Trage den Server neu ein.", name=e["name"]))
        _offen[nummer] = KLASSEN[e["art"]](e, zeichen)
    return _offen[nummer]


def pruefe(text, benutzer="", passwort="", schluessel=""):
    """Adresse finden, Art erkennen, anmelden → (Eintrag ohne Nummer, Zeichen, Benutzerauswahl). Noch wird nichts gemerkt."""
    fehler = None
    for a in adresse(text):
        s = _Unbekannt({"id": "", "adresse": a})
        try:
            for klasse in dict.fromkeys(KLASSEN.values()):
                if was := klasse.erkenne(s):
                    break
            else:
                fehler = ServerFehler(tr("Unter dieser Adresse antwortet kein Emby-, Jellyfin- oder Immich-Server."))
                continue
            break
        except ServerFehler as e:
            fehler = fehler or e
        finally:
            s.zu()
    else:
        raise fehler
    e = {"art": was["art"], "name": was["name"], "adresse": a + was["vor"], "version": was["version"], "benutzer": "", "nutzer": "", "angemeldet": not schluessel, "id": ""}
    if klasse.nur_schluessel and not schluessel:
        raise ServerFehler(tr("{name} braucht einen API-Schlüssel statt Benutzer und Passwort.", name=e["name"]))
    s, auswahl = klasse(e, schluessel), []
    try:
        if klasse.nur_schluessel:
            e["hinweis"] = s.pruefe_rechte()
        elif schluessel:
            auswahl = s.benutzer()
            if not auswahl:
                raise ServerFehler(tr("Der API-Schlüssel stimmt nicht."))
            e["benutzer"], e["nutzer"] = auswahl[0]
        else:
            schluessel, e["benutzer"], e["nutzer"] = s.anmelden(benutzer, passwort)
    finally:
        s.zu()
    return e, schluessel, auswahl


class _Unbekannt(Server):
    def kopf(self):
        return {}


def eintragen(eintrag, zeichen, name=""):
    e = {k: v for k, v in eintrag.items() if k != "hinweis"} | {"id": uuid.uuid4().hex[:12]}
    name = (name.strip() or e["name"])[:40]
    namen, e["name"], n = {x["name"] for x in liste()}, name, 2
    while e["name"] in namen:
        e["name"], n = f"{name} {n}", n + 1
    einstellungen.setze_geheim("medienserver-" + e["id"], zeichen, tr("LiFlow – Medienserver {name}", name=e["name"]))
    einstellungen.setze("medienserver", [*liste(), e])
    return e


def vergiss(eintrag, zeichen):
    """Eine Anmeldung, die doch nicht gebraucht wird, beim Server wieder beenden. Einen API-Schlüssel lässt LiFlow bestehen."""
    if eintrag["angemeldet"]:
        s = KLASSEN[eintrag["art"]](eintrag, zeichen)
        try:
            s.abmelden()
        except ServerFehler:
            pass
        s.zu()


def entfernen(nummer):
    e = next(e for e in liste() if e["id"] == nummer)
    zeichen = einstellungen.geheim("medienserver-" + nummer)
    if s := _offen.pop(nummer, None):
        s.zu()
    einstellungen.setze("medienserver", [x for x in liste() if x["id"] != nummer])
    einstellungen.setze_geheim("medienserver-" + nummer, None)
    shutil.rmtree(_ablage(nummer), ignore_errors=True)
    if zeichen:
        threading.Thread(target=vergiss, args=(e, zeichen), daemon=True).start()


def entferne_alle():
    """Beim Deinstallieren: überall abmelden und jeden Zugang aus dem Schlüsselbund nehmen."""
    for e in list(liste()):
        zeichen = einstellungen.geheim("medienserver-" + e["id"])
        einstellungen.setze_geheim("medienserver-" + e["id"], None)
        if zeichen:
            vergiss(e, zeichen)
    einstellungen.setze("medienserver", [])


# ---- Vorschaubilder ----
def _ablage(nummer):
    return umgebung.cache() / "medienserver" / nummer


def vorschau(t):
    """Kleines Bild, einen Tag lang gemerkt; None, wenn es keins gibt."""
    if not t.get("vorschau"):
        return None
    ordner = _ablage(t["server"])
    pfad = ordner / hashlib.sha1((t["nr"] + t["vorschau"]).encode()).hexdigest()
    try:
        if not pfad.exists() or time.time() - pfad.stat().st_mtime > 86400:
            daten = server(t["server"]).hole(t["vorschau"], hoechstens=4 << 20)
            if not any(e["id"] == t["server"] for e in liste()):            # inzwischen entfernt
                return None
            ordner.mkdir(parents=True, exist_ok=True, mode=0o700)
            neu = pfad.with_name(f"{pfad.name}.{time.monotonic_ns()}")
            neu.write_bytes(daten)
            neu.replace(pfad)
        return pfad
    except (ServerFehler, OSError):
        return None


def raeume_auf():
    for p in (umgebung.cache() / "medienserver").glob("*/*"):
        try:
            if time.time() - p.stat().st_mtime > 86400:
                p.unlink()
        except OSError:
            pass


# ---- Datei lesen ----
def _kleiner_puffer(ort, frist, _von=None):
    fehler = None
    for familie, typ, proto, _n, ziel in socket.getaddrinfo(*ort, type=socket.SOCK_STREAM):
        s = socket.socket(familie, typ, proto)
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 18)      # vor dem Verbinden, sonst gilt es nicht für das Fenster
            s.settimeout(frist)
            s.connect(ziel)
            return s
        except OSError as e:
            s.close()
            fehler = e
    raise fehler or OSError("keine Adresse")


class Bruecke:
    """Reicht eine Datei des Servers an ffmpeg und GStreamer weiter: nur auf diesem Rechner, unter einer zufälligen Adresse und nur, solange sie gebraucht wird.
    So steht das Zugriffszeichen nie in einer Befehlszeile, und es fließen nur die Teile, die wirklich gelesen werden."""

    def __init__(self, s, pfad):
        self.bytes, self.fehler, self.offen = 0, None, set()
        bruecke, ort = self, "/" + secrets.token_urlsafe(24)

        class Anfrage(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_):
                pass

            def do_GET(self):
                self.close_connection = True
                if self.path != ort:
                    self.send_error(404)
                    return
                k = None
                try:
                    k = s.verbindung(30)
                    k._create_connection = _kleiner_puffer          # Beim Springen soll möglichst wenig umsonst vom Server kommen
                    self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 1 << 17)
                    bruecke.offen.add(k)
                    a = s.anfrage(k, pfad, self.command, kopf=[("Range", self.headers["Range"])] if self.headers["Range"] else [])
                    if a.status != 416:
                        pruefe_status(a)
                except (ServerFehler, OSError, http.client.HTTPException) as e:
                    if bruecke.offen is not None:
                        bruecke.fehler = e if isinstance(e, ServerFehler) else ServerFehler(tr("Der Server antwortet nicht."))
                    if k:
                        k.close()
                    self.send_error(502)
                    return
                rest = int(a.getheader("Content-Length") or -1)
                try:
                    self.send_response(a.status)
                    for name in ("Content-Type", "Content-Length", "Content-Range", "Accept-Ranges"):
                        if a.getheader(name):
                            self.send_header(name, a.getheader(name))
                    self.send_header("Connection", "close")
                    self.end_headers()
                    while self.command != "HEAD":
                        try:
                            block = a.read1(1 << 16)
                        except (OSError, http.client.HTTPException, ValueError):
                            block = b""
                        if not block:
                            if rest > 0 and bruecke.offen is not None:
                                bruecke.fehler = ServerFehler(tr("Die Übertragung ist abgebrochen."))
                            break
                        rest -= len(block)
                        bruecke.bytes += len(block)
                        self.wfile.write(block)
                except OSError:                                 # genug gelesen oder an eine andere Stelle gesprungen
                    pass
                finally:
                    k.close()
                    if bruecke.offen is not None:
                        bruecke.offen.discard(k)
            do_HEAD = do_GET
        self.dienst = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Anfrage)
        self.dienst.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.dienst.server_address[1]}{ort}"
        threading.Thread(target=self.dienst.serve_forever, args=(0.1,), daemon=True).start()

    def zu(self):
        offen, self.offen = self.offen, None
        self.dienst.shutdown()
        self.dienst.server_close()
        for k in list(offen or ()):
            try:
                k.sock and k.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.zu()


def oeffne(t):
    s = server(t["server"])
    return Bruecke(s, s.original(t))
