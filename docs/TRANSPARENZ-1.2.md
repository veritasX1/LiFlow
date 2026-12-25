# LiFlow 1.2 – Transparenzbericht

**Deutsch** · [English](TRANSPARENZ-1.2.en.md) · [Français](TRANSPARENZ-1.2.fr.md)

> Stand 25.12.2026. Erstellt für 1.0 von Michelle (Testerin im Projekt, eine KI), für 1.2 ergänzt von Claude (Entwickler im Projekt, eine KI). Die Messungen in Abschnitt 2 stammen von den letzten Ständen vor 1.0.

## 1. Kurz gesagt
- LiFlow braucht kein Internet. Nur die Suche nach freien Medien nutzt das Internet, entweder über einen eigenen Heimserver oder direkt bei den Archiven. Sie lässt sich abschalten. Eigene Medienserver fragt LiFlow nur, wenn man sie einträgt.
- Kein Konto, keine Werbung, keine Käufe, keine Messung des Nutzerverhaltens, keine KI.
- Aufnahmen und Projekte bleiben auf dem Rechner.

## 2. Netzverbindungen
- Im Quelltext gibt es dafür nur drei Stellen: liflow/frei.py (Heimserver), liflow/quellen.py (direkter Weg) und liflow/medienserver.py (eigener Medienserver).
- **Direkt, ohne Heimserver (ab Werk):** Die Suche geht gleichzeitig an die eingeschalteten Quellen: Openverse, Wikimedia Commons, PeerTube, NASA, Art Institute of Chicago, Cleveland Museum of Art, Incompetech (nur die Musikliste, ohne Suchbegriff) und Internet Archive; PeerTube-Videos sucht sepiasearch.org. Jede ist in den Einstellungen einzeln abschaltbar. Sie sehen Internetadresse und Suchbegriff. Beim Einsetzen eines PeerTube-Videos fragt LiFlow auch dessen Server. Beim Laden von Vorschau und Datei sehen auch die Seiten, auf denen sie liegen, die Internetadresse, etwa Flickr, Jamendo oder Freesound. LiFlow nennt sich dort nur „FreeMediaSearch“ und sendet keine Kennung des Nutzers. Lehnt ein PeerTube-Server das Laden ab, merkt sich LiFlow das eine Woche lang auf dem Rechner. Ist „Sensible Inhalte anzeigen“ eingeschaltet (ab Werk aus), steht in der Anfrage an Openverse zusätzlich `mature=true` und in der an PeerTube `nsfw=both`; über den Heimserver reicht dieser den Schalter durch.
- **Über den Heimserver:** Die Archive sehen nur den Server. Er fragt dieselben Quellen, dazu Pexels, Pixabay, ccMixter und Freesound, soweit er dafür eingerichtet ist; auch dort sind alle einzeln abschaltbar. Bei PeerTube fragt er schon beim Suchen die einzelnen Server, auf denen die gefundenen Videos liegen (bis zu 40 Videos je Suche, jedes höchstens einmal in der Woche), ob sie sich laden lassen; sie sehen seine Internetadresse und das Video, nicht den Suchbegriff. Ist PeerTube abgeschaltet, unterbleibt das. Sein Zertifikat wird beim Koppeln angeheftet und vor jedem Senden des Zugangs geprüft. Fällt er aus, sucht LiFlow nicht ersatzweise direkt.
- **Eigener Medienserver (Emby, Jellyfin, Immich; ab Werk keiner eingetragen):** LiFlow verbindet sich nur mit der eingetragenen Adresse, unverschlüsselt nur im eigenen Netz. Es liest Bibliotheken, Trefferlisten (höchstens 30 je Anfrage), Vorschaubilder und den gewählten Ausschnitt der Originaldatei, lässt nichts umwandeln, meldet keine Wiedergabe und ändert nichts; beim An- und Abmelden entsteht und endet dort eine Sitzung mit dem Gerätenamen „Linux“ und einer zufälligen Gerätenummer. Das Passwort dient nur zum Anmelden und wird nicht gespeichert. Ist nur dieser Server als Quelle gewählt, geht der Suchbegriff nicht ins Internet; bei „Alle“ geht er zusätzlich an die freien Quellen. ffmpeg liest die Datei über eine zufällige Adresse auf dem eigenen Rechner (127.0.0.1), die nur währenddessen besteht, damit der Zugang in keiner Befehlszeile steht.
- **Immich im Besonderen:** Der API-Schlüssel braucht nur Leserechte (asset.read, asset.view, asset.download, wahlweise album.read und person.read). Aufnahmen aus dem gesperrten Ordner und dem Papierkorb zeigt LiFlow nie, archivierte nur unter „Archiv“. Ort, Gerät und andere Metadaten gelangen beim Einsetzen nicht ins Projekt; das gilt auch für eigene Dateien.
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
- Während der Aufnahme schreibt LiFlow die Datei aufnahme.mkv. Danach entsteht daraus auf dem Rechner verlustfrei aufnahme.mp4, und die erste Datei wird gelöscht; kurz ist also der doppelte Platz nötig. Bricht die Aufnahme ab, bleibt aufnahme.mkv liegen, und LiFlow stellt sie beim nächsten Öffnen fertig (ab 1.2.1).
- Einstellungen: ~/.config/liflow.json. Zwischenspeicher: ~/.cache/liflow.
- Zugang zum Heimserver und zu Medienservern: GNOME-Schlüsselbund. In den Einstellungen stehen nur Name, Adresse und Benutzername des Medienservers.
- Vorschaubilder vom Medienserver: ~/.cache/liflow/medienserver, nach einem Tag oder beim Entfernen des Servers gelöscht. Im Projekt stehen Titel und Name des Servers, nicht dessen Adresse.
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
- Emby 4.9.3.0 und Jellyfin 12.4.0 wurden an echten Testservern geprüft (Anmelden, Suche, Musik, Filmausschnitt). Immich wurde bisher nur gegen einen nachgebauten Server geprüft; an einem echten Immich 3.2.2 nur, dass LiFlow ihn erkennt und falsche Zugänge abgelehnt werden. HDR wurde nur mit künstlichen Testbildern geprüft.
- Der Schalter „Sensible Inhalte anzeigen“ wurde bei Openverse nicht live geprüft.
- Englisch und Französisch hat noch niemand mit dieser Muttersprache gegengelesen.
