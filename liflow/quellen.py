"""Freie Medien ohne Heimserver: direkte Suche bei mehreren Archiven, alle ohne Schlüssel. Gleiche Regeln wie der Heimserver:
nur Lizenzen, die Bearbeiten und jede Nutzung erlauben (kein NC, kein ND).
Alle Quellen suchen gleichzeitig, jede zeigt ihre Treffer sofort, nach FRIST ist Schluss. Eine neue Quelle ist ein Eintrag in QUELLEN."""
import gzip
import hashlib
import html
import http.client
import json
import queue
import re
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import namedtuple

from . import umgebung

KENNUNG = {"User-Agent": "FreeMediaSearch/1.0 (desktop video editor)"}
MUSEUM = {"AIC-User-Agent": KENNUNG["User-Agent"]}       # so will das Art Institute of Chicago Programme erkennen
COMMONS, OPENVERSE = "https://commons.wikimedia.org/w/api.php?", "https://api.openverse.org/v1/"
HERKUNFT = {"wikimedia_audio": "Wikimedia Commons", "wikimedia": "Wikimedia Commons", "jamendo": "Jamendo", "freesound": "Freesound",
            "ccmixter": "ccMixter", "flickr": "Flickr"}


def abruf(url, frist=20):
    if not url.startswith("https://"):
        raise ValueError(url[:60])
    for versuch in range(3):
        try:
            a = urllib.request.urlopen(urllib.request.Request(url, headers=KENNUNG | (MUSEUM if urllib.parse.urlsplit(url).hostname == "www.artic.edu" else {})), timeout=frist)
            break
        except urllib.error.HTTPError as e:         # kurz gebremst: warten; eine lange Sperre gleich melden
            warten = e.headers.get("Retry-After") or str(2 + 2 * versuch)
            if e.code not in (429, 503) or versuch == 2 or not warten.isdigit() or int(warten) > 8:
                raise
            e.close()
        time.sleep(int(warten))
    if not a.geturl().startswith("https://"):       # nach einer Weiterleitung
        a.close()
        raise ValueError(a.geturl()[:60])
    return a


# ---- Verbindungen für die Suche ----
class Gesperrt(OSError):
    """Die Quelle bremst uns; bis dahin wird sie ausgelassen."""
    code = 429


class Leitung:
    """Eine offene Verbindung je Anbieter, darauf höchstens eine Anfrage zugleich."""

    def __init__(self, name):
        self.name, self.k, self.sperre, self.runde = name, None, threading.Lock(), 0

    def abbrechen(self):
        self.runde += 1
        k = self.k
        if k and k.sock:
            try:
                k.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def _zu(self):
        if self.k:
            self.k.close()
        self.k = None

    def hole(self, pfad):
        """(Status, Kopfzeilen, Daten)"""
        runde = self.runde
        with self.sperre:
            while True:
                if runde != self.runde:
                    raise OSError("abgebrochen")
                frisch = self.k is None
                if frisch:
                    self.k = http.client.HTTPSConnection(self.name, timeout=FRIST)
                try:
                    self.k.request("GET", pfad, headers=KENNUNG | {"Accept-Encoding": "gzip"})
                    a = self.k.getresponse()
                    daten = a.read(8 << 20)
                    if a.will_close or not a.isclosed():
                        self._zu()
                    if a.getheader("Content-Encoding") == "gzip":
                        daten = gzip.decompress(daten)
                    return a.status, a.headers, daten
                except (OSError, EOFError, http.client.HTTPException) as e:
                    self._zu()
                    if frisch or isinstance(e, TimeoutError):       # eine alte Verbindung darf der Anbieter inzwischen geschlossen haben
                        raise OSError(str(e) or type(e).__name__) from e


_leitungen, _sperren = {}, None


def _sperrliste():
    global _sperren
    if _sperren is None:
        try:
            _sperren = {k: float(v) for k, v in json.loads((umgebung.cache() / "sperren.json").read_text()).items()}
        except (OSError, ValueError, AttributeError):
            _sperren = {}
    return _sperren


