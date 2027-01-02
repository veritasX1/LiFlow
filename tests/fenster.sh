#!/bin/bash
# Prüft das Schnittfenster in einer eigenen, unsichtbaren GNOME-Sitzung. Nichts erscheint auf dem echten Bildschirm, kein Ton.
#   tests/fenster.sh [ordner für Bilder]        Mit ABLAUF=neu nur die leer angelegten Projekte, mit ABLAUF=ablage nur Sichern und Öffnen, mit ABLAUF=voll nur die volle Platte und beschädigte Projekte, mit ABLAUF=medien nur das Medienfenster, mit ABLAUF=server nur Emby, mit ABLAUF=immich nur Immich, mit ABLAUF=rettung nur liegen gebliebene Aufnahmen, mit ABLAUF=doppelt nur den zweiten Druck auf Aufnehmen, während noch gesichert wird.
cd "$(dirname "$0")/.." || exit 1
export BILDER=${1:-$(mktemp -d)}
RT=$(mktemp -d /tmp/lf.XXXX); chmod 700 "$RT"          # kurz: der Socketpfad darf höchstens 108 Zeichen haben
trap 'fusermount3 -uzq "$RT/doc"; for _i in 1 2 3 4 5; do rm -rf --one-file-system "$RT" 2>/dev/null && [ ! -e "$RT" ] && break; sleep 0.5; done' EXIT     # Dienste der Sitzung schreiben noch kurz nach
trap 'exit 143' INT TERM
env -u DISPLAY -u WAYLAND_DISPLAY -u DBUS_SESSION_BUS_ADDRESS TMPDIR="$RT" XDG_RUNTIME_DIR="$RT" XDG_CONFIG_HOME="$RT/cfg" XDG_DATA_HOME="$RT/data" LIFLOW_ABLAGE="$RT/ablage" \
  XDG_CACHE_HOME="$RT/cache" GSETTINGS_BACKEND=memory PULSE_SERVER=none \
  timeout 240 dbus-run-session -- bash -c '
    gnome-shell --headless --wayland-display=lf --virtual-monitor 1400x900@60 >"$XDG_RUNTIME_DIR/shell.log" 2>&1 & S=$!
    for i in $(seq 60); do [ -S "$XDG_RUNTIME_DIR/lf" ] && break; sleep 0.25; done
    [ -S "$XDG_RUNTIME_DIR/lf" ] || { echo "keine Sitzung"; tail -5 "$XDG_RUNTIME_DIR/shell.log"; exit 1; }
    WAYLAND_DISPLAY="$XDG_RUNTIME_DIR/lf" GDK_BACKEND=wayland python3 -u tests/fenster.py >"$BILDER/lauf.log" 2>&1; R=$?
    kill $S; exit $R' >"$RT/dienste.log" 2>&1
R=$?
cat "$BILDER/lauf.log" 2>/dev/null || tail -5 "$RT/dienste.log"
exit $R
