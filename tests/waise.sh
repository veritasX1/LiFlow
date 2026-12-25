#!/bin/bash
# Mit PRUEFE=verlust: Bleibt eine Aufnahme erhalten, die hart beendet wird?
# Mit PRUEFE=ende: Läuft nach dem Schließen aller Fenster nichts unsichtbar weiter?
# Mit PRUEFE=nachvorn: Kommt nach einer Aufnahme das Schnittfenster wieder nach vorn?
# Prüft in einer unsichtbaren Sitzung, dass kein Aufnahmeprozess übrig bleibt. Ton nur aus einem stummen Ausgang dieser Sitzung, kein Mikrofon, keine Kamera.
cd "$(dirname "$0")/.." || exit 1
RT=$(mktemp -d /tmp/lf.XXXX); chmod 700 "$RT"
trap 'fusermount3 -uzq "$RT/doc"; for _i in 1 2 3 4 5; do rm -rf --one-file-system "$RT" 2>/dev/null && [ ! -e "$RT" ] && break; sleep 0.5; done' EXIT     # Dienste der Sitzung schreiben noch kurz nach
trap 'exit 143' INT TERM
env -u DISPLAY -u WAYLAND_DISPLAY -u DBUS_SESSION_BUS_ADDRESS TMPDIR="$RT" XDG_RUNTIME_DIR="$RT" XDG_CONFIG_HOME="$RT/cfg" XDG_DATA_HOME="$RT/data" LIFLOW_ABLAGE="$RT/ablage" PRUEFE="${PRUEFE:-waise}" \
  XDG_CACHE_HOME="$RT/cache" GSETTINGS_BACKEND=memory PULSE_SERVER="unix:$RT/pulse/native" \
  timeout 110 dbus-run-session -- bash -c '
    pipewire >"$TMPDIR/pw.log" 2>&1 & P=$!
    sleep 0.5; wireplumber -p policy >"$TMPDIR/wp.log" 2>&1 & W=$!
    pipewire-pulse >"$TMPDIR/pp.log" 2>&1 & Q=$!
    sleep 0.5; pw-cli create-node adapter "{ factory.name=support.null-audio-sink node.name=stumm media.class=Audio/Sink object.linger=true audio.position=[FL FR] }" >/dev/null
    gnome-shell --headless --wayland-display=lf --virtual-monitor 1400x900@60 >"$TMPDIR/shell.log" 2>&1 & export SHELL_PID=$!
    for i in $(seq 60); do [ -S "$TMPDIR/lf" ] && break; sleep 0.25; done
    sleep 1
    [ $PRUEFE != nachvorn ] && [ $PRUEFE != ende ] || export WAYLAND_DISPLAY="$TMPDIR/lf" GDK_BACKEND=wayland
    timeout 100 python3 -u tests/$PRUEFE.py 2>&1; R=$?
    kill $Q $W $P $SHELL_PID 2>/dev/null; exit $R'