def _sperre(name, sekunden):
    """Gilt auch nach einem Neustart: Manche Anbieter sperren für einen Tag, und jede weitere Anfrage verlängert das nur."""
    liste = _sperrliste()
    liste[name] = time.time() + min(max(sekunden, 60), 2 * 86400)
    try:
        (umgebung.cache() / "sperren.json").write_text(json.dumps({k: v for k, v in list(liste.items()) if v > time.time()}))
    except OSError:
        pass


def _json(url):
    teile = urllib.parse.urlsplit(url)
    if teile.scheme != "https":
        raise ValueError(url[:60])
    if _sperrliste().get(teile.hostname, 0) > time.time():
        raise Gesperrt(teile.hostname)
    leitung = _leitungen.setdefault(teile.hostname, Leitung(teile.hostname))
    for versuch in (0, 1):
        status, kopf, daten = leitung.hole(f"{teile.path}?{teile.query}" if teile.query else teile.path)
        if status in (429, 502, 503):
            warten = kopf.get("Retry-After") or ""
            _sperre(teile.hostname, int(warten) if warten.isdigit() else 60)
            raise Gesperrt(teile.hostname)
        if status != 200:
            raise OSError(f"{teile.hostname}: {status}")
        d = json.loads(daten)
        if not isinstance(d, dict) or "error" not in d:
            return d
        if versuch or "busy" not in str(d["error"]):
            raise OSError(str(d["error"])[:80])
        time.sleep(0.7)                             # Commons meldet kurze Überlastung mit Status 200


def _text(h):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", h or ""))).strip()[:120]


def _urheber(h):
    """Bei Commons steht hier manchmal ein ganzer Satz („This video is a work by …“); gebraucht wird der Name."""
    t = _text(h)
    if m := re.search(r"\buser[: ]+(\S{2,40})", t, re.I):
        return m[1].rstrip(".,;:")
    if len(t) > 50:
        m = re.search(r"\b(?:by|von)\s+(.{2,50}?)(?=[,;:()]|\.\s|\.?$)", t, re.I)
        t = m[1].strip() if m else t[:47].rstrip() + "…"
    return t


def _endung(url):
    return urllib.parse.urlsplit(url).path.rsplit(".", 1)[-1].lower()[:5]


def commons(q, art, seite):
    such = {"video": "filetype:video", "bild": "filetype:bitmap", "gif": "filemime:image/gif"}.get(art, "filetype:audio")
    d = _json(COMMONS + urllib.parse.urlencode({
        "action": "query", "format": "json", "generator": "search", "gsrnamespace": 6, "gsrsearch": f"{such} {q}", "gsrlimit": 24, "gsroffset": seite * 24,
        "prop": "imageinfo|videoinfo", "iiprop": "url|size|mime|extmetadata", "iiurlwidth": 320,
        "iiextmetadatafilter": "LicenseShortName|Artist|ObjectName", "viprop": "derivatives"}))
    aus = []
    for s in sorted(d.get("query", {}).get("pages", {}).values(), key=lambda s: s.get("index", 0)):
        ii = (s.get("imageinfo") or [{}])[0]
        m = {k: v.get("value") for k, v in (ii.get("extmetadata") or {}).items()}
        lizenz, datei, bild = _text(m.get("LicenseShortName")), (ii.get("url") or "").split("?")[0], (ii.get("thumburl") or "").split("?")[0]
        if not datei or not lizenz or re.search(r"\bNC\b|\bND\b|non-?commercial|no-?deriv", lizenz, re.I):
            continue
        if art == "video":                          # größte Fassung bis 720p, sonst das Original
            kleiner = [x for x in (s.get("videoinfo") or [{}])[0].get("derivatives", []) if "vp9" in x.get("type", "") and (x.get("height") or 0) <= 720]
            if kleiner:
                datei = max(kleiner, key=lambda x: x.get("height") or 0)["src"].split("?")[0]
        if art == "bild" and (ii.get("width") or 0) > 1920 and "/thumb/" in bild:
            datei = re.sub(r"/\d+px-", "/1920px-", bild)
        aus.append({"id": f"c{s['pageid']}", "titel": _text(m.get("ObjectName")) or s["title"], "urheber": _urheber(m.get("Artist")), "lizenz": lizenz,
                    "quelle": "Wikimedia Commons", "dauer": ii.get("duration") or 0, "vorschau": bild or None, "datei": datei, "endung": _endung(datei)})
    return aus


