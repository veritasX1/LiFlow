"""Testprojekt im alten Format (Fassung 1) mit Kamera, zwei Tonspuren, Schnitt, Tempo, Medien und Musik. Nur erzeugte Testbilder."""
import atexit
import json
import os
os.environ.setdefault("LIFLOW_SPRACHE", "de")
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

ORT = Path(tempfile.mkdtemp(prefix="liflow-test-"))
atexit.register(shutil.rmtree, ORT, True)
signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))      # auch nach einem Abbruch (timeout) aufräumen
os.environ["XDG_CONFIG_HOME"], os.environ["XDG_CACHE_HOME"] = str(ORT / "cfg"), str(ORT / "cache")
(ORT / "cfg").mkdir()
(ORT / "cfg/liflow.json").write_text('{"quellen_gefragt": true}')


def ff(*arg):
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", *map(str, arg)], check=True)


def projekt(name="Test", schnitt=True):
    a = ORT / f"{name}.liflow"
    (a / "medien").mkdir(parents=True)
    x264 = ("-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-g", "30", "-c:a", "aac")
    ff("-f", "lavfi", "-i", "testsrc2=s=1366x768:r=60:d=6", "-f", "lavfi", "-i", "testsrc=s=640x480:r=30:d=6", "-f", "lavfi", "-i",
       "sine=f=300:d=6", "-f", "lavfi", "-i", "sine=f=500:d=6", "-map", 0, "-map", 1, "-map", 2, "-map", 3, *x264, a / "aufnahme.mp4")
    ff("-f", "lavfi", "-i", "color=red:s=400x300:d=1", "-frames:v", 1, "-pix_fmt", "rgba", a / "medien/b.png")
    ff("-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=4", "-f", "lavfi", "-i", "sine=f=600:d=4", *x264, a / "medien/v.mp4")
    ff("-f", "lavfi", "-i", "sine=f=900:d=10", "-c:a", "aac", "-ac", 2, a / "medien/m.m4a")
    (a / "aufnahme.json").write_text(json.dumps({"basis": 0, "breite": 1366, "hoehe": 768, "kamera": True, "ton": True, "mikrofon": True,
                                                 "beginn": 0}))
    (a / "zeiger.txt").write_text("".join(f"P {i * 16000} {100 + i * 3} {100 + i}\n" for i in range(370)))
    if schnitt:
        (a / "projekt.json").write_text(json.dumps({
            "fassung": 1, "dauer": 6.0, "clips": [{"von": 3.0, "bis": 6.0, "tempo": 1.0}, {"von": 0.0, "bis": 3.0, "tempo": 2.0}],
            "effekte": [
                {"nr": 1, "art": "text", "text": "Hallo", "x": 0.5, "y": 0.85, "groesse": 0.06, "farbe": "#ffffff", "grund": True, "von": 2.0,
                 "bis": 4.0},
                {"nr": 2, "art": "medium", "typ": "bild", "datei": "b.png", "seite": 4 / 3, "x": 0.25, "y": 0.3, "b": 0.3, "start": 0.0,
                 "laut": 1.0, "titel": "Bild", "von": 3.5, "bis": 5.5, "quelle": "Test, CC BY"},
                {"nr": 3, "art": "medium", "typ": "video", "datei": "v.mp4", "seite": 16 / 9, "dauer": 4.0, "hat_ton": True, "x": 0.6,
                 "y": 0.4, "b": 0.4, "start": 0.5, "laut": 0.7, "titel": "Video", "von": 0.5, "bis": 2.5},
                {"nr": 4, "art": "zoom", "faktor": 2.0, "x": 0.4, "y": 0.4, "von": 4.0, "bis": 5.8}],
            "werte": {"mikrofon": 0.5, "kamera_x": 0.99},
            "musik": [{"nr": 5, "art": "musik", "typ": "musik", "datei": "m.m4a", "titel": "Lied", "ab": 1.0, "start": 2.0, "laenge": 3.0,
                       "laut": 0.3, "dauer": 10.0}]}))
    return a
