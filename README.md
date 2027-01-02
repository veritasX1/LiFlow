# LiFlow

**Deutsch** · [English](README.en.md) · [Français](README.fr.md)

Bildschirm aufnehmen, schneiden, exportieren – für Ubuntu mit GNOME (Wayland). Fassung 1.2.6.

![Schnittfenster mit Vorschau und Spuren](docs/bilder/schnitt-de.png)

- **Aufnehmen:** Bildschirm, Fenster oder Bereich wählen und roten Knopf drücken, oder Umschalt+Strg+6. Pause mit Umschalt+Strg+7, beenden mit Umschalt+Strg+6 oder dem orangen Symbol oben, auf Wunsch von selbst nach einer Zeit. Danach öffnet sich das Schnittfenster. Der rote Knopf neben „Abspielen“ dort nimmt weiter auf, auch in das offene Projekt hinein.
- **Neues Projekt:** Strg+N, der Knopf „Neues Projekt“ oder ein Rechtsklick aufs Dock-Symbol öffnet sofort ein leeres Projekt (1920 × 1080, 60 Bilder/s). Das erste Video oder die erste Aufnahme darin gibt das Format vor. Bleibt es unberührt, verschwindet es beim Schließen wieder. Umschalt+Strg+R nimmt weiter auf.
- **Sichern und Öffnen:** LiFlow sichert jede Änderung von selbst. Strg+S sichert sofort und fragt beim ersten Mal nach Name und Ort, Umschalt+Strg+S legt eine vollständige Kopie samt Medien an, Strg+O öffnet ein Projekt. Dazu im Menü oben: letzte Projekte und der Projektordner.
- **Spuren:** Bildschirmaufnahme, Kamera, Audio, Texte, Bilder, Videos und Musik sind Clips auf eigenen Spuren: frei verschieben, auch zwischen Spuren, kürzen, teilen, überlappen. Die oberste Spur liegt im Bild vorn. Kamera und Audio hängen an der Aufnahme, bis man die Verbindung löst.
- **Schneiden:** Clip an Abspielposition teilen (T), vom Anfang oder Ende bis Abspielzeiger kürzen (W, E), Bereich auswählen (I, O) und mit Entf lückenlos entfernen oder mit Umschalt+Entf löschen, sodass die Lücke bleibt, spulen (J, K, L), mehrere Clips auswählen (Umschalt-Klick, Aufziehen, Strg+A), kopieren und Eigenschaften einsetzen (Umschalt+Strg+V), alles auch per Rechtsklick. Zoom (Z), Textfeld (X), Pfeil und Formen (H), Callout (F), Verpixeln (P), Medien (M).
- **Gestalten:** Größe, Lage, Drehung, Beschnitt, Schlagschatten und Farbe je Clip; Titel mit eigener Schrift und Zierlinie; Arbeitsbereich 16:9, 9:16, 1:1, 4:3 oder benutzerdefiniert.
- **Clips:** Standbild am Abspielzeiger hinzufügen, rückwärts wiedergeben, Audio eines Videos trennen, sperren (alles per Rechtsklick).
- **Kommentar:** Im Reiter Audio das Mikrofon aufnehmen, während der Film stumm läuft; mit Ducking wird Musik leiser, solange gesprochen wird.
- **Untertitel:** Im Reiter Text oder mit U tippen, aus SRT importieren und nach SRT exportieren; im Film eingebrannt oder als Untertitelspur.
- **Export:** MP4, GIF, nur Audio (M4A, MP3, WAV) oder das Einzelbild am Abspielzeiger (PNG); auf Wunsch nur der ausgewählte Bereich.
- **Marker:** mit N hinzufügen (beim Aufnehmen Umschalt+Strg+8), anklicken zum Benennen, ziehen, mit Komma und Punkt anspringen. Benannte Marker werden Kapitel im Film.
- **Textanimation:** Animation am Anfang und am Ende, zeichen-, wort- oder zeilenweise, mit Richtung, Dauer, Abstand, Überlappung und Kurventyp.
- **Bild:** spiegeln, weichzeichnen und einen einfarbigen Hintergrund entfernen (Chromakey: Grün, Blau, Weiß oder Schwarz).
- **Übergänge:** Kreuzüberblendung, Schieben, Wischen, über Schwarz: zwei Clips einer Spur überlappen lassen oder in der Leiste rechts bzw. per Rechtsklick wählen; Dauer am Griff ziehen, Audio blendet mit.
- **Video-Aktionen:** Keyframes für alle Bildwerte, Lautstärke und Effekte (Raute neben dem Wert); jeder Keyframe hält alle Werte fest, mit wählbarem oder benutzerdefiniertem Kurventyp. „Video-Aktion“ (B) setzt Anfang und Ende auf einmal, „SnapBack-Aktion“ führt zum vorigen Stand.
- **Medien:** freie Videos, Fotos, GIFs, Musik und Klänge direkt von Openverse, Wikimedia Commons, PeerTube, NASA, Art Institute of Chicago, Cleveland Museum of Art, Incompetech und Internet Archive (einzeln abschaltbar) oder über einen eigenen Heimserver (Adresse und Code in den Einstellungen; das Serverprogramm gehört nicht zu diesem Repository), oder eigene Dateien (auch hineinziehen).
- **Eigener Medienserver:** Filme, Folgen, Heimvideos, Fotos und Musik von Emby, Jellyfin oder Immich durchsuchen und einsetzen (Einstellungen → Medienserver). Aus Filmen und Musik holt LiFlow nur den gewählten Ausschnitt.
- **Quellenhinweis:** Abspann mit den Urhebern; abschaltbar in den Einstellungen.

