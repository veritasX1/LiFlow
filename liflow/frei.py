"""Freie Medien (Wikimedia Commons, Openverse und andere) über den Heimserver, wie in LiCut: Die Archive sehen dann nur den Server.
Ohne eingetragenen Heimserver fragt LiFlow die Archive direkt (quellen.py)."""
import hashlib
import http.client
import json
import os
import re
import ssl
import subprocess
import time
import urllib.error
import urllib.parse

from .i18n import tr
from . import einstellungen, quellen, umgebung

ARTEN = (("video", tr("Videos")), ("bild", tr("Fotos")), ("gif", tr("GIFs")), ("musik", tr("Musik")), ("geraeusch", tr("Klänge")))
KATEGORIEN = {
    "video": ((tr("Natur"), "nature"), (tr("Meer"), "ocean waves"), (tr("Stadt"), "city timelapse"), (tr("Himmel"), "sky clouds"), (tr("Tiere"), "animals")),
    "bild": ((tr("Natur"), "landscape"), (tr("Meer"), "beach"), (tr("Himmel"), "sunset"), (tr("Blumen"), "flowers"), (tr("Stadt"), "city")),
    "gif": ((tr("Beliebt"), "animated smiley"), (tr("Liebe"), "animated heart"), (tr("Lachen"), "animated laughing"), (tr("Party"), "animated confetti"),
            (tr("Ja"), "animated thumbs up"), (tr("Nein"), "animated no")),
    "musik": ((tr("Vlog"), "upbeat pop"), (tr("Ruhig"), "calm ambient"), (tr("Fröhlich"), "happy upbeat"), (tr("Episch"), "epic"), (tr("Spannend"), "suspense"),
              (tr("Klavier"), "piano"), (tr("Gitarre"), "acoustic guitar"), (tr("Elektronisch"), "electronic")),
    "geraeusch": ((tr("Beliebt"), "sound effect"), (tr("Übergang"), "transition whoosh"), (tr("Glocken"), "bell"), (tr("Applaus"), "applause"),
                  (tr("Ambiente"), "ambience")),
}


class NetzFehler(Exception):
    pass


class Abgebrochen(Exception):
    pass


class Abgelehnt(NetzFehler):
    """Die Quelle gibt diese Datei nicht heraus."""


def gemeinfrei(t):
    x = t["lizenz"].lower()
    return "cc0" in x or "gemeinfrei" in x or "public domain" in x or x == "pd" or x.startswith("pd-")


def herkunft(t, kurz=True):
    """Name der Quelle; kurz: ohne den einzelnen PeerTube-Server."""
    q = re.sub(r"Openverse \((\w+)\)", lambda m: quellen.HERKUNFT.get(m[1], m[0]), t["quelle"])
    return re.sub(r"^PeerTube \(.*", "PeerTube", q) if kurz else q


def angabe(t):
    quelle = herkunft(t, False)
    return f"„{t['titel']}“ – {t['urheber']}, {t['lizenz']}, {quelle}"


def direkt():
    """Ohne Heimserver geht es direkt zu den Quellen. Ein eingetragener, aber gestörter Heimserver wird nie still umgangen."""
    return not einstellungen.WERTE["server"]


def alle_quellen():
    """Quellen auf dem gerade benutzten Weg"""
    return quellen.QUELLEN + (() if direkt() else quellen.NUR_HEIMSERVER)


def _an():
    if not einstellungen.WERTE["netz"]:
        raise NetzFehler(tr("Freie Medien sind in den Einstellungen ausgeschaltet."))


def _direktfehler(e):
    if getattr(e, "code", None) in (429, 503) or "too-busy" in str(e):
        return NetzFehler(tr("Die Quellen sind gerade überlastet. Versuche es in ein paar Minuten noch einmal."))
    return NetzFehler(tr("Die Quellen im Internet sind gerade nicht erreichbar."))


def _anfrage(pfad, methode="GET", daten=None, frist=30, anmelden=True):
    """Antwort des Heimservers. Echtheit über das beim Koppeln angeheftete Zertifikat."""
    _an()
    kopf = {"Content-Type": "application/json"} if daten else {}
    if anmelden:
        z = einstellungen.zeichen()
        if not z:
            raise NetzFehler(tr("LiFlow ist noch nicht mit deinem Heimserver verbunden."))
    ziel = urllib.parse.urlsplit(einstellungen.WERTE["server"])
    if not ziel.hostname:
        raise NetzFehler(tr("Trage in den Einstellungen die Adresse deines Heimservers ein."))
    k = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    k.check_hostname, k.verify_mode = False, ssl.CERT_NONE
    c = http.client.HTTPSConnection(ziel.hostname, ziel.port, timeout=frist, context=k)
    try:
        c.connect()
        abdruck = hashlib.sha256(c.sock.getpeercert(True)).hexdigest()
        if anmelden:
            if einstellungen.WERTE["tls"] != abdruck:       # vor dem Senden des Zeichens prüfen
                raise NetzFehler(tr("Der Heimserver hat ein anderes Zertifikat. Verbinde LiFlow in den Einstellungen neu."))
            kopf["Authorization"] = "Bearer " + z
        c.request(methode, pfad, daten, kopf)
        a = c.getresponse()
    except (OSError, http.client.HTTPException) as e:
        c.close()
        raise NetzFehler(tr("Der Heimserver ist gerade nicht erreichbar.")) from e
    a.abdruck, a.verbindung = abdruck, c
    if a.status == 401:
        raise NetzFehler(tr("Die Verbindung zum Heimserver ist abgelaufen. Verbinde LiFlow in den Einstellungen neu."))
    return a


