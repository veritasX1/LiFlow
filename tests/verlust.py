"""Keine Aufnahme geht verloren: hart beendet, Speicher voll, Bildstrom weg. Lauf: PRUEFE=verlust tests/waise.sh"""
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from liflow import aufnahme, rettung  # noqa: E402

ORT = Path(os.environ["TMPDIR"])
assert "lf." in os.environ["XDG_RUNTIME_DIR"], "nur in der unsichtbaren Sitzung"


def filmlaenge(ordner, spur="v:0"):
    e = subprocess.run(["ffprobe", "-v", "error", "-select_streams", spur, "-show_entries", "packet=pts_time", "-of", "csv=p=0", ordner / "aufnahme.mp4"], capture_output=True, text=True)
    return max((float(z.strip(",")) for z in e.stdout.split()), default=0.0) if e.returncode == 0 else 0.0


def lueckenlos(ordner):
    """Die Bilder liegen in der richtigen Reihenfolge, auch bei ruhigem Bildschirm kommt alle halbe Sekunde eines."""
    e = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts_time,dts_time", "-of", "csv=p=0", ordner / "aufnahme.mp4"], capture_output=True, text=True)
    paare = [x.strip(",").split(",") for x in e.stdout.split()]
    assert all(p == d for p, d in paare), paare
    z = [float(p) for p, _d in paare]
    ab = [round(b - a, 3) for a, b in zip(z, z[1:])]
    print(f"{ordner.name}: {len(z)} Bilder ab {z[0]:.2f} s, Abstände {min(ab)} bis {max(ab)} s" + (f" {z}" if max(ab) > 0.6 else ""))
    return 0.0009 < min(ab) and max(ab) < 0.7


def getoetet():
    """Aufnahmeprozess mitten in der Aufnahme mit SIGKILL beendet, der Ton still: LiFlow stellt sie beim Öffnen her."""
    ort = ORT / "Getötet.liflow"
    p = aufnahme.starte_prozess(ort, True, False, None, (0, 0, 640, 480))
    assert json.loads(p.stdout.readline())["art"] == "laeuft"
    time.sleep(0.5)
    waehrend = rettung.laeuft(ort) and not rettung.noetig(ort)
    time.sleep(5)
    p.kill()
    p.wait()
    noetig = rettung.noetig(ort)
    rettung.fertigstellen(ort)
    bild, ton = filmlaenge(ort), filmlaenge(ort, "a:0")
    print(f"Getötet nach 5,5 s: Bild bis {bild:.2f} s, Ton bis {ton:.2f} s, Dateien {sorted(d.name for d in ort.iterdir())}")
    dauer = [float(x) for x in subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=duration", "-of", "csv=p=0", ort / "aufnahme.mp4"], capture_output=True, text=True).stdout.split()]
    print("Dauer von Bild und Ton", dauer)                  # der Encoder hält die letzten Bilder zurück; das letzte steht bis zum Ende des Tons
    return waehrend and noetig and bild > 1.5 and ton > 4 and abs(dauer[0] - dauer[1]) < 0.7 and not rettung.noetig(ort) and not (ort / "aufnahme.mkv").exists()


def grenze():
    """Der Speicher ist voll (hier: die Datei darf nicht größer werden): Was hineinpasste, bleibt."""
    import resource
    ort = ORT / "Voll.liflow"
    signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
    alt = resource.getrlimit(resource.RLIMIT_FSIZE)
    resource.setrlimit(resource.RLIMIT_FSIZE, (40_000, alt[1]))
    try:
        p = aufnahme.starte_prozess(ort, True, False, None, (0, 0, 640, 480))
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE, alt)
    ab, arten = time.monotonic(), []
    for zeile in p.stdout:
        arten.append(json.loads(zeile))
    p.wait(20)
    if rettung.noetig(ort):
        rettung.fertigstellen(ort)
    print("Voll:", arten, f"nach {time.monotonic() - ab:.1f} s, Bild bis {filmlaenge(ort):.2f} s")
    return arten[-1]["art"] == "fertig" and bool(arten[-1]["fehler"]) and filmlaenge(ort) > 0.3


def bildstrom_weg():
    """GNOME beendet die Freigabe mitten in der Aufnahme, wie über das orange Symbol: Bild und Ton enden zusammen, nichts fehlt."""
    from gi.repository import Gio
    ort = ORT / "Freigabe.liflow"
    p = aufnahme.starte_prozess(ort, True, False, None, (0, 0, 640, 480))
    assert json.loads(p.stdout.readline())["art"] == "laeuft"
    time.sleep(4)
    knoten = [k for k in json.loads(subprocess.run(["pw-dump"], capture_output=True, text=True).stdout or "[]") if (k.get("info") or {}).get("props", {}).get("media.class") == "Video/Source"
              or "Stream/Output/Video" in str((k.get("info") or {}).get("props", {}).get("media.class"))]
    for k in knoten:
        subprocess.run(["pw-cli", "destroy", str(k["id"])], capture_output=True)
    ab = time.monotonic()
    if not knoten:
        print("Freigabe: kein Bildstrom gefunden")
    try:
        p.wait(20)
        rest = [json.loads(z) for z in p.stdout]
    except subprocess.TimeoutExpired:
        p.kill()
        rest = []
    print(f"Freigabe weg: {rest} nach {time.monotonic() - ab:.1f} s, Bild bis {filmlaenge(ort):.2f} s, Ton bis {filmlaenge(ort, 'a:0'):.2f} s")
    return bool(knoten and rest) and rest[-1]["art"] == "fertig" and filmlaenge(ort) > 3 and filmlaenge(ort, "a:0") > 3.5


gut = all([getoetet(), bildstrom_weg(), grenze()])
gut &= all([lueckenlos(ORT / f"{n}.liflow") for n in ("Getötet", "Freigabe", "Voll")])
print("bestanden" if gut else "NICHT bestanden")
sys.exit(not gut)
