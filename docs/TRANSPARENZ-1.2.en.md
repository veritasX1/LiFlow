# LiFlow 1.2 – Transparency report

[Deutsch](TRANSPARENZ-1.2.md) · **English** · [Français](TRANSPARENZ-1.2.fr.md)

> As of 25 December 2026. Written for 1.0 by Michelle (tester in the project, an AI), extended for 1.2 by Claude (developer in the project, an AI). The measurements in section 2 were taken on the last builds before 1.0. The German version is authoritative.

## 1. In short
- LiFlow needs no internet. Only the search for free media uses the internet, either through your own home server or directly at the archives. It can be switched off. LiFlow contacts media servers of your own only if you enter them.
- No account, no advertising, no purchases, no tracking of user behaviour, no AI.
- Recordings and projects stay on the computer.

## 2. Network connections
- The source code has only three places for this: liflow/frei.py (home server), liflow/quellen.py (direct route) and liflow/medienserver.py (your own media server).
- **Direct, without a home server (default):** The search goes to all sources that are switched on at the same time: Openverse, Wikimedia Commons, PeerTube, NASA, Art Institute of Chicago, Cleveland Museum of Art, Incompetech (only the music list, without the search term) and Internet Archive; sepiasearch.org searches the PeerTube videos. Each can be switched off individually in the settings. They see the internet address and the search term. When you insert a PeerTube video, LiFlow also contacts its server. When previews and files are loaded, the sites hosting them also see the internet address, for example Flickr, Jamendo or Freesound. LiFlow only calls itself “FreeMediaSearch” there and sends no identifier of the user. If a PeerTube server refuses the download, LiFlow remembers this on the computer for one week. If “Show Sensitive Content” is switched on (off by default), the request to Openverse also contains `mature=true` and the one to PeerTube `nsfw=both`; the home server passes this switch on.
- **Through the home server:** The archives only see the server. It asks the same sources, plus Pexels, Pixabay, ccMixter and Freesound if it is set up for them; all of them can be switched off individually there too. For PeerTube, it already asks the individual servers hosting the videos found while searching (up to 40 videos per search, each at most once a week) whether they can be downloaded; they see its internet address and the video, not the search term. If PeerTube is switched off, this does not happen. The server’s certificate is pinned when pairing and checked each time before the access token is sent. If the server fails, LiFlow does not search directly instead.
- **Your own media server (Emby, Jellyfin, Immich; none entered by default):** LiFlow connects only to the address entered, unencrypted only within your own network. It reads libraries, result lists (at most 30 per request), previews and the chosen excerpt of the original file, has nothing converted, reports no playback and changes nothing; signing in and out starts and ends a session there with the device name “Linux” and a random device number. The password is only used to sign in and is not saved. If only this server is chosen as the source, the search term does not go to the internet; with “All” it also goes to the free sources. ffmpeg reads the file through a random address on your own computer (127.0.0.1) that exists only during that time, so that the access token never appears in a command line.
- **Immich in particular:** The API key only needs read permissions (asset.read, asset.view, asset.download, optionally album.read and person.read). LiFlow never shows items from the locked folder or the trash, and archived ones only under “Archive”. Location, device and other metadata do not get into the project when inserting; this also applies to your own files.
- On the direct route, LiFlow asks once before the first search. Opening “Media”, switching the type and cancelling send nothing (checked on 24 December 2026).
- During installation, install.sh fetches two packages with header files from the Ubuntu archive if needed.
- Measured with strace on 24 December 2026, with no server entered:

| Procedure | Attempts to reach the network | Local connections |
|---|---|---|
| Recording with camera, microphone and two pauses, then the editing window | 0 | 28 (desktop, sound, PipeWire) |
| Inserting a video, export as MP4, GIF, audio and image | 0 | 5 (desktop) |
| Cross-check with a test program | 1, detected | – |

## 3. Access
| Access | Purpose | When |
|---|---|---|
| Screen, windows | recording through GNOME | only after a recording is started |
| Computer audio | recording | on by default, can be switched off |
| Microphone | recording and voice-over | off by default |
| Camera | recording | off by default |
| Mouse and trackpad (/dev/input) | time of the clicks | only while recording |

Keystrokes are not read: LiFlow does not open virtual keyboards, and for all other devices a filter in the kernel lets only mouse buttons and touches through. Checked with a combined mouse and keyboard device. If access to the mouse is missing, LiFlow offers a rule for mouse and trackpad only and asks for the password to set it up.

## 4. What is stored
- Recordings and projects: folder “LiFlow” under Videos. Inserted media are copied into the project.
- While recording, LiFlow writes the file aufnahme.mkv. Afterwards it is turned into aufnahme.mp4 on the computer without loss, and the first file is deleted; for a short time this needs twice the space. If the recording is interrupted, aufnahme.mkv remains and LiFlow completes it the next time it is opened (from 1.2.1).
- Settings: ~/.config/liflow.json. Cache: ~/.cache/liflow.
- Access to the home server and to media servers: GNOME keyring. The settings contain only the name, address and user name of the media server.
- Previews from the media server: ~/.cache/liflow/medienserver, deleted after one day or when the server is removed. The project contains the title and the name of the server, not its address.
- Keyboard shortcuts in GNOME: ⇧⌃6 start and stop, ⇧⌃7 pause, ⇧⌃8 marker.
- “./install.sh --weg” removes the app and the shortcuts and offers to delete settings, cache and access too. Recordings and the mouse rule remain.

## 5. Components
- From Ubuntu: Python 3, GTK 4, libadwaita, GStreamer, PipeWire, ffmpeg, Cairo, Pango, libsecret. The program itself does not download any components.
- Its own helper pw-zusatz.so for recording, source code in zusatz/. It is not included ready-made; install.sh builds it. SHA-256 on Ubuntu 26.04: 332ee7dd4b96d236a25f6c40e514296e69e020faa48cdb847fea6b14f06d1122
- Search for trackers and AI libraries in the source code: nothing found.
- Licence: GPL 3.

## 6. Measured against our values
| Point | Result |
|---|---|
| Privacy | ✔ recordings stay on the computer, no keystrokes, network only after consent or through your own server |
| Control | ✔ sound, camera, microphone and media search can be switched off |
| Simplicity | ✔ one red button to record, then the editing window opens |
| Free forever | ✔ GPL 3, no purchases |

## 7. What has not been checked
- Tested on only one computer with Ubuntu 26.04 and Intel graphics. Other computers, other graphics cards and a freshly installed Ubuntu are untested.
- The click display on other computers and the rule for mouse and trackpad are also untested there.
- The network measurement with strace ran without the media search, shortly before version 1.0. The media search was checked separately: no request without consent.
- Emby 4.9.3.0 and Jellyfin 12.4.0 were tested on real test servers (signing in, search, music, film excerpt). Immich has so far only been tested against a simulated server; on a real Immich 3.2.2, only that LiFlow recognises it and that wrong credentials are rejected. HDR was only tested with artificial test images.
- The switch “Show Sensitive Content” has not been tested live with Openverse.
- No native speaker has proofread the English and French yet.
