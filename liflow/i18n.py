"""Übersetzungen. Im Code stehen die deutschen Texte, tr() schlägt sie in sprachen/<kürzel>.json nach; fehlt einer, bleibt er deutsch.
Platzhalter: tr("„{name}“ ist fertig.", name=…). Dasselbe Wort mit zwei Bedeutungen: tr("Einsetzen@@menü"), gezeigt wird nur der Teil davor. Mehrzahl: Eintrag {"one": …, "other": …}, dann entscheidet n."""
import json
import os
from pathlib import Path

SPRACHEN = {"de": "Deutsch", "en": "English", "fr": "Français"}
ORDNER = Path(__file__).with_name("sprachen")


def _waehle():
    """LIFLOW_SPRACHE, dann die Einstellung, dann die Sprache des Systems; was es nicht gibt, wird Englisch."""
    try:
        gewaehlt = json.loads((Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "liflow.json").read_text()).get("sprache")
    except (OSError, ValueError, AttributeError):
        gewaehlt = None
    for s in (os.environ.get("LIFLOW_SPRACHE"), gewaehlt):
        if s in SPRACHEN:
            os.environ["LANGUAGE"] = s                      # auch für die Texte von GTK
            return s
    for name in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG"):
        for teil in os.environ.get(name, "").split(":"):
            s = teil.split("_")[0].split(".")[0].lower()
            if s in SPRACHEN:
                return s
            if s:
                return "en"
    return "en"


SPRACHE = _waehle()
KATALOG = {} if SPRACHE == "de" else json.loads((ORDNER / f"{SPRACHE}.json").read_text())


def tr(text, /, **werte):
    neu = KATALOG.get(text) or text.split("@@")[0]
    if isinstance(neu, dict):
        n = werte.get("n", 2)
        neu = neu["one" if n == 1 or n == 0 and SPRACHE == "fr" else "other"]
    return neu.format(**werte) if werte else neu


def zahl(text):
    """„1.5“ in der Schreibweise der Sprache."""
    return text.replace(".", ",") if SPRACHE != "en" else text
