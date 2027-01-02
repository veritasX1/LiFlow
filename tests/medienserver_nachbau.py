"""Nachgebauter Emby- bzw. Jellyfin-Server mit eigenen Testdateien. Merkt sich jede Anfrage; kann langsam sein, ausfallen und mitten in einer Datei abbrechen."""
import json
import re
import socket
import struct
import subprocess
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PASSWORT, ZEICHEN, SCHLUESSEL = "geheimes-passwort", "zeichen-4711-geheim", "schluessel-0815-geheim"


class Dienst(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, *_):                 # Verbindungen, die LiFlow mitten im Film schließt, sind normal
        pass


class Nachbau:
    def __init__(self, ordner, jellyfin=False, film=60):
        self.jellyfin, self.anfragen, self.gesendet, self.langsam, self.abbruch, self.zugleich, self.hoechstens = jellyfin, [], 0, 0.0, None, 0, 0
        self.zaehlt = threading.Lock()
        self.ordner = ordner
        ordner.mkdir(exist_ok=True)
        ff = lambda *a: subprocess.run(["ffmpeg", "-v", "error", "-y", *a], check=True)
        self.film, self.foto, self.lied = ordner / "film.mkv", ordner / "foto.jpg", ordner / "lied.mp3"
        # viel Rauschen, damit die Datei groß genug ist, um Teilabrufe zu sehen; die Helligkeit verrät die Stelle im Film
        ff("-f", "lavfi", "-i", f"testsrc2=s=1280x720:r=25:d={film},noise=alls=30:allf=t", "-f", "lavfi", "-i", f"sine=f=440:d={film}", "-c:v", "libx264", "-preset", "ultrafast", "-g", "125",
           "-b:v", "12M", "-c:a", "ac3", self.film)
        ff("-f", "lavfi", "-i", "testsrc2=s=800x600", "-frames:v", "1", self.foto)
        ff("-f", "lavfi", "-i", "sine=f=330:d=20", self.lied)
        t = lambda nr, typ, name, dauer=0, **k: {"Id": nr, "Type": typ, "Name": name, "RunTimeTicks": int(dauer * 1e7), "ImageTags": {"Primary": "x"}, "BackdropImageTags": [], **k}
        self.dinge = [t("1", "Movie", "Der Wald", film, ProductionYear=2019, BackdropImageTags=["y"]),
                      t("2", "Episode", "Ankunft", film, SeriesName="Die Reise", ParentIndexNumber=1, IndexNumber=2),
                      t("3", "Photo", "Wald am Morgen"), t("4", "Audio", "Waldlied", 20, Artists=["Testchor"], Album="Lieder")]
        self.dinge += [t(f"m{i}", "Video", f"Heimvideo {i}", film) for i in range(40)]
        nachbau = self

        class Antwort(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def setup(self):
                super().setup()
                self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 1 << 17)        # sonst zählt mit, was nur im Puffer liegt

            def log_message(self, *_):
                pass

            def sende(self, daten, status=200, typ="application/json"):
                daten = daten if isinstance(daten, bytes) else json.dumps(daten).encode()
                self.send_response(status)
                self.send_header("Content-Type", typ)
                self.send_header("Content-Length", str(len(daten)))
                self.end_headers()
                self.beantwortet()
                self.wfile.write(daten)

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                self.daten = json.loads(self.rfile.read(n) or b"{}")
                self.do_GET()

            def do_GET(self):
                with nachbau.zaehlt:
                    self.offen = True
                    nachbau.zugleich += 1
                    nachbau.hoechstens = max(nachbau.hoechstens, nachbau.zugleich)
                try:
                    self.antworte()
                finally:
                    self.beantwortet()

            def beantwortet(self):
                """Zählt vor dem letzten Byte ab: Ist es da, darf LiFlow schon das Nächste fragen (Karte 5432daea)."""
                with nachbau.zaehlt:
                    nachbau.zugleich -= self.offen
                    self.offen = False

            def antworte(self):
                z = urllib.parse.urlsplit(self.path)
                q = dict(urllib.parse.parse_qsl(z.query))
                nachbau.anfragen.append((self.command, self.path, self.headers.get("Range")))
                time.sleep(nachbau.langsam)
                pfad = z.path
                if nachbau.jellyfin == pfad.startswith("/emby"):
                    return self.sende(b"", 404)
                pfad = pfad.removeprefix("/emby")
                if pfad == "/System/Info/Public":
                    return self.sende({"Id": "s1", "Version": "10.11.0" if nachbau.jellyfin else "4.9.3.0", "ServerName": "Test"} | ({"ProductName": "Jellyfin Server"} if nachbau.jellyfin else {}))
                if pfad == "/Users/AuthenticateByName":
                    if "Client=" not in self.headers.get("Authorization", "") or self.daten != {"Username": "erika.mustermann", "Pw": PASSWORT}:
                        return self.sende(b"", 401)
                    return self.sende({"AccessToken": ZEICHEN, "User": {"Id": "u1", "Name": "erika.mustermann"}})
                if self.headers.get("X-Emby-Token") not in (ZEICHEN, SCHLUESSEL):
                    return self.sende(b"", 401)
                if pfad == "/Users":
                    return self.sende([{"Id": "u1", "Name": "erika.mustermann"}, {"Id": "u2", "Name": "gast"}])
                if pfad == "/Users/u1/Views" or pfad == "/Users/u2/Views":
                    return self.sende({"Items": [{"Id": "b1", "Name": "Filme", "CollectionType": "movies"}, {"Id": "b2", "Name": "Heimvideos", "CollectionType": "homevideos"},
                                                 {"Id": "b3", "Name": "Musik", "CollectionType": "music"}, {"Id": "b4", "Name": "Bücher", "CollectionType": "books"}]})
                if re.fullmatch("/Users/u[12]/Items", pfad):
                    da = [d for d in nachbau.dinge if d["Type"] in q["IncludeItemTypes"].split(",") and q.get("SearchTerm", "").lower() in d["Name"].lower()]
                    if q.get("ParentId") == "b1":
                        da = [d for d in da if d["Type"] == "Movie"]
                    a = int(q["StartIndex"])
                    return self.sende({"Items": da[a:a + int(q["Limit"])]})
                if m := re.fullmatch(r"/Users/u[12]/Items/(\w+)", pfad):
                    d = next(d for d in nachbau.dinge if d["Id"] == m[1])
                    return self.sende(d | {"MediaSources": [{"Id": "f" + m[1], "Protocol": "File", "Size": nachbau.datei(d).stat().st_size, "RunTimeTicks": d["RunTimeTicks"]}]})
                if "/Images/" in pfad:
                    return self.sende(nachbau.foto.read_bytes(), typ="image/jpeg")
                if m := re.fullmatch(r"/(?:Videos|Audio)/(\w+)/stream|/Items/(\w+)/Download", pfad):
                    if m[1] and q.get("static") != "true":
                        return self.sende(b"", 500)
                    return self.stroeme(nachbau.datei(next(d for d in nachbau.dinge if d["Id"] == (m[1] or m[2]))))
                if pfad == "/Sessions/Logout":
                    return self.sende(b"", 204)
                self.sende(b"", 404)

            def stroeme(self, p):
                gross = p.stat().st_size
                r = re.match(r"bytes=(\d+)-(\d*)", self.headers.get("Range") or "")
                a, b = (int(r[1]), int(r[2] or gross - 1)) if r else (0, gross - 1)
                self.send_response(206 if r else 200)
                self.send_header("Content-Length", str(b - a + 1))
                self.send_header("Accept-Ranges", "bytes")
                if r:
                    self.send_header("Content-Range", f"bytes {a}-{b}/{gross}")
                self.end_headers()
                with open(p, "rb") as f:
                    f.seek(a)
                    rest = b - a + 1
                    try:
                        while rest and (block := f.read(min(65536, rest))):
                            if nachbau.abbruch is not None and f.tell() > nachbau.abbruch:
                                self.close_connection = True
                                return
                            self.wfile.write(block)
                            nachbau.gesendet += len(block)
                            rest -= len(block)
                    except OSError:
                        self.close_connection = True
        self.dienst = Dienst(("127.0.0.1", 0), Antwort)
        self.ort = f"127.0.0.1:{self.dienst.server_address[1]}"
        threading.Thread(target=self.dienst.serve_forever, args=(0.05,), daemon=True).start()

    def datei(self, d):
        return {"Photo": self.foto, "Audio": self.lied}.get(d["Type"], self.film)

    def zu(self):
        self.dienst.shutdown()
        self.dienst.server_close()


