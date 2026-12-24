#!/bin/sh
# Modelltests in zwei Prozessen nebeneinander: Export und alles Übrige
cd "$(dirname "$0")" || exit 1
A="-k test_ausgabe -k test_ton_in -k test_bildwerte -k test_keyframes_im_bild -k test_keyframes_laut -k test_ausschnitt"
B=$(grep -o "def test_[a-z_]*" test_projekt.py | cut -c5- | grep -v "^test_ausgabe\|^test_ton_in\|^test_bildwerte\\|^test_keyframes_im\\|^test_keyframes_laut\\|^test_ausschnitt" | sed 's/^/-k /')
python3 -W ignore test_projekt.py $A 2>&1 & eins=$!
python3 -W ignore test_projekt.py $B 2>&1; zwei=$?
wait $eins && exit $zwei