Aufnahmen liegen in `~/Videos/LiFlow`. Endet eine Aufnahme durch Absturz, Stromausfall oder vollen Speicher, stellt LiFlow sie beim nächsten Öffnen wieder her. Oberfläche auf Deutsch, Englisch und Französisch, wählbar in den Einstellungen.

![Titel gestalten](docs/bilder/text-de.png)

<img src="docs/bilder/start-de.png" alt="Startfenster" width="320">

## Getestet

Nur auf einem Rechner: Ubuntu 26.04 mit Intel-Grafik. Andere Ubuntu-Fassungen (nötig ist mindestens 25.04), andere Grafikkarten und die Klickanzeige auf anderen Rechnern sind ungeprüft. Englisch und Französisch hat noch niemand mit dieser Muttersprache gegengelesen.

## Installieren

Ab Ubuntu 25.04 mit GNOME (Wayland). Einmal die Pakete, dann LiFlow selbst, ohne Root:

```
sudo apt install ffmpeg gcc libc6-dev python3-gi python3-gi-cairo python3-cairo gir1.2-gtk-4.0 gir1.2-adw-1 gir1.2-secret-1 gir1.2-gstreamer-1.0 gir1.2-gst-plugins-base-1.0 gstreamer1.0-pipewire gstreamer1.0-plugins-base gstreamer1.0-plugins-good gstreamer1.0-plugins-bad gstreamer1.0-libav
./install.sh
```

Das Skript nennt fehlende Pakete und baut den Aufnahme-Zusatz (`zusatz/pw-zusatz.c`) selbst. Fehlen dafür die Kopfdateien von PipeWire, holt es sie aus dem Ubuntu-Archiv in einen Zwischenordner. Entfernen: `./install.sh --weg` (Aufnahmen bleiben); auf Nachfrage oder mit `--weg --alles` auch Einstellungen, Zwischenspeicher und den Zugang im Schlüsselbund.

Netz: nur die Mediensuche, abschaltbar. Gesucht wird erst, wenn man selbst sucht; vor der ersten direkten Suche fragt LiFlow. Ohne Heimserver geht sie direkt zu den eingeschalteten Quellen (siehe Medien) und lädt Vorschaubilder und Dateien von den Seiten, auf denen sie liegen (etwa Flickr, Jamendo, Freesound oder der jeweilige PeerTube-Server); diese sehen dann die Internetadresse. Mit eingetragenem Heimserver sehen sie nur ihn. Ein eigener Medienserver wird nur gefragt, wenn man ihn einträgt. Keine Telemetrie.
Klicks werden von Maus und Trackpad gelesen, nie von der Tastatur: Ein Filter im Kernel lässt nur Maustasten und Berührungen durch. Ubuntu sperrt Maus und Trackpad zunächst; „Maus und Trackpad freigeben“ im Reiter Mauszeiger richtet einmalig eine udev-Regel ein. Sie gilt für jedes Programm der angemeldeten Person und gibt Tastaturen nicht frei. Entfernen: `sudo rm /etc/udev/rules.d/70-liflow-klicks.rules`.

Was LiFlow sendet, speichert und darf, steht im [Transparenzbericht](docs/TRANSPARENZ-1.2.md).

Tests: `tests/modell.sh` (Modell, Audio, Export) und `tests/fenster.sh` (Schnittfenster in einer unsichtbaren Sitzung).

## Lizenz

GPL 3, siehe [LICENSE](LICENSE).
