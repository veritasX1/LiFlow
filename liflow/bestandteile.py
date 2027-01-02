"""Was LiFlow von Ubuntu nutzt, mit dem Lizenztext auf diesem Rechner (Karte 8ff46832). Mitgeliefert wird nichts Fremdes."""
import subprocess
from pathlib import Path

from .i18n import tr

TEXTE = Path("/usr/share/doc")


def liste():
    """(Name, Zweck, Pakete)"""
    return ((tr("Python und Anbindungen"), tr("Programmiersprache"), ("python3", "python3-gi", "python3-gi-cairo", "python3-cairo")),
            (tr("Oberfläche"), tr("Fenster, Knöpfe und Schrift"), ("gir1.2-gtk-4.0", "gir1.2-adw-1")),
            (tr("Schlüsselbund"), tr("Zugänge zu eigenen Servern"), ("gir1.2-secret-1",)),
            ("GStreamer", tr("Aufnahme und Wiedergabe"), ("gir1.2-gstreamer-1.0", "gir1.2-gst-plugins-base-1.0", "gstreamer1.0-plugins-base",
                                                         "gstreamer1.0-plugins-good", "gstreamer1.0-plugins-bad", "gstreamer1.0-libav")),
            ("PipeWire", tr("Bildschirm und Audio aufnehmen"), ("gstreamer1.0-pipewire",)),
            ("FFmpeg", tr("Schnitt und Export"), ("ffmpeg",)),
            (tr("C-Compiler"), tr("Nur beim Installieren, für den Aufnahme-Zusatz"), ("gcc", "libc6-dev")))


def fassungen(pakete):
    """{Paket: Fassung}; was nicht installiert ist oder ohne dpkg: fehlt."""
    try:
        aus = subprocess.run(["dpkg-query", "-W", "-f", "${binary:Package}\t${db:Status-Status}\t${Version}\n", *pakete], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    return {p.split(":")[0]: f for p, da, f in (z.split("\t") for z in aus.splitlines() if z.count("\t") == 2) if da == "installed"}


def lizenztext(paket):
    datei = TEXTE / paket / "copyright"
    return datei if datei.is_file() else None


def seite():
    from gi.repository import Adw, Gio, GLib, Gtk
    inhalt = Adw.PreferencesPage()
    da = fassungen([p for _n, _z, pakete in liste() for p in pakete])
    for nr, (name, zweck, pakete) in enumerate(liste()):
        if nr == 0:
            inhalt.add(Adw.PreferencesGroup(description=tr("LiFlow liefert keine fremden Bestandteile mit. Es nutzt diese Pakete von Ubuntu. Ein Klick öffnet den Lizenztext.")))
        g = Adw.PreferencesGroup(title=name, description=zweck)
        for paket in pakete:
            text = lizenztext(paket)
            z = Adw.ActionRow(title=paket, subtitle=GLib.markup_escape_text(da.get(paket, tr("Nicht installiert") if da else "")), activatable=bool(text))
            if text:
                z.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
                z.connect("activated", lambda z, t=text: Gtk.FileLauncher.new(Gio.File.new_for_path(str(t))).launch(z.get_root(), None, None))
            g.add(z)
        inhalt.add(g)
    rahmen = Adw.ToolbarView(content=inhalt)
    rahmen.add_top_bar(Adw.HeaderBar())
    return Adw.NavigationPage(title=tr("Bestandteile"), child=rahmen)
