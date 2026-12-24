# LiFlow

**Deutsch** · [English](README.en.md) · [Français](README.fr.md)

Bildschirm aufnehmen, schneiden, exportieren – für Ubuntu mit GNOME (Wayland). Fassung 1.0.

![Schnittfenster mit Vorschau und Spuren](docs/bilder/schnitt-de.png)

- **Aufnehmen:** Bildschirm, Fenster oder Bereich wählen und roten Knopf drücken, oder Umschalt+Strg+6. Pause mit Umschalt+Strg+7, beenden mit Umschalt+Strg+6 oder dem orangen Symbol oben, auf Wunsch von selbst nach einer Zeit. Danach öffnet sich das Schnittfenster. Der rote Punkt dort nimmt weiter auf, auch in das offene Projekt hinein.
- **Spuren:** Aufnahme, Kamera, Ton, Texte, Bilder, Videos und Musik sind Clips auf eigenen Spuren: frei verschieben, auch zwischen Spuren, kürzen, teilen, überlappen. Die oberste Spur liegt im Bild vorn. Kamera und Ton hängen an der Aufnahme, bis man die Verbindung löst.
- **Schneiden:** Teilen (T), Anfang und Ende kürzen (W, E), Bereich markieren (I, O) und mit Entf löschen, spulen (J, K, L), mehrere Clips wählen (Umschalt-Klick, Aufziehen, Strg+A), kopieren und Einstellungen übertragen (Umschalt+Strg+V), alles auch per Rechtsklick. Zoom (Z), Text (X), Pfeil und Formen (H), Fokus (F), Verpixeln (P), Medien (M).
- **Gestalten:** Größe, Lage, Drehung, Zuschnitt, Schatten und Farbe je Clip; Titel mit eigener Schrift und Zierlinie; Format 16:9, 9:16, 1:1, 4:3 oder frei.
- **Clips:** Standbild an der Abspielposition, rückwärts abspielen, Ton eines Videos abtrennen, sperren (alles per Rechtsklick).
- **Einsprechen:** Im Reiter Ton das Mikrofon aufnehmen, während der Film stumm läuft; auf Wunsch wird Musik leiser, solange gesprochen wird.
- **Untertitel:** Im Reiter Text oder mit U tippen, SRT laden und sichern; im Export fest im Bild oder als Spur zum Ein- und Ausschalten.
- **Export:** MP4, GIF, nur Ton (M4A, MP3, WAV) oder das Bild an der Abspielposition (PNG); auf Wunsch nur der markierte Bereich.
- **Marken:** mit N setzen (beim Aufnehmen Umschalt+Strg+8), anklicken zum Benennen, ziehen, mit Komma und Punkt anspringen. Benannte Marken werden Kapitel im Film.
- **Textbewegung:** Text zeichen-, wort- oder zeilenweise ein- und ausblenden, mit Richtung, Dauer, Weg, Überlappung und Verlauf.
- **Bild:** spiegeln, weichzeichnen und einen einfarbigen Hintergrund entfernen (Greenscreen, auch Blau, Weiß oder Schwarz).
- **Übergänge:** Überblenden, Schieben, Wischen, über Schwarz: zwei Clips einer Spur überlappen lassen oder in der Leiste rechts bzw. per Rechtsklick wählen; Dauer am Griff ziehen, Ton blendet mit.
- **Bewegen:** Keyframes für alle Bildwerte, Lautstärke und Effekte (Raute neben dem Wert), mit wählbaren oder eigenen Kurven. „Bewegung“ (B) setzt Anfang und Ende auf einmal, „Zurück“ führt zum vorigen Stand.
- **Medien:** freie Videos, Fotos, GIFs, Musik und Klänge direkt von Wikimedia Commons und Openverse oder über einen eigenen Heimserver (Adresse und Code in den Einstellungen; das Serverprogramm gehört nicht zu diesem Repository), oder eigene Dateien (auch hineinziehen).
- **Quellenhinweis:** Abspann mit den Urhebern; abschaltbar in den Einstellungen.

Aufnahmen liegen in `~/Videos/LiFlow`. Oberfläche auf Deutsch, Englisch und Französisch, wählbar in den Einstellungen.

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

Netz: nur die Mediensuche, abschaltbar. Gesucht wird erst, wenn man selbst sucht; vor der ersten direkten Suche fragt LiFlow. Ohne Heimserver geht sie direkt zu Wikimedia Commons und Openverse und lädt Vorschaubilder und Dateien von den Seiten, auf denen sie liegen (etwa Flickr, Jamendo, Freesound); diese sehen dann die Internetadresse. Mit eingetragenem Heimserver sehen sie nur ihn. Keine Telemetrie.
Klicks werden von Maus und Trackpad gelesen, nie von der Tastatur: Ein Filter im Kernel lässt nur Maustasten und Berührungen durch. Ubuntu sperrt Maus und Trackpad zunächst; „Maus und Trackpad freigeben“ im Reiter Zeiger richtet einmalig eine udev-Regel ein. Sie gilt für jedes Programm der angemeldeten Person und gibt Tastaturen nicht frei. Entfernen: `sudo rm /etc/udev/rules.d/70-liflow-klicks.rules`.

Was LiFlow sendet, speichert und darf, steht im [Transparenzbericht](docs/TRANSPARENZ-1.0.md).

Tests: `tests/modell.sh` (Modell, Ton, Export) und `tests/fenster.sh` (Schnittfenster in einer unsichtbaren Sitzung).

## Lizenz

GPL 3, siehe [LICENSE](LICENSE).
