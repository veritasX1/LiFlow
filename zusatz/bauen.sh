#!/bin/sh
# Baut liflow/pw-zusatz.so. Fehlen die Kopfdateien von PipeWire (libpipewire-0.3-dev, libspa-0.2-dev), werden nur sie aus dem
# Ubuntu-Archiv in einen Zwischenordner geholt; installiert wird nichts, Root ist nicht nötig. INC=<ordner>/usr/include gibt sie selbst vor.
set -e
cd "$(dirname "$0")"
INC=${INC:-/usr/include}
if [ ! -d "$INC/pipewire-0.3" ] || [ ! -d "$INC/spa-0.2" ]; then
    T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
    (cd "$T" && apt-get -qq download libpipewire-0.3-dev libspa-0.2-dev >/dev/null && for p in *.deb; do dpkg-deb -x "$p" k; done)
    INC="$T/k/usr/include"
fi
${CC:-cc} -shared -fPIC -O2 -Wall -I"$INC/pipewire-0.3" -I"$INC/spa-0.2" -D_REENTRANT -o ../liflow/pw-zusatz.neu pw-zusatz.c -ldl
mv ../liflow/pw-zusatz.neu ../liflow/pw-zusatz.so