def openverse(q, art, seite, sensibel=False):
    """sensibel: auch Treffer, die Openverse als sensibel markiert; ohne den Parameter lässt es sie weg."""
    p = {"q": q, "page_size": 20, "page": seite + 1, "license_type": "commercial,modification"} | ({"mature": "true"} if sensibel else {})
    p |= {"gif": {"extension": "gif"}, "geraeusch": {"source": "freesound"}, "musik": {"source": "jamendo,wikimedia_audio"}}.get(art, {})
    d = _json(OPENVERSE + ("images/?" if art in ("bild", "gif") else "audio/?") + urllib.parse.urlencode(p))
    aus = []
    for r in d.get("results", []):
        lz, url = (r.get("license") or "").lower(), r.get("url") or ""
        if not lz or {"nc", "nd"} & set(lz.split("-")) or not url.startswith("https://"):
            continue
        vorschau = r.get("thumbnail")
        if m := re.match(r"https://upload\.wikimedia\.org/wikipedia/commons/(\w/\w\w)/([^/?]+)", url):     # Openverse hat für Wikimedia keine Vorschau
            vorschau = f"https://upload.wikimedia.org/wikipedia/commons/thumb/{m[1]}/{m[2]}/330px-{m[2]}" if (r.get("width") or 0) > 330 else url
        endung = (r.get("filetype") or _endung(url)).lower()[:5]
        aus.append({"id": "o" + r["id"], "titel": _text(r.get("title")), "urheber": _text(r.get("creator")),
                    "lizenz": {"cc0": "CC0", "pdm": "Public Domain"}.get(lz, f"CC {lz.upper()} {r.get('license_version') or ''}".strip()),
                    "quelle": HERKUNFT.get(r.get("source"), f"Openverse ({r.get('source') or '?'})"), "dauer": (r.get("duration") or 0) / 1000,
                    "vorschau": vorschau, "datei": url, "endung": "mp3" if endung == "mp32" else endung})
    return aus


def _lizenz(url):
    """Kurzname der Lizenz zu ihrer Adresse, None bei NC, ND oder Unbekanntem."""
    u = (url or "").lower()
    if "publicdomain/zero" in u:
        return "CC0"
    if "publicdomain/mark" in u:
        return "Public Domain"
    m = re.search(r"licenses/(by(?:-sa)?)/([\d.]+)", u)
    return f"CC {m[1].upper()} {m[2]}" if m else None


def _sekunden(t):
    try:
        n = 0.0
        for x in str(t).split(":"):
            n = n * 60 + float(x)
        return n
    except ValueError:
        return 0


def _treffer(nr, titel, urheber, lizenz, quelle, datei, vorschau, endung, dauer=0, weg=None):
    """weg: datei ist nicht die Datei selbst, sondern führt erst beim Einsetzen über aufloesen() zu ihr."""
    return {"id": nr, "titel": _text(titel), "urheber": _text(urheber), "lizenz": lizenz, "quelle": quelle, "dauer": dauer or 0, "vorschau": vorschau,
            "datei": datei, "endung": endung, **({"weg": weg} if weg else {})}


def _https(url):
    return re.sub("^http://", "https://", url or "")


# Server, die Downloads verweigern (gemessen am 25.12.2026: nicht freigegeben oder 403); weitere merkt sich LiFlow für eine Woche
ABLEHNEND = {"peertube.dngr.us", "video.igem.org", "video.echelon.pl"}
_abgelehnt = None


def _ablehnungen():
    global _abgelehnt
    if _abgelehnt is None:
        try:
            _abgelehnt = {k: float(v) for k, v in json.loads((umgebung.cache() / "abgelehnt.json").read_text()).items() if v > time.time() - 7 * 86400}
        except (OSError, ValueError, AttributeError, TypeError):
            _abgelehnt = {}
    return _abgelehnt


