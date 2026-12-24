"""Freie Medien ohne Heimserver: direkte Suche bei Wikimedia Commons und Openverse, beide ohne Schlüssel. Gleiche Regeln wie der Heimserver:
nur Lizenzen, die Bearbeiten und jede Nutzung erlauben (kein NC, kein ND)."""
import html
import json
import re
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

KENNUNG = {"User-Agent": "FreeMediaSearch/1.0 (desktop video editor)"}
COMMONS, OPENVERSE = "https://commons.wikimedia.org/w/api.php?", "https://api.openverse.org/v1/"
HERKUNFT = {"wikimedia_audio": "Wikimedia Commons", "wikimedia": "Wikimedia Commons", "jamendo": "Jamendo", "freesound": "Freesound",
            "ccmixter": "ccMixter", "flickr": "Flickr"}


def abruf(url, frist=20):
    if not url.startswith("https://"):
        raise ValueError(url[:60])
    for versuch in range(3):
        try:
            a = urllib.request.urlopen(urllib.request.Request(url, headers=KENNUNG), timeout=frist)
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


def _json(url):
    for pause in (1, 2, None):
        with abruf(url) as a:
            d = json.loads(a.read(8 << 20))
        if "error" not in d:
            return d
        if pause is None or "busy" not in str(d["error"].get("code")):
            raise OSError(d["error"].get("code"))
        time.sleep(pause)                           # Commons meldet kurze Überlastung mit Status 200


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


def openverse(q, art, seite):
    p = {"q": q, "page_size": 20, "page": seite + 1, "license_type": "commercial,modification"}
    p |= {"gif": {"extension": "gif"}, "geraeusch": {"source": "freesound"}, "musik": {"source": "jamendo,wikimedia_audio,ccmixter"}}.get(art, {})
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


def suche(q, art, seite=0, teil=lambda treffer: None):
    """(Treffer, vollständig). Fällt eine Quelle aus, zählt die andere; fallen alle aus, kommt deren Fehler."""
    wege = {"video": (commons,), "bild": (openverse, commons), "gif": (commons, openverse)}.get(art, (openverse, commons) if art == "musik" else (openverse,))
    liste, fehler = [], None
    with ThreadPoolExecutor(len(wege)) as h:
        for f in as_completed([h.submit(w, q, art, seite) for w in wege]):
            try:
                liste += f.result()
                teil(list(liste))
            except (OSError, ValueError, KeyError) as e:
                fehler = e
    if fehler and not liste:
        raise fehler
    return liste, not fehler
