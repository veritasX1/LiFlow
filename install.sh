#!/bin/sh
# Installiert LiFlow für den angemeldeten Benutzer (kein Root). Mit „--weg“ wieder entfernen (Aufnahmen bleiben); „--weg --alles“ löscht ohne Frage
# auch Einstellungen, Zwischenspeicher und die Zugänge zu Servern.
set -e
cd "$(dirname "$0")"
D="${XDG_DATA_HOME:-$HOME/.local/share}"; ORT="$D/liflow"; export PYTHONDONTWRITEBYTECODE=1; BIN="$HOME/.local/bin/liflow"; ID=io.github.veritasx1.LiFlow
sag() { python3 -c 'import sys; from liflow.i18n import tr; print(tr(sys.argv[1]))' "$1"; }
pruefe() { python3 - <<'P'
import shutil
import sys
from liflow.i18n import tr
fehlt = []
try:
    import cairo
    import gi
    gi.require_foreign("cairo")
except ImportError:
    print(tr("Es fehlen Pakete. Installiere sie und starte dann noch einmal:"), "\n  sudo apt install python3-gi python3-gi-cairo python3-cairo")
    sys.exit(1)
for name, fassung, paket in (("Gtk", "4.0", "gir1.2-gtk-4.0"), ("Adw", "1", "gir1.2-adw-1"), ("Gst", "1.0", "gir1.2-gstreamer-1.0"),
                             ("GstVideo", "1.0", "gir1.2-gst-plugins-base-1.0"), ("Secret", "1", "gir1.2-secret-1")):
    try:
        gi.require_version(name, fassung)
    except ValueError:
        fehlt.append(paket)
if "gir1.2-gstreamer-1.0" not in fehlt:
    from gi.repository import Gst
    Gst.init(None)
    for teil, paket in (("pipewiresrc", "gstreamer1.0-pipewire"), ("videoconvert", "gstreamer1.0-plugins-base"), ("mp4mux", "gstreamer1.0-plugins-good"),
                        ("openh264enc", "gstreamer1.0-plugins-bad"), ("avdec_h264", "gstreamer1.0-libav")):
        if not Gst.ElementFactory.find(teil):
            fehlt.append(paket)
fehlt += [paket for wort, paket in (("ffmpeg", "ffmpeg"), ("cc", "gcc libc6-dev")) if not shutil.which(wort)]
if fehlt:
    print(tr("Es fehlen Pakete. Installiere sie und starte dann noch einmal:"), "\n  sudo apt install " + " ".join(fehlt))
    sys.exit(1)
from gi.repository import Adw
if (Adw.get_major_version(), Adw.get_minor_version()) < (1, 7):
    print(tr("LiFlow braucht Ubuntu 25.04 oder neuer (libadwaita 1.7)."))
    sys.exit(1)
P
}
kuerzel() { python3 - "$1" "$BIN" <<'P'
import sys
from gi.repository import Gio
from liflow.i18n import tr
fest = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/"
mk = Gio.Settings.new("org.gnome.settings-daemon.plugins.media-keys")
liste = mk.get_strv("custom-keybindings")                               # fremde Kürzel bleiben
for ort, name, wort, taste in (("liflow/", tr("LiFlow: Aufnahme starten/beenden"), "--umschalten", "<Shift><Control>6"),
                               ("liflow-pause/", tr("LiFlow: Aufnahme anhalten/fortsetzen"), "--pause", "<Shift><Control>7"),
                               ("liflow-marke/", tr("LiFlow: Marker hinzufügen"), "--marke", "<Shift><Control>8")):
    liste = [p for p in liste if p != fest + ort]
    k = Gio.Settings.new_with_path("org.gnome.settings-daemon.plugins.media-keys.custom-keybinding", fest + ort)
    if sys.argv[1] == "an":
        k.set_string("name", name)
        k.set_string("command", f"{sys.argv[2]} {wort}")
        k.set_string("binding", taste)
        liste.append(fest + ort)
    else:
        for n in ("name", "command", "binding"):
            k.reset(n)
mk.set_strv("custom-keybindings", liste)
Gio.Settings.sync()
P
}
if [ "$1" = "--weg" ]; then
    kuerzel aus; rm -rf "$ORT" "$BIN" "$D/applications/$ID.desktop" "$D/icons/hicolor/scalable/apps/$ID.svg"
    alles=$2
    if [ -z "$alles" ] && [ -t 0 ]; then
        sag "Auch Einstellungen, Zwischenspeicher und die Zugänge zu deinen Servern löschen? Aufnahmen bleiben. [j/N]"
        read -r a || a=
        case "$a" in [jJyYoO]*) alles=--alles;; esac
    fi
    if [ "$alles" = "--alles" ]; then
        python3 -c 'from liflow import einstellungen, medienserver; medienserver.entferne_alle(); einstellungen.setze_zeichen(None)' 2>/dev/null || sag "Der Zugang im Schlüsselbund ließ sich nicht löschen."
        rm -rf "${XDG_CONFIG_HOME:-$HOME/.config}/liflow.json" "${XDG_CACHE_HOME:-$HOME/.cache}/liflow"
    fi
    sag "LiFlow entfernt."; exit 0
fi
pruefe
if [ ! liflow/pw-zusatz.so -nt zusatz/pw-zusatz.c ]; then
    sh zusatz/bauen.sh || { sag "Der Aufnahme-Zusatz ließ sich nicht bauen. Installiere libpipewire-0.3-dev und starte dann noch einmal."; exit 1; }
fi
mkdir -p "$ORT" "$(dirname "$BIN")" "$D/applications" "$D/icons/hicolor/scalable/apps"
rm -rf "$ORT/liflow"; cp -r liflow "$ORT/"; rm -rf "$ORT/liflow/__pycache__"
sed "s|@ORT@|$ORT|" daten/liflow > "$BIN"; chmod +x "$BIN"
sed "s|@BIN@|$BIN|" daten/$ID.desktop > "$D/applications/$ID.desktop"
cp daten/$ID.svg "$D/icons/hicolor/scalable/apps/"
update-desktop-database "$D/applications" 2>/dev/null || true
gtk-update-icon-cache -qtf "$D/icons/hicolor" 2>/dev/null || true
kuerzel an
sag "LiFlow installiert."