def adresse(text):
    """„server“, „server:8796“ oder die ganze Adresse; ohne Angabe gilt der übliche Anschluss 8796."""
    text = text.strip()
    try:
        z = urllib.parse.urlsplit(text if "://" in text else "https://" + text)
        port = z.port or 8796
    except ValueError:
        z = None
    if not z or z.scheme != "https" or not z.hostname or re.search(r"\s", z.hostname):
        raise NetzFehler(tr("Diese Adresse ist ungültig."))
    return f"https://{'[' + z.hostname + ']' if ':' in z.hostname else z.hostname}:{port}"


def koppeln(code):
    a = _anfrage("/koppeln", "POST", json.dumps({"code": re.sub(r"\D", "", code), "geraet": "LiFlow"}), anmelden=False)
    if a.status != 200:
        raise NetzFehler(tr("Der Code ist ungültig oder abgelaufen."))
    einstellungen.setze_zeichen(json.loads(a.read())["zeichen"])
    einstellungen.setze("tls", a.abdruck)


def _cache():
    p = umgebung.cache() / "frei"
    p.mkdir(exist_ok=True)
    return p


def suche(q, art, teil=lambda treffer: None, seite=0, ab=lambda: False):
    """Treffer nach höchstens etwa 3 s; was früher da ist, kommt über teil(), Neues immer hinten. Ergebnisse gelten einen Tag, unvollständige zehn Minuten.
    ab(): Die Suche ist überholt."""
    sensibel, aus = einstellungen.WERTE["sensibel"], sorted(einstellungen.WERTE["quellen_aus"])
    merk = _cache() / ("s_" + hashlib.sha1(f"{direkt()}|{art}|{q}|{seite}{'|sensibel' * sensibel}|{aus}".encode()).hexdigest() + ".json")
    if merk.exists() and time.time() - merk.stat().st_mtime < 86400:
        return [t for t in json.loads(merk.read_text()) if quellen.ladbar(t)]

    def sauber(treffer):
        treffer[:] = [t for t in treffer if quellen.ladbar(t)]
        for t in treffer:                       # Wikimedia liefert Dateinamen als Titel
            t["titel"] = re.sub(r"^(?:File|Datei):(.+?)(?:\.\w{2,4})?$", r"\1", t["titel"] or "").replace("_", " ").strip() or tr("Ohne Titel")
            t["urheber"] = t["urheber"] or tr("unbekannt")
        return treffer

    def abruf(frist):
        a = _anfrage(f"/frei/suche?q={urllib.parse.quote(q)}&art={art}&seite={seite}&frist={frist}&peertube=1{'&sensibel=1' * sensibel}{'&aus=' + ','.join(aus) if aus else ''}")
        if a.status != 200:
            raise NetzFehler(tr("Die Suche hat nicht geklappt ({status}).", status=a.status))
        return sauber(json.loads(a.read())), a.getheader("X-Frei-Fertig") != "0"
    if direkt():
        _an()
        try:
            liste, fertig = quellen.suche(q, art, seite, lambda t: teil(sauber(t)), sensibel, aus, ab)
        except (OSError, ValueError, KeyError) as e:
            raise _direktfehler(e) from e
        sauber(liste)
    else:
        liste, fertig, ende = [], False, time.monotonic() + quellen.FRIST
        for frist in (0.5, 1.0, 1.5):               # der Server sucht dazwischen weiter und liefert jedes Mal alles, was er schon hat
            neu, fertig = abruf(frist)
            da = {t["id"] for t in liste}
            liste += [t for t in neu if t["id"] not in da]
            if fertig or ab() or time.monotonic() > ende:
                break
            teil([dict(t) for t in liste])
    if liste and not ab():
        merk.write_text(json.dumps(liste))
        if not fertig:
            os.utime(merk, (time.time() - 86400 + 600,) * 2)
    return liste


