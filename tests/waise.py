"""Der Aufnahmeprozess darf nicht übrig bleiben, wenn App oder Bildschirmsitzung wegfallen; die Aufnahme bleibt erhalten."""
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


def lebt(pid):
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return False


def app(name):
    """Steht für die App: startet die Aufnahme, meldet deren Nummer und wartet."""
    p = aufnahme.starte_prozess(ORT / name, False, False, None, (0, 0, 640, 480))
    print(p.pid, flush=True)
    for zeile in p.stdout:
        print(zeile, end="", flush=True)
    time.sleep(60)


def pausiert():
    """Zwei Sekunden Pause fehlen in Film und Zeigerspur; nach 4 s Aufnahme endet sie von selbst."""
    ort = ORT / "Pause"
    p = aufnahme.starte_prozess(ort, True, False, None, (0, 0, 640, 480), hoechstens=4)
    arten = []
    lies = lambda: arten.append(json.loads(p.stdout.readline())["art"])
    lies()
    ab = time.monotonic()
    for warte in (1.5, 2.0):
        time.sleep(warte)
        p.stdin.write("marke\n")
        p.stdin.write("pause\n")
        p.stdin.flush()
        lies()
    lies()
    lies()
    p.wait(20)
    dauer = time.monotonic() - ab
    zeiten = [float(x) for x in subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts_time", "-of", "csv=p=0",
                                                ort / "aufnahme.mp4"], capture_output=True, text=True).stdout.replace(",", " ").split()]
    luecke = max(b - a for a, b in zip(zeiten, zeiten[1:]))
    ton = float(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=duration", "-of", "csv=p=0", ort / "aufnahme.mp4"],
                               capture_output=True, text=True).stdout.strip() or 0)
    print(f"Ton {ton:.2f} s")
    if abs(ton - 4) > 0.5:
        return False
    basis = json.loads((ort / "aufnahme.json").read_text())["basis"]
    zeiger = [(int(z.split()[1]) - basis) / 1e6 for z in (ort / "zeiger.txt").read_text().splitlines()]
    marken = [round((int(z) - basis) / 1e6, 2) for z in (ort / "marken.txt").read_text().split()]
    print("Marken", marken)                                 # die zweite fiel in die Pause und steht an der Naht
    if len(marken) != 2 or not 0 < marken[1] - marken[0] < 0.3:
        return False
    print(arten, f"nach {dauer:.1f} s, Film {zeiten[0]:.2f} bis {zeiten[-1]:.2f} s, größte Lücke {luecke:.2f} s, Zeiger bis {max(zeiger, default=0):.2f} s")
    return arten == ["laeuft", "pause", "weiter", "sichert", "fertig"] and dauer > 3.6 and zeiten[0] < 0.6 and 3.3 < zeiten[-1] < 4.4 and luecke < 0.7 and max(zeiger, default=0) < 4.6


def filmlaenge(ordner, spur="v:0"):
    e = subprocess.run(["ffprobe", "-v", "error", "-select_streams", spur, "-show_entries", "packet=pts_time", "-of", "csv=p=0", ordner / "aufnahme.mp4"], capture_output=True, text=True)
    return max((float(z.strip(",")) for z in e.stdout.split()), default=0.0) if e.returncode == 0 else 0.0


def pruefe(name, wegfall):
    a = subprocess.Popen([sys.executable, "-u", __file__, name], stdout=subprocess.PIPE, text=True)
    pid = int(a.stdout.readline())
    art = json.loads(a.stdout.readline())["art"]
    assert art == "laeuft", art
    time.sleep(1.5)
    wegfall(a)
    ab = time.monotonic()
    while lebt(pid) and time.monotonic() - ab < 14:
        time.sleep(0.1)
    uebrig, dauer = lebt(pid), time.monotonic() - ab
    da = (ORT / name / "aufnahme.json").exists() and not rettung.noetig(ORT / name) and filmlaenge(ORT / name) > 0.8
    if uebrig:
        os.kill(pid, signal.SIGKILL)
    a.kill()
    print(f"{name}: {'bleibt übrig' if uebrig else f'beendet nach {dauer:.1f} s'}, Aufnahme {'gesichert' if da else 'fehlt'}")
    return not uebrig and da


if len(sys.argv) > 1:
    app(sys.argv[1])
else:
    gut = pausiert()
    gut &= pruefe("App abgestürzt", lambda a: a.kill())
    gut &= pruefe("Bildschirmsitzung weg", lambda a: os.kill(int(os.environ["SHELL_PID"]), signal.SIGTERM))
    print("bestanden" if gut else "NICHT bestanden")
    sys.exit(not gut)
