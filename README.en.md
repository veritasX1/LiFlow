# LiFlow

[Deutsch](README.md) · **English** · [Français](README.fr.md)

Record the screen, edit, export – for Ubuntu with GNOME (Wayland). Version 1.0.

![Editor with preview and tracks](docs/bilder/schnitt-en.png)

- **Record:** choose a screen, window or area and press the red button, or Shift+Ctrl+6. Pause with Shift+Ctrl+7, stop with Shift+Ctrl+6 or the orange symbol at the top, or automatically after a set time. The editor then opens. Its red dot records more, also into the open project.
- **Tracks:** recording, camera, audio, text, images, videos and music are clips on their own tracks: move them freely, also between tracks, trim, split, overlap. The top track is in front. Camera and audio stay attached to the recording until you unlink them.
- **Edit:** split (T), trim start and end (W, E), mark a range (I, O) and remove it with Delete, shuttle (J, K, L), select several clips (Shift-click, drag, Ctrl+A), copy, and transfer settings (Shift+Ctrl+V); all of it by right click too. Zoom (Z), text (X), arrow and shapes (H), spotlight (F), pixelate (P), media (M).
- **Design:** size, position, rotation, crop, shadow and colour per clip; titles with their own font and accent line; formats 16:9, 9:16, 1:1, 4:3 or free.
- **Clips:** freeze frame at the playhead, play in reverse, detach a video's audio, lock (all by right click).
- **Voice-over:** record the microphone in the audio tab while the film plays silently; music can be lowered while you speak.
- **Subtitles:** type them in the text tab or with U, load and save SRT; exported burned in or as a track that can be switched on and off.
- **Export:** MP4, GIF, audio only (M4A, MP3, WAV) or the frame at the playhead (PNG); optionally only the marked range.
- **Markers:** set with N (Shift+Ctrl+8 while recording), click to name, drag, jump with comma and period. Named markers become chapters in the film.
- **Text motion:** text appears and disappears by character, word or line, with direction, duration, distance, overlap and easing.
- **Image:** flip, blur, and remove a plain background (green screen; also blue, white or black).
- **Transitions:** cross-fade, push, wipe, through black: overlap two clips on a track, or choose one in the sidebar or by right click; drag the handle to change the duration, audio fades along.
- **Motion:** keyframes for all image values, volume and effects (diamond next to the value), with preset or custom curves. “Motion” (B) sets start and end at once, “Return” leads back to the previous state.
- **Media:** free videos, photos, GIFs, music and sounds directly from Wikimedia Commons and Openverse or through your own home server (address and code in the settings; the server program is not part of this repository), or your own files (drag and drop works too).
- **Credits:** closing credits naming the authors; can be switched off in the settings.

Recordings are stored in `LiFlow` inside your videos folder. The interface is available in German, English and French, selectable in the settings.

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

Network: only the media search, and it can be switched off. Nothing is searched until you search yourself; LiFlow asks before the first direct search. Without a home server it goes directly to Wikimedia Commons and Openverse and loads previews and files from the sites hosting them (such as Flickr, Jamendo, Freesound), which then see your IP address. With a home server they only see that server. No telemetry.

Clicks are read from mouse and trackpad, never from the keyboard: a filter in the kernel lets only mouse buttons and touches through. Ubuntu blocks mouse and trackpad at first; “Allow mouse and trackpad…” in the pointer tab sets up a udev rule once. It applies to every program of the logged-in person and does not open up keyboards. Remove: `sudo rm /etc/udev/rules.d/70-liflow-klicks.rules`.

What LiFlow sends, stores and accesses is described in the [transparency report](docs/TRANSPARENZ-1.0.md) (in German).

Tests: `tests/modell.sh` (model, audio, export) and `tests/fenster.sh` (editor in an invisible session). Code and comments are in German.

## Licence

GPL 3, see [LICENSE](LICENSE).
