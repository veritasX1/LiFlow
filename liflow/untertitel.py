"""Untertitel als SRT lesen und schreiben."""
import html
import re

ZEIT = r"(?:(\d+):)?(\d{1,2}):(\d{1,2})[,.](\d{1,3})"
ZEILE = re.compile(rf"\s*{ZEIT}\s*-->\s*{ZEIT}")


def _sekunden(h, m, s, ms):
    return int(h or 0) * 3600 + int(m) * 60 + int(s) + int(ms.ljust(3, "0")) / 1000


def lies(daten):
    """bytes einer SRT- oder VTT-Datei → [(von, bis, text)] nach Zeit geordnet, ohne Überlappung."""
    for code in ("utf-8-sig", "utf-16", "cp1252"):
        if code == "utf-16" and daten[:2] not in (b"\xff\xfe", b"\xfe\xff"):
            continue
        try:
            text = daten.decode(code)
            break
        except UnicodeDecodeError:
            continue
    else:
        text = daten.decode("latin-1")
    zeilen, aus = text.replace("\r\n", "\n").replace("\r", "\n").split("\n"), []
    vtt = text.lstrip().startswith("WEBVTT")
    stellen = [(i, m) for i, z in enumerate(zeilen) if (m := ZEILE.match(z))]
    for n, (i, m) in enumerate(stellen):
        ende = stellen[n + 1][0] if n + 1 < len(stellen) else len(zeilen)
        worte = zeilen[i + 1:ende]
        if vtt:                                             # hier endet der Text an der ersten Leerzeile, danach kommen Namen und Notizen
            worte = worte[:next((k for k, w in enumerate(worte) if not w.strip()), len(worte))]
        elif n + 1 < len(stellen) and worte and worte[-1].strip().isdigit() and (len(worte) == 1 or not worte[-2].strip()):
            worte.pop()                                     # Nummer des nächsten
        inhalt = re.sub(r"<[^>]*>|\{\\[^}]*\}", "", "\n".join(worte)).strip()
        if vtt:
            inhalt = html.unescape(inhalt).replace("\xa0", " ").strip()
        von, bis = _sekunden(*m.groups()[:4]), _sekunden(*m.groups()[4:])
        if inhalt and bis > von:
            aus.append((von, bis, re.sub(r"\n\s*\n+", "\n", inhalt)))
    aus.sort(key=lambda u: u[0])
    frei = [(a, min(b, aus[n + 1][0]) if n + 1 < len(aus) else b, t) for n, (a, b, t) in enumerate(aus)]
    return [u for u in frei if u[1] - u[0] > 0.05]


def _marke(t):
    ms = round(t * 1000)
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def schreibe(liste):
    """[(von, bis, text)] → SRT"""
    return "".join(f"{n}\n{_marke(a)} --> {_marke(b)}\n{re.sub(chr(10) + '+', chr(10), t.strip())}\n\n" for n, (a, b, t) in enumerate(liste, 1))