def lehnt_ab(t):
    """Dieses Medium gab es nicht herunterzuladen. Beim zweiten Mal gilt das für den ganzen PeerTube-Server."""
    liste, server = _ablehnungen(), t["quelle"]
    liste[t["id"]] = time.time()
    if server.startswith("PeerTube ("):
        liste[server if server + "?" in liste else server + "?"] = time.time()
    try:
        (umgebung.cache() / "abgelehnt.json").write_text(json.dumps(liste))
    except OSError:
        pass


def ladbar(t):
    liste = _ablehnungen()
    return t["id"] not in liste and t["quelle"] not in liste


def peertube(q, art, seite, sensibel=False):
    d = _json("https://sepiasearch.org/api/v1/search/videos?" + urllib.parse.urlencode(
        {"search": q, "count": 40, "start": seite * 40, "licenceOneOf": (1, 2, 7), "nsfw": "both" if sensibel else "false"}, doseq=True))
    aus = []
    for v in d.get("data", []):
        server, lizenz = (v.get("account") or {}).get("host") or "", {1: "CC BY", 2: "CC BY-SA", 7: "Public Domain"}.get((v.get("licence") or {}).get("id"))
        if not lizenz or v.get("isLive") or server in ABLEHNEND or not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", server) or not re.fullmatch(r"[0-9a-f-]{36}", v.get("uuid") or ""):
            continue
        aus.append(_treffer("p" + v["uuid"], v.get("name"), v["account"].get("displayName"), lizenz, f"PeerTube ({server})", f"https://{server}/api/v1/videos/{v['uuid']}",
                            v.get("thumbnailUrl"), "mp4", v.get("duration"), "peertube"))
    return aus


def nasa(q, art, seite):
    typ = {"video": "video", "bild": "image"}.get(art, "audio")
    d = _json("https://images-api.nasa.gov/search?" + urllib.parse.urlencode({"q": q, "media_type": typ, "page": seite + 1, "page_size": 20}))
    aus = []
    for i in d.get("collection", {}).get("items", []):
        m = (i.get("data") or [{}])[0]
        if not m.get("nasa_id") or re.search(r"©|copyright|all rights reserved", " ".join(str(m.get(k) or "") for k in ("description", "title", "photographer", "secondary_creator")), re.I):
            continue                                # Fremdes, das die NASA mit Erlaubnis zeigt
        bilder = [x for x in i.get("links", []) if x.get("render") == "image" and x.get("href")]
        vorschau = urllib.parse.quote(_https(min(bilder, key=lambda x: x.get("width") or 9999)["href"]), safe=":/%~") if bilder else None
        # keine freie Lizenz im engen Sinn: Die NASA will genannt werden, Logos und Personen sind für Werbung tabu
        fest = (m.get("title"), m.get("secondary_creator") or f"NASA {m.get('center') or ''}".strip(), "NASA Media Guidelines", "NASA")
        nr = "n" + hashlib.sha1(m["nasa_id"].encode()).hexdigest()[:16]
        if art == "bild":
            if bilder:
                datei = _https(max([x for x in bilder if (x.get("width") or 0) <= 1920] or bilder, key=lambda x: x.get("width") or 0)["href"])
                aus.append(_treffer(nr, *fest, urllib.parse.quote(datei, safe=":/%~"), vorschau, _endung(datei)))
        else:
            aus.append(_treffer(nr, *fest, f"https://images-assets.nasa.gov/{typ}/{urllib.parse.quote(m['nasa_id'])}/collection.json", vorschau,
                                "mp4" if art == "video" else "mp3", 0, "nasa"))
    return aus