IMMICH = "immich-schluessel-2342-geheim"


class ImmichNachbau:
    """Immich, soweit LiFlow es fragt, nach der Beschreibung der API 3.2.2. Enthält Aufnahmen, die nie erscheinen dürfen."""

    def __init__(self, ordner, rechte=("asset.read", "asset.view", "asset.download", "album.read", "person.read"), klug=True):
        self.rechte, self.klug, self.anfragen, self.gesendet = rechte, klug, [], 0
        ordner.mkdir(exist_ok=True)
        ff = lambda *a: subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, a)], check=True)
        self.foto, self.gross, self.klein, self.film, self.hoch = (ordner / n for n in ("foto.jpg", "gross.jpg", "klein.webp", "film.mp4", "hoch.mp4"))
        ff("-f", "lavfi", "-i", "color=red:s=400x200", "-vf", "drawbox=0:0:60:60:blue:fill", "-frames:v", "1", ordner / "roh.jpg")
        d, x = (ordner / "roh.jpg").read_bytes(), b"Exif\0\0" + self.exif()
        self.foto.write_bytes(d[:2] + b"\xff\xe1" + struct.pack(">H", len(x) + 2) + x + d[2:])
        ff("-f", "lavfi", "-i", "color=green:s=1440x1080", "-frames:v", "1", self.gross)
        ff("-f", "lavfi", "-i", "testsrc2=s=250x250", "-frames:v", "1", self.klein)
        ff("-f", "lavfi", "-i", "testsrc2=s=1280x720:d=8", "-f", "lavfi", "-i", "sine=d=8", "-metadata", "location=+54.1000+007.2000/", "-metadata", "title=GEHEIMTITEL", "-movflags", "use_metadata_tags", self.film)
        ff("-display_rotation", "90", "-i", self.film, "-c", "copy", self.hoch)
        a = lambda nr, name, typ="IMAGE", mime="image/jpeg", sicht="timeline", tag="2024-12-24", **k: {
            "id": nr, "originalFileName": name, "type": typ, "originalMimeType": mime, "visibility": sicht, "isTrashed": False, "isFavorite": False, "duration": 8000 if typ == "VIDEO" else None,
            "localDateTime": tag + "T12:00:00.000Z", "exifInfo": {"fileSizeInByte": 12345, "latitude": 54.1, "city": "Musterstadt"}, "livePhotoVideoId": None} | k
        self.dinge = [a("i1", "Wald.jpg", isFavorite=True), a("i2", "Handy.HEIC", mime="image/heic"), a("i3", "Live.jpg", livePhotoVideoId="v3", tag="2023-05-01"), a("v1", "Film.mp4", "VIDEO", "video/mp4"),
                      a("v2", "Hochkant.mp4", "VIDEO", "video/mp4"), a("v3", "Live.mp4", "VIDEO", "video/mp4", "hidden"), a("g1", "GESPERRT.jpg", sicht="locked"), a("p1", "PAPIERKORB.jpg", isTrashed=True),
                      a("z1", "Archiviert.jpg", sicht="archive")] + [a(f"m{i}", f"Bild {i}.jpg", tag="2022-01-02") for i in range(40)]
        nachbau = self

        class Antwort(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_):
                pass

            def sende(self, daten, status=200, typ="application/json"):
                daten = daten if isinstance(daten, bytes) else json.dumps(daten).encode()
                a, b, r = 0, len(daten) - 1, re.match(r"bytes=(\d+)-(\d*)", self.headers.get("Range") or "")
                if r and status == 200:
                    a, b, status = int(r[1]), int(r[2] or b), 206
                self.send_response(status)
                self.send_header("Content-Type", typ)
                self.send_header("Content-Length", str(b - a + 1 if daten else 0))
                self.send_header("Accept-Ranges", "bytes")
                if status == 206:
                    self.send_header("Content-Range", f"bytes {a}-{b}/{len(daten)}")
                self.end_headers()
                try:
                    self.wfile.write(daten[a:b + 1])
                except OSError:
                    self.close_connection = True

            def do_POST(self):
                self.daten = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                self.do_GET()

            def do_GET(self):
                z = urllib.parse.urlsplit(self.path)
                q, pfad = dict(urllib.parse.parse_qsl(z.query)), z.path
                nachbau.anfragen.append((self.command, self.path, getattr(self, "daten", None)))
                if not pfad.startswith("/api/"):
                    return self.sende(b"<!doctype html><title>Immich</title>", typ="text/html")     # so antwortet die Weboberfläche auf alles andere
                if pfad == "/api/server/ping":
                    return self.sende({"res": "pong"})
                if pfad == "/api/server/version":
                    return self.sende({"major": 3, "minor": 2, "patch": 2, "prerelease": None})
                if self.headers.get("x-api-key") != IMMICH:
                    return self.sende({"message": "Invalid API key"}, 401)
                darf = lambda recht: recht in nachbau.rechte or "all" in nachbau.rechte
                if pfad == "/api/api-keys/me":
                    return self.sende({"id": "k", "name": "LiFlow", "permissions": list(nachbau.rechte)})
                if pfad == "/api/server/features":
                    return self.sende({"smartSearch": nachbau.klug})
                recht = {"/api/albums": "album.read", "/api/people": "person.read"}.get(pfad) or ("asset.view" if "/thumbnail" in pfad else "asset.download" if "/original" in pfad else "asset.read")
                if not darf(recht):
                    return self.sende({"message": f"Missing required permission: {recht}"}, 403)
                if pfad == "/api/albums":
                    return self.sende([{"id": "al1", "albumName": "Urlaub", "assetCount": 1, "endDate": "2024"}, {"id": "al2", "albumName": "Leer", "assetCount": 0}])
                if pfad == "/api/people":
                    return self.sende({"people": [{"id": "pe1", "name": "Testperson"}, {"id": "pe2", "name": ""}, {"id": "pe3", "name": "Versteckt", "isHidden": True}]})
                if pfad == "/api/timeline/buckets":
                    return self.sende([{"timeBucket": "2024-12-01", "count": 4}, {"timeBucket": "2022-01-01", "count": 40}])
                if pfad in ("/api/search/metadata", "/api/search/smart"):
                    d = self.daten
                    if pfad.endswith("smart") and (not nachbau.klug or nachbau.klug == "kaputt"):
                        return self.sende({"message": "Machine learning"}, 500)
                    da = [a for a in nachbau.dinge if a["type"] == d["type"]]                 # auch Gesperrtes: LiFlow muss es selbst noch einmal aussieben
                    if d.get("visibility") == "archive":
                        da = [a for a in da if a["visibility"] == "archive"]
                    da = [a for a in da if (not d.get("isFavorite") or a["isFavorite"]) and (not d.get("albumIds") or a["id"] == "i2") and (not d.get("personIds") or a["id"] == "i3") and
                          d.get("takenAfter", "0") <= a["localDateTime"] <= d.get("takenBefore", "9") and d.get("originalFileName", "").lower() in a["originalFileName"].lower() and
                          d.get("query", "").lower() in a["originalFileName"].lower() and d.get("city", "Musterstadt") == "Musterstadt" and "country" not in d]
                    ab = (d["page"] - 1) * d["size"]
                    return self.sende({"albums": {}, "assets": {"items": da[ab:ab + d["size"]], "nextPage": str(d["page"] + 1) if len(da) > ab + d["size"] else None}})
                if m := re.fullmatch(r"/api/assets/(\w+)(/thumbnail|/original)?", pfad):
                    a = next(a for a in nachbau.dinge if a["id"] == m[1])
                    if not m[2]:
                        return self.sende(a)
                    if m[2] == "/thumbnail":
                        return self.sende((nachbau.klein if q["size"] == "thumbnail" else nachbau.gross).read_bytes(), typ="image/webp" if q["size"] == "thumbnail" else "image/jpeg")
                    daten = b"HEIC kann ffmpeg hier nicht lesen" if "heic" in a["originalMimeType"] else {"v1": nachbau.film, "v2": nachbau.hoch, "v3": nachbau.film}.get(m[1], nachbau.foto).read_bytes()
                    return self.sende(daten, typ=a["originalMimeType"])
                self.sende(b"", 404)
        self.dienst = Dienst(("127.0.0.1", 0), Antwort)
        self.ort = f"127.0.0.1:{self.dienst.server_address[1]}"
        threading.Thread(target=self.dienst.serve_forever, args=(0.05,), daemon=True).start()

    @staticmethod
    def exif():
        """Um 90° gedreht aufgenommen, mit Ort und Gerät"""
        e = lambda t, ty, n, v: struct.pack("<HHI", t, ty, n) + v
        b = b"II*\0" + struct.pack("<I", 8) + struct.pack("<H", 3) + e(0x10f, 2, 8, struct.pack("<I", 50)) + e(0x112, 3, 1, struct.pack("<HH", 6, 0)) + e(0x8825, 4, 1, struct.pack("<I", 58)) + struct.pack("<I", 0)
        return b + b"GEHEIM1\0" + struct.pack("<H", 2) + e(1, 2, 2, b"N\0\0\0") + e(2, 5, 3, struct.pack("<I", 88)) + struct.pack("<I", 0) + struct.pack("<6I", 54, 1, 7, 1, 30, 1)

    def zu(self):
        self.dienst.shutdown()
        self.dienst.server_close()