def hole(zeichen, name, fortschritt=lambda p, n: None):
    """Datei über den Server oder direkt von der Quelle laden → Pfad im Zwischenspeicher."""
    ziel = _cache() / re.sub(r"[^\w.-]", "_", name)
    if ziel.exists() and ziel.stat().st_size:
        return ziel
    if direkt():
        _an()
        try:
            a = quellen.abruf(zeichen, 60)
        except urllib.error.HTTPError as e:
            if e.code in (429, 503):
                raise _direktfehler(e) from e
            raise (Abgelehnt if e.code in (401, 403, 404, 410) else NetzFehler)(tr("Das Archiv hat die Datei nicht geliefert ({status}).", status=e.code)) from e
        except (OSError, ValueError) as e:
            raise _direktfehler(e) from e
    else:
        a = _anfrage("/frei/hol/" + zeichen, frist=60)
    if a.status != 200:
        raise (Abgelehnt if a.status == 502 else NetzFehler)(tr("Das Archiv hat die Datei nicht geliefert ({status}).", status=a.status))
    n, da = int(a.getheader("Content-Length") or 0), 0
    if umgebung.frei(ziel.parent) < 2 * n + umgebung.MIN_FREI // 5:         # noch einmal so viel braucht die Fassung im Projekt
        a.close()
        raise NetzFehler(tr("Die Datei hat {mb} MB, dafür ist zu wenig Speicherplatz frei.", mb=round(n / 1e6)))
    teil = ziel.with_name(f"{ziel.name}.{time.monotonic_ns()}.teil")
    try:
        with open(teil, "wb") as f:
            while block := a.read(65536):
                f.write(block)
                da += len(block)
                if n:
                    fortschritt(da / n, n)
        if n and da < n:
            raise NetzFehler(tr("Die Übertragung ist abgebrochen."))
        teil.replace(ziel)
    except (OSError, http.client.HTTPException) as e:
        raise NetzFehler(tr("Die Übertragung ist abgebrochen.")) from e
    finally:
        teil.unlink(missing_ok=True)
        getattr(a, "verbindung", a).close()
    return ziel


def vorschau(t):
    bild = t["endung"] in ("gif", "jpg", "jpeg", "png", "webp")
    for z in filter(None, (t.get("vorschau"), t["datei"] if bild else None)):
        for pause in (0, 2):
            time.sleep(pause)
            try:
                return hole(z, "v_" + t["id"])
            except NetzFehler:
                continue
    return None


def lade(t, fortschritt=lambda p, n: None):
    try:
        return _lade(t, fortschritt)
    except Abgelehnt:                               # nächstes Mal nicht wieder anbieten
        if t["quelle"].startswith("PeerTube"):
            quellen.lehnt_ab(t)
        raise


def _lade(t, fortschritt):
    if not t.get("weg"):
        return hole(t["datei"], f"{t['id']}.{t['endung'] or 'bin'}", fortschritt)
    _an()
    try:                                            # erst jetzt nachsehen, welche Fassungen es gibt
        dateien, endung, ton = quellen.aufloesen(t)
    except (ValueError, KeyError, IndexError, TypeError) as e:
        raise Abgelehnt(tr("Dieses Medium lässt sich dort nicht herunterladen.")) from e
    except urllib.error.HTTPError as e:
        raise (Abgelehnt if e.code in (401, 403, 404, 410) else NetzFehler)(tr("Das Archiv hat die Datei nicht geliefert ({status}).", status=e.code)) from e
    except OSError as e:
        raise _direktfehler(e) from e
    for i, datei in enumerate(dateien):
        try:
            film = hole(datei, f"{t['id']}.{endung or t['endung']}", fortschritt)
            break
        except Abgelehnt:
            if i == len(dateien) - 1:
                raise
    if not ton:
        return film
    beide = film.with_name(f"{t['id']}-mit-ton.mp4")
    if not beide.exists():
        teil = beide.with_name(f"{beide.stem}.{time.monotonic_ns()}.teil.mp4")
        try:
            subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", film, "-i", hole(ton, f"{t['id']}-ton.mp4"), "-map", "0:v:0", "-map", "1:a:0", "-c", "copy", teil],
                           check=True, capture_output=True)
            teil.replace(beide)
        except subprocess.CalledProcessError as e:
            raise NetzFehler(tr("Dieses Medium lässt sich dort nicht herunterladen.")) from e
        finally:
            teil.unlink(missing_ok=True)
    return beide


def raeume_auf(hoechstens=2 << 30):
    """Zwischenspeicher klein halten, am längsten Unbenutztes zuerst weg."""
    dateien = sorted(((s.st_atime, s.st_size, p) for p in _cache().iterdir() if p.is_file() for s in [p.stat()]), reverse=True)
    summe = 0
    for _z, groesse, p in dateien:
        summe += groesse
        if summe > hoechstens and time.time() - _z > 600:
            p.unlink(missing_ok=True)
