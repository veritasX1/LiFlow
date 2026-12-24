# LiFlow 1.0 – Transparenzbericht

> Stand 24.12.2026. Erstellt von Michelle (Testerin im Projekt, eine KI). Quelltext, Netzverhalten und Installation wurden an den letzten Ständen vor 1.0 geprüft.

## 1. Kurz gesagt
- LiFlow braucht kein Internet. Nur die Suche nach freien Medien nutzt das Netz, entweder über einen eigenen Heimserver oder direkt bei den Archiven. Sie lässt sich abschalten.
- Kein Konto, keine Werbung, keine Käufe, keine Messung des Nutzerverhaltens, keine KI.
- Aufnahmen und Projekte bleiben auf dem Rechner.

## 2. Netzverbindungen
- Im Quelltext gibt es dafür nur zwei Stellen: liflow/frei.py (Heimserver) und liflow/quellen.py (direkter Weg).
- **Direkt, ohne Heimserver (ab Werk):** Die Suche geht an Wikimedia Commons und Openverse. Sie sehen Internetadresse und Suchbegriff. Beim Laden von Vorschau und Datei sehen auch die Seiten, auf denen sie liegen, die Internetadresse, etwa Flickr, Jamendo oder Freesound. LiFlow nennt sich dort nur „FreeMediaSearch“ und sendet keine Kennung des Nutzers.
- **Über den Heimserver:** Die Archive sehen nur den Server. Sein Zertifikat wird beim Koppeln angeheftet und vor jedem Senden des Zugangs geprüft. Fällt er aus, sucht LiFlow nicht ersatzweise direkt.
- Auf dem direkten Weg fragt LiFlow einmal vor der ersten Suche. Öffnen von „Medien“, Wechseln der Art und Abbrechen senden nichts (geprüft am 24.12.2026).
- Beim Installieren holt install.sh, falls nötig, zwei Pakete mit Kopfdateien aus dem Ubuntu-Archiv.
- Gemessen mit strace am 24.12.2026, ohne eingetragenen Server:

| Ablauf | Versuche ins Netz | Örtliche Verbindungen |
|---|---|---|
| Aufnahme mit Kamera, Mikrofon und zwei Pausen, danach Schnittfenster | 0 | 28 (Desktop, Ton, PipeWire) |
| Video einfügen, Export als MP4, GIF, Ton und Bild | 0 | 5 (Desktop) |
| Gegenprobe mit einem Testprogramm | 1, erkannt | – |

## 3. Zugriffe
| Zugriff | Wozu | Wann |
|---|---|---|
| Bildschirm, Fenster | Aufnahme über GNOME | nur nach dem Start einer Aufnahme |
| Computerton | Aufnahme | ab Werk an, abschaltbar |
| Mikrofon | Aufnahme und Einsprechen | ab Werk aus |
| Kamera | Aufnahme | ab Werk aus |
| Maus und Trackpad (/dev/input) | Zeitpunkt der Klicks | nur während der Aufnahme |

Tastendrücke werden nicht mitgelesen: Virtuelle Tastaturen öffnet LiFlow nicht, bei allen anderen Geräten lässt ein Filter im Kernel nur Maustasten und Berührungen durch. Geprüft mit einem Kombigerät aus Maus und Tastatur. Fehlt der Zugriff auf die Maus, bietet LiFlow eine Regel nur für Maus und Trackpad an und fragt dafür nach dem Passwort.

## 4. Was gespeichert wird
- Aufnahmen und Projekte: Ordner „LiFlow“ unter Videos. Eingefügte Medien werden in das Projekt kopiert.
- Einstellungen: ~/.config/liflow.json. Zwischenspeicher: ~/.cache/liflow.
- Zugang zum Heimserver: GNOME-Schlüsselbund.
- Tastenkürzel in GNOME: ⇧⌃6 Start und Ende, ⇧⌃7 Pause, ⇧⌃8 Marke.
- „./install.sh --weg“ entfernt App und Kürzel und bietet an, auch Einstellungen, Zwischenspeicher und Zugang zu löschen. Aufnahmen und die Mausregel bleiben.

## 5. Bestandteile
- Aus Ubuntu: Python 3, GTK 4, libadwaita, GStreamer, PipeWire, ffmpeg, Cairo, Pango, libsecret. Das Programm selbst lädt keine Bestandteile nach.
- Eigenes Hilfsstück pw-zusatz.so für die Aufnahme, Quelltext in zusatz/. Es liegt nicht fertig bei, install.sh baut es. SHA-256 auf Ubuntu 26.04: 332ee7dd4b96d236a25f6c40e514296e69e020faa48cdb847fea6b14f06d1122
- Suche nach Trackern und KI-Bibliotheken im Quelltext: kein Fund.
- Lizenz: GPL 3.

## 6. Gegen den Wertekompass
| Punkt | Ergebnis |
|---|---|
| Privatsphäre | ✔ Aufnahmen bleiben auf dem Rechner, keine Tastendrücke, Netz nur nach Zustimmung oder über den eigenen Server |
| Kontrolle | ✔ Ton, Kamera, Mikrofon und Mediensuche abschaltbar |
| Einfachheit | ✔ ein roter Knopf zum Aufnehmen, danach öffnet sich das Schnittfenster |
| Kostenlos für immer | ✔ GPL 3, keine Käufe |

## 7. Was nicht geprüft ist
- Getestet wurde nur auf einem Rechner mit Ubuntu 26.04 und Intel-Grafik. Andere Rechner, andere Grafikkarten und ein frisch installiertes Ubuntu sind ungeprüft.
- Die Klickanzeige auf anderen Rechnern und die Regel für Maus und Trackpad sind dort ebenfalls ungeprüft.
- Die Netzmessung mit strace lief ohne Mediensuche, kurz vor der Fassung 1.0. Die Mediensuche wurde getrennt geprüft: ohne Zustimmung keine Anfrage.
- Englisch und Französisch hat noch niemand mit dieser Muttersprache gegengelesen.
