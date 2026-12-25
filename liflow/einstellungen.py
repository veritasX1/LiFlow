"""Einstellungen der App (~/.config/liflow.json) und Zugang zum Heimserver (GNOME-Schlüsselbund)."""
import json
import os
from pathlib import Path

from gi.repository import GLib
from .i18n import tr

DATEI = Path(GLib.get_user_config_dir()) / "liflow.json"
# Quellenhinweis: ab Werk an; beim ersten Start wird gefragt, danach gilt die Antwort, bis man sie in den Einstellungen ändert
WERTE = {"ton": True, "mikrofon": False, "kamera": False, "quelle": "bildschirm", "bereich": None, "hoechstens": 0, "quellenhinweis": True, "quellen_gefragt": False, "netz": True, "direkt_gefragt": False, "sensibel": False, "quellen_aus": [],
         "medienserver": [], "medienquelle": "alle", "geraet": "",     # Zugangszeichen nur im Schlüsselbund
         "miniaturen": True, "einrasten": True,
         "projekte": [],                    # Projekte außerhalb der Ablage, zuletzt geöffnete zuerst
         "server": "", "tls": None, "sprache": None}
try:
    WERTE.update(json.loads(DATEI.read_text()))
except (OSError, ValueError):
    pass


def setze(name, wert):
    WERTE[name] = wert
    DATEI.parent.mkdir(parents=True, exist_ok=True)
    neu = DATEI.with_suffix(".neu")
    neu.write_text(json.dumps(WERTE, indent=1))
    neu.replace(DATEI)


def _schema():
    import gi
    gi.require_version("Secret", "1")
    from gi.repository import Secret
    return Secret, Secret.Schema.new("io.github.veritasx1.LiFlow", Secret.SchemaFlags.NONE, {"art": Secret.SchemaAttributeType.STRING})


_zeichen = None


def zeichen():
    """Gerätezeichen für den Heimserver oder None."""
    global _zeichen
    if _zeichen is None:
        _zeichen = os.environ.get("LIFLOW_ZEICHEN")
    if _zeichen is None:
        try:
            Secret, s = _schema()
            _zeichen = Secret.password_lookup_sync(s, {"art": "heimserver"}, None)
        except Exception:
            return None
    return _zeichen


def geheim(name):
    Secret, s = _schema()
    try:
        return Secret.password_lookup_sync(s, {"art": name}, None)
    except Exception:                       # Schlüsselbund gesperrt oder nicht da
        return None


def setze_geheim(name, wert, titel=""):
    Secret, s = _schema()
    if wert:
        Secret.password_store_sync(s, {"art": name}, Secret.COLLECTION_DEFAULT, titel, wert, None)
    else:
        Secret.password_clear_sync(s, {"art": name}, None)


def setze_zeichen(wert):
    global _zeichen
    Secret, s = _schema()
    if wert:
        Secret.password_store_sync(s, {"art": "heimserver"}, Secret.COLLECTION_DEFAULT, tr("LiFlow – Heimserver"), wert, None)
    else:
        Secret.password_clear_sync(s, {"art": "heimserver"}, None)
    _zeichen = wert
