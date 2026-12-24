"""Pfade und Umgebung: Videotreiber der Intel-Grafik, Aufnahme-Zusatz, Ablageorte."""
import os
import shutil
from pathlib import Path

HIER = Path(__file__).resolve().parent
KLICKREGEL = HIER / "regeln/70-liflow-klicks.rules"
ZUSATZ = HIER / "pw-zusatz.so"
TREIBER = Path.home() / ".local/lib/bildschirmaufnahme/treiber"      # iHD ohne Root, falls keiner installiert ist
SYSTEMTREIBER = Path("/usr/lib/x86_64-linux-gnu/dri/iHD_drv_video.so")
MIN_FREI = 500 * 1024 * 1024        # darunter wird nicht aufgenommen bzw. die Aufnahme beendet


def videos():
    from gi.repository import GLib
    return Path(GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_VIDEOS) or Path.home() / "Videos")


def ablage():
    return Path(os.environ.get("LIFLOW_ABLAGE") or videos() / "LiFlow")


def cache():
    p = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "liflow"
    p.mkdir(parents=True, exist_ok=True)
    return p


def frei(pfad):
    pfad = Path(pfad)
    while not pfad.exists():
        pfad = pfad.parent
    return shutil.disk_usage(pfad).free


def mit_treiber(env=None):
    """Umgebung für Prozesse, die über die Intel-Grafik kodieren."""
    env = dict(env or os.environ)
    if not SYSTEMTREIBER.exists() and (TREIBER / "iHD_drv_video.so").exists():
        env["LIBVA_DRIVERS_PATH"] = str(TREIBER)
        env["LIBVA_DRIVER_NAME"] = "iHD"
        env["LD_LIBRARY_PATH"] = ":".join(filter(None, [str(TREIBER), env.get("LD_LIBRARY_PATH")]))
        env["GST_REGISTRY"] = str(cache() / "gst-registry.bin")   # eigene Liste, sonst fehlt der Kodierer darin
    return env