def archive(q, art, seite):
    """Die Lizenz trägt dort jeder Hochlader selbst ein; darum nur betreute Sammlungen, Klänge mit Hinweis."""
    wo = {"video": "mediatype:movies AND collection:(prelinger OR nasa) AND format:(h.264 OR \"h.264 IA\" OR \"512Kb MPEG4\" OR MPEG4)", "musik": "mediatype:audio AND collection:netlabels"}.get(art, "mediatype:audio AND subject:(sound effects)")
    begriff = re.sub(r'[^\w\s-]', " ", q)
    d = _json("https://archive.org/advancedsearch.php?" + urllib.parse.urlencode(
        {"q": f"({begriff}) AND {wo} AND licenseurl:*creativecommons*", "fl[]": ("identifier", "title", "creator", "licenseurl"), "rows": 20, "page": seite + 1, "output": "json"}, doseq=True))
    aus = []
    for x in d.get("response", {}).get("docs", []):
        lizenz, urheber = _lizenz(x.get("licenseurl")), x.get("creator") or ""
        if lizenz:
            name = urllib.parse.quote(x["identifier"])
            aus.append(_treffer("a" + hashlib.sha1(x["identifier"].encode()).hexdigest()[:16], x.get("title"), urheber if isinstance(urheber, str) else ", ".join(urheber), lizenz,
                                "Internet Archive", f"https://archive.org/metadata/{name}", f"https://archive.org/services/img/{name}", "mp4" if art == "video" else "mp3", 0, "archive"))
    return aus


def chicago(q, art, seite):
    d = _json("https://api.artic.edu/api/v1/artworks/search?" + urllib.parse.urlencode(
        {"q": q, "query[term][is_public_domain]": "true", "fields": "id,title,artist_title,image_id", "limit": 16, "page": seite + 1}))
    ort = "https://www.artic.edu/iiif/2/{}/full/{},/0/default.jpg"
    return [_treffer(f"i{r['id']}", r.get("title"), r.get("artist_title"), "CC0", "Art Institute of Chicago", ort.format(r["image_id"], 1686), ort.format(r["image_id"], 400), "jpg")
            for r in d.get("data", []) if r.get("image_id")]


def cleveland(q, art, seite):
    d = _json("https://openaccess-api.clevelandart.org/api/artworks/?" + urllib.parse.urlencode(
        {"q": q, "cc0": 1, "has_image": 1, "limit": 16, "skip": seite * 16, "fields": "id,title,creators,images"}))
    aus = []
    for r in d.get("data", []):
        b = r.get("images") or {}
        klein, gross = ((b.get(k) or {}).get("url") or "" for k in ("web", "print"))
        if klein.startswith("https://"):
            urheber = ((r.get("creators") or [{}])[0].get("description") or "").split("(")[0]
            aus.append(_treffer(f"l{r['id']}", r.get("title"), urheber, "CC0", "Cleveland Museum of Art", gross or klein, klein, "jpg"))
    return aus


_stuecke = threading.Lock()


def incompetech(q, art, seite):
    """Die ganze Liste kommt als eine Datei; sie wird im Hintergrund geholt und bleibt eine Woche."""
    merk = umgebung.cache() / "incompetech.json"
    if not merk.exists() or time.time() - merk.stat().st_mtime > 7 * 86400:
        def hole():
            try:
                with abruf("https://incompetech.com/music/royalty-free/pieces.json", 30) as a:
                    daten = a.read(16 << 20)
                json.loads(daten)
                neu = merk.with_suffix(".neu")
                neu.write_bytes(daten)
                neu.replace(merk)
            except (OSError, ValueError, http.client.HTTPException):
                pass
            finally:
                _stuecke.release()
        if _stuecke.acquire(blocking=False):
            threading.Thread(target=hole, daemon=True).start()
        if not merk.exists():
            raise OSError("Liste kommt noch")
    worte = re.findall(r"\w+", q.lower())
    aus = [r for r in json.loads(merk.read_text()) if (r.get("filename") or "").endswith(".mp3") and
           all(w in " ".join(str(r.get(k) or "") for k in ("title", "feel", "instruments", "description")).lower() for w in worte)]
    return [_treffer("k" + hashlib.sha1(r["filename"].encode()).hexdigest()[:16], r.get("title"), "Kevin MacLeod", "CC BY 4.0", "Incompetech",
                     "https://incompetech.com/music/royalty-free/mp3-royaltyfree/" + urllib.parse.quote(r["filename"]), None, "mp3", _sekunden(r.get("length") or 0))
            for r in aus[seite * 16:(seite + 1) * 16]]


