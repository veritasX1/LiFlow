# LiFlow

[Deutsch](README.md) · **English** · [Français](README.fr.md)

Record the screen, edit, export – for Ubuntu with GNOME (Wayland). Version 1.2.5.

![Editor with preview and tracks](docs/bilder/schnitt-en.png)

- **Record:** choose a screen, window or area and press the red button, or Shift+Ctrl+6. Pause with Shift+Ctrl+7, stop with Shift+Ctrl+6 or the orange symbol at the top, or automatically after a set time. The editor then opens. The red button next to Play records more, also into the open project.
- **New project:** Ctrl+N, the “New Project” button or a right click on the dock icon opens an empty project at once (1920 × 1080, 60 fps). The first video or recording in it sets the format. If left untouched, it disappears again when closed. Shift+Ctrl+R records more.
- **Saving and opening:** LiFlow saves every change by itself. Ctrl+S saves at once and asks for name and location the first time, Shift+Ctrl+S creates a complete copy including media, Ctrl+O opens a project. The menu at the top also has recent projects and the project folder.
- **Tracks:** screen recording, camera, audio, text, images, videos and music are clips on their own tracks: move them freely, also between tracks, trim, split, overlap. The top track is in front. Camera and audio stay attached to the recording until you unlink them.
- **Edit:** split clip at playhead (T), trim front or end to scrubber (W, E), select a range (I, O) and ripple delete it with Delete, or delete it with Shift+Delete and keep the gap, shuttle (J, K, L), select several clips (Shift-click, drag, Ctrl+A), copy, and paste properties (Shift+Ctrl+V); all of it by right click too. Zoom (Z), text box (X), arrow and shapes (H), callout (F), pixelate (P), media (M).
- **Design:** size, position, rotation, crop, drop shadow and color per clip; titles with their own font and accent line; canvas 16:9, 9:16, 1:1, 4:3 or custom.
- **Clips:** add a freeze frame at the scrubber, reverse a clip, detach a video's audio, lock (all by right click).
- **Narration:** record the microphone in the Audio tab while the film plays silently; ducking lowers the music while you speak.
- **Captions:** type them in the Text tab or with U, import from SRT and export to SRT; burned into the film or as a captions track.
- **Export:** MP4, GIF, audio only (M4A, MP3, WAV) or the frame at the scrubber (PNG); optionally only the selected range.
- **Markers:** add with N (Shift+Ctrl+8 while recording), click to name, drag, jump with comma and period. Named markers become chapters in the film.
- **Text animation:** build in and build out by character, word or line, with direction, duration, distance, overlap and curve type.
- **Image:** flip, blur, and remove a plain background (chroma key: green, blue, white or black).
- **Transitions:** cross dissolve, push, wipe, through black: overlap two clips on a track, or choose one in the sidebar or by right click; drag the handle to change the duration, audio fades along.
- **Video actions:** keyframes for all image values, volume and effects (diamond next to the value); every keyframe holds all values, with preset or custom curve types. “Video Action” (B) sets start and end at once, “Snapback Action” leads back to the previous state.
- **Media:** free videos, photos, GIFs, music and sounds directly from Openverse, Wikimedia Commons, PeerTube, NASA, Art Institute of Chicago, Cleveland Museum of Art, Incompetech and Internet Archive (each can be switched off) or through your own home server (address and code in the settings; the server program is not part of this repository), or your own files (drag and drop works too).
- **Your own media server:** search and insert films, episodes, home videos, photos and music from Emby, Jellyfin or Immich (Settings → Media servers). From films and music, LiFlow fetches only the chosen excerpt.
- **Credits:** closing credits naming the authors; can be switched off in the settings.

Recordings are stored in `LiFlow` inside your videos folder. If a recording ends because of a crash, power failure or full disk, LiFlow restores it the next time you open it. The interface is available in German, English and French, selectable in the settings.

![Designing a title](docs/bilder/text-en.png)

<img src="docs/bilder/start-en.png" alt="Start window" width="320">

## Tested

On one computer only: Ubuntu 26.04 with Intel graphics. Other Ubuntu versions (25.04 is the minimum), other graphics cards, and the click display on other computers are untested. The English and French texts have not yet been checked by native speakers.

## Install

Ubuntu 25.04 or newer with GNOME (Wayland). Install the packages once, then LiFlow itself, without root:

```
sudo apt install ffmpeg gcc libc6-dev python3-gi python3-gi-cairo python3-cairo gir1.2-gtk-4.0 gir1.2-adw-1 gir1.2-secret-1 gir1.2-gstreamer-1.0 gir1.2-gst-plugins-base-1.0 gstreamer1.0-pipewire gstreamer1.0-plugins-base gstreamer1.0-plugins-good gstreamer1.0-plugins-bad gstreamer1.0-libav
./install.sh
```

The script names missing packages and builds the recording add-on (`zusatz/pw-zusatz.c`) itself. If the PipeWire headers are missing, it fetches them from the Ubuntu archive into a temporary folder. Remove: `./install.sh --weg` (recordings are kept); when you confirm, or with `--weg --alles`, settings, cache and the access stored in the keyring are deleted as well.

## Privacy

Network: only the media search, and it can be switched off. Nothing is searched until you search yourself; LiFlow asks before the first direct search. Without a home server it goes directly to the sources that are switched on (see Media) and loads previews and files from the sites hosting them (such as Flickr, Jamendo, Freesound or the respective PeerTube server), which then see your IP address. With a home server they only see that server. Your own media server is only contacted if you add it. No telemetry.

Clicks are read from mouse and trackpad, never from the keyboard: a filter in the kernel lets only mouse buttons and touches through. Ubuntu blocks mouse and trackpad at first; “Allow Mouse and Trackpad…” in the Mouse Pointer tab sets up a udev rule once. It applies to every program of the logged-in person and does not open up keyboards. Remove: `sudo rm /etc/udev/rules.d/70-liflow-klicks.rules`.

What LiFlow sends, stores and accesses is described in the [transparency report](docs/TRANSPARENZ-1.2.en.md).

Tests: `tests/modell.sh` (model, audio, export) and `tests/fenster.sh` (editor in an invisible session). Code and comments are in German.

## Licence

GPL 3, see [LICENSE](LICENSE).
