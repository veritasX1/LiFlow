"""Sind alle Fenster zu, ist auch kein LiFlow-Prozess mehr da. Lauf: PRUEFE=ende tests/waise.sh"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, os.environ.get("LIFLOW_STAND") or str(Path(__file__).resolve().parent.parent))
ORT = Path(os.environ["TMPDIR"])
assert "lf." in os.environ["XDG_RUNTIME_DIR"], "nur in der unsichtbaren Sitzung"


def app_lauf(fall):
    """Das echte main() in einem eigenen Prozess; nach 3 s werden alle sichtbaren Fenster geschlossen."""
    from liflow import app as a, aufnahme, editor
    from gi.repository import GLib
    ordner = ORT / f"{fall}.liflow"

    def kaputt(*_, **__):
        raise RuntimeError("absichtlicher Fehler")
    sys.argv = sys.argv[:1]
    if fall in ("film", "unlesbar", "halb", "sichern", "helfer", "danach"):
        ordner.mkdir()
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=640x480:r=30:d=4", "-pix_fmt", "yuv420p", ordner / "aufnahme.mp4"], check=True)
        (ordner / "zeiger.txt").touch()
        (ordner / "aufnahme.json").write_text(json.dumps({"basis": 0, "breite": 640, "hoehe": 480, "kamera": False, "ton": False, "mikrofon": False, "beginn": 0}))
        if fall in ("unlesbar", "danach"):
            (ordner / "projekt.json").write_text("{ kaputt")
        sys.argv.append(str(ordner))
    if fall == "leer":
        sys.argv.append("--neu")
    if fall == "halb":                      # scheitert erst, wenn das Fenster schon angemeldet ist
        editor.Editor.bauen = kaputt
    if fall == "aufnahme":                  # der Aufnahmeprozess stirbt sofort, danach scheitert auch die Behandlung
        aufnahme.starte_prozess = lambda o, *_, **__: (Path(o).mkdir(parents=True), subprocess.Popen(["false"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True))[1]
        a.App.weiter_nach_aufnahme = kaputt
    if fall == "startfehler":
        aufnahme.starte_prozess = kaputt

    def tu():
        app = a.Gio.Application.get_default()
        if fall == "sichern":               # das Projekt ist offen, erst beim Schließen geht es schief
            editor.Projekt.sichern = kaputt
        if fall == "danach":                # erst scheitert das Öffnen, dann wird anderes geöffnet und geschlossen
            app.neues_projekt()
        if fall in ("aufnahme", "startfehler"):
            app.nimm_auf()
        if fall == "helfer":                # ein Hilfsprozess, der auf SIGTERM nicht hört, mit Kind
            subprocess.Popen(["bash", "-c", "trap '' TERM; sleep 98765 & wait; wait"])
        GLib.timeout_add(1500, zu)
        return False

    def zu():
        alle = a.Gio.Application.get_default().get_windows()
        print("FENSTER", [(type(w).__name__, w.get_visible()) for w in alle], flush=True)
        fenster = [w for w in alle if w.get_visible()]
        print("GESCHLOSSEN", len(fenster), flush=True)
        for w in fenster:
            for d in list(w.get_dialogs()) if hasattr(w, "get_dialogs") else []:
                d.force_close()
            w.close()
        return False
    GLib.timeout_add(1500, tu)
    sys.exit(a.main())


def reste(pid):
    """Was aus der Sitzung des Prozesses noch lebt."""
    aus = subprocess.run(["ps", "-o", "pid=,stat=,args=", "-s", str(pid)], capture_output=True, text=True).stdout.splitlines()
    return [z.strip() for z in aus if not z.split()[1].startswith("Z")]


def pruefe(fall):
    log = ORT / f"{fall}.log"
    with log.open("w") as f:
        p = subprocess.Popen([sys.executable, "-u", __file__, fall], stdout=f, stderr=subprocess.STDOUT, start_new_session=True)
    ende = time.monotonic() + 15
    zu = None
    while time.monotonic() < ende and p.poll() is None:
        if zu is None and "GESCHLOSSEN" in log.read_text():
            zu = time.monotonic()
            ende = zu + 7
        time.sleep(0.1)
    dauer = time.monotonic() - (zu or time.monotonic())
    uebrig = reste(p.pid)
    text = log.read_text()
    gut = "GESCHLOSSEN" in text and "GESCHLOSSEN 0" not in text and p.poll() is not None and not uebrig
    print(f"{fall}: {'gut' if gut else 'FEHLER'}, beendet {dauer:.1f} s nach dem Schließen, übrig {uebrig}, {next((z for z in text.splitlines() if z.startswith('FENSTER')), '')}", flush=True)
    if not gut:
        print(text[-700:])
        subprocess.run(["pkill", "-KILL", "-s", str(p.pid)])
    return gut


if len(sys.argv) > 1:
    app_lauf(sys.argv[1])
faelle = os.environ.get("FAELLE", "").split() or ("start", "leer", "film", "unlesbar", "danach", "halb", "sichern", "aufnahme", "startfehler", "helfer")
gut = all([pruefe(f) for f in faelle])
print("bestanden" if gut else "NICHT bestanden")
sys.exit(not gut)