# ---- Alle zusammen ----
# hinten: Treffer erst zeigen, wenn die anderen da sind; sensibel: nimmt den Schalter entgegen; anbieter: Adressen, die diese Quelle fragt
Quelle = namedtuple("Quelle", "name titel arten suche hinten sensibel anbieter")
QUELLEN = (Quelle("openverse", "Openverse", ("bild", "gif", "musik", "geraeusch"), "openverse", False, True, ("api.openverse.org",)),
           Quelle("commons", "Wikimedia Commons", ("video", "bild", "gif", "musik"), "commons", False, False, ("commons.wikimedia.org",)),
           Quelle("peertube", "PeerTube", ("video",), "peertube", False, True, ("sepiasearch.org",)),
           Quelle("nasa", "NASA", ("video", "bild", "geraeusch"), "nasa", False, False, ("images-api.nasa.gov",)),
           Quelle("chicago", "Art Institute of Chicago", ("bild",), "chicago", False, False, ("api.artic.edu",)),
           Quelle("cleveland", "Cleveland Museum of Art", ("bild",), "cleveland", False, False, ("openaccess-api.clevelandart.org",)),
           Quelle("incompetech", "Incompetech", ("musik",), "incompetech", False, False, ("incompetech.com",)),
           Quelle("archive", "Internet Archive", ("video", "musik", "geraeusch"), "archive", True, False, ("archive.org",)))
# Was nur der Heimserver kennt (zum Teil mit eigenen Schlüsseln)
NUR_HEIMSERVER = (Quelle("pexels", "Pexels", ("video", "bild"), None, False, False, ()), Quelle("pixabay", "Pixabay", ("video", "bild"), None, False, False, ()),
                  Quelle("ccmixter", "ccMixter", ("musik",), None, False, False, ()), Quelle("freesound", "Freesound", ("musik", "geraeusch"), None, False, False, ()))
FRIST = 3.0


def suche(q, art, seite=0, teil=lambda treffer: None, sensibel=False, aus=(), ab=lambda: False):
    """(Treffer, vollständig). teil() bekommt die Liste, sooft sie hinten wächst; was schon da ist, behält seinen Platz.
    Langsame, gesperrte und ausgefallene Quellen fehlen still, solange eine andere antwortet; antwortet keine, kommt deren Fehler."""
    wege = [w for w in QUELLEN if art in w.arten and w.name not in aus]
    for w in wege:                                  # eine frühere Suche ist damit überholt
        _abbrechen(w)
    ende, post = time.monotonic() + FRIST, queue.SimpleQueue()

    def arbeit(w):
        try:
            post.put((w, globals()[w.suche](q, art, seite, **({"sensibel": sensibel} if w.sensibel else {})), None))
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:      # auch: Antwort in unerwarteter Form
            post.put((w, [], e))
    for w in wege:
        threading.Thread(target=arbeit, args=(w,), daemon=True).start()
    offen, liste, gesehen, spaeter, fehler, geantwortet = {w.name: w for w in wege}, [], set(), [], None, False

    def dazu(treffer):
        n = len(liste)
        for t in treffer:
            schluessel = {t["id"], t["datei"], (t["titel"].lower(), t["urheber"].lower()) if t["titel"] and t["urheber"] else t["id"]}
            if not schluessel & gesehen:
                liste.append(t)
            gesehen.update(schluessel)
        if len(liste) > n:
            teil([dict(t) for t in liste])
    while offen and not ab() and (rest := ende - time.monotonic()) > 0:
        try:
            w, treffer, e = post.get(timeout=min(rest, 0.05))
        except queue.Empty:
            continue
        offen.pop(w.name, None)
        geantwortet, fehler = geantwortet or not e, e or fehler
        if w.hinten and any(not x.hinten for x in offen.values()):
            spaeter += treffer
        else:
            dazu(treffer)
        if spaeter and all(x.hinten for x in offen.values()):
            dazu(spaeter)
            spaeter = []
    dazu(spaeter)
    for w in offen.values():
        _abbrechen(w)
    if not geantwortet and wege and not ab():
        raise fehler or OSError("keine Antwort")
    return liste, not fehler and not offen


def _abbrechen(w):
    for name in w.anbieter:
        if name in _leitungen:
            _leitungen[name].abbrechen()


# ---- Datei zu einem Treffer ----
GROSS = 400 << 20                   # lieber eine kleinere Fassung, wenn die gute größer ist


def _passend(fassungen):
    """(Höhe, Bytes, …): die beste bis 720p unter GROSS, sonst die kleinste."""
    gut = [f for f in fassungen if (f[0] or 0) <= 720 and (f[1] or 0) <= GROSS]
    return max(gut, key=lambda f: f[0] or 0) if gut else min(fassungen, key=lambda f: f[1] or 0)


def _groesse(url):
    with abruf(url) as a:                           # nur die Kopfzeilen, der Inhalt bleibt ungelesen
        return int(a.headers.get("Content-Length") or 0)


def aufloesen(t):
    """(Adressen, die beste zuerst, Endung, Adresse der getrennten Tonspur oder None)"""
    with abruf(t["datei"]) as a:
        d = json.loads(a.read(8 << 20))
    if t["weg"] == "peertube":
        if not d.get("downloadEnabled", True):
            raise ValueError("nicht freigegeben")
        dateien = [f for p in d.get("streamingPlaylists") or [] for f in p.get("files") or []]
        ganz = [f for f in [*(d.get("files") or []), *dateien] if f.get("hasVideo", True) and (f.get("hasAudio", True) or f in (d.get("files") or []))]
        bild, ton = ganz or [f for f in dateien if f.get("hasVideo", True)], None
        if not ganz and (nur := [f for f in dateien if f.get("hasAudio") and not f.get("hasVideo")]):
            ton = nur[0]["fileUrl"]
        f = _passend([((f.get("resolution") or {}).get("id"), f.get("size"), f) for f in bild])
        # Manche Server liefern nur über eine der beiden Adressen oder nennen Fassungen, die es nicht mehr gibt: dann die nächste, dann kleinere
        hoehe = lambda g: (g.get("resolution") or {}).get("id") or 0
        reihe = [f[2], *sorted((g for g in bild if hoehe(g) < hoehe(f[2])), key=hoehe, reverse=True)]
        return list(dict.fromkeys(u for g in reihe for u in (g.get("fileDownloadUrl"), g["fileUrl"]) if u)), _endung(f[2]["fileUrl"]), ton
    if t["weg"] == "nasa":
        namen = [urllib.parse.quote(_https(x), safe=":/%~") for x in d]
        for ende in ("~medium.mp4", "~small.mp4", "~mobile.mp4", "~orig.mp4", ".mp4") if t["endung"] == "mp4" else ("~128k.mp3", "~orig.mp3", ".mp3", ".m4a", ".wav"):
            if da := [x for x in namen if x.lower().endswith(ende)]:
                if t["endung"] == "mp4" and ende in ("~medium.mp4", "~small.mp4") and any(x.lower().endswith("~mobile.mp4") for x in namen) and _groesse(da[0]) > GROSS:
                    continue                        # ganze Startübertragungen haben auch in dieser Fassung mehrere GB
                return da[:1], _endung(da[0]), None
    if t["weg"] == "archive":
        da = [(int(float(f.get("height") or 0)), int(f.get("size") or 0), f["name"], _sekunden(f.get("length") or 0)) for f in d.get("files", [])
              if f.get("name", "").lower().endswith("." + t["endung"])]
        if da:
            f = _passend(da) if t["endung"] == "mp4" else da[0]
            return [f"https://archive.org/download/{urllib.parse.quote(d['metadata']['identifier'])}/{urllib.parse.quote(f[2])}"], t["endung"], None
    raise ValueError("keine passende Datei")
