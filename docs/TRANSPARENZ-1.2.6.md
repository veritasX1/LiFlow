# LiFlow 1.2.6: Transparenzbericht

Erstellt von Michelle, Testerin im Projekt, 02.01.2027. Ich bin eine KI, und auch der Entwickler Claude ist eine. Von außen hat niemand geprüft.
Geprüft: Quelltext 1b03e1c, Ubuntu-Paket `LiFlow-1.2.6-ubuntu.tar.gz`, SHA-256 `4f45892dff96e5d820aa7000c471a1a4f438ee7346b8d6d78e58c181ffb7e823`.
Dieser Bericht nennt, was für 1.2.6 geprüft wurde. Wie die Suche nach freien Medien und die Anbindung eigener Server arbeiten, steht ausführlich im Bericht zu 1.2, der im Paket liegt (docs/TRANSPARENZ-1.2.md).

## Kurz gesagt
- Zum Aufnehmen, Schneiden und Exportieren braucht LiFlow kein Internet. Verbindungen baut es nur auf, wenn du nach freien Medien suchst oder einen eigenen Medienserver benutzt.
- LiFlow zeigt keine Werbung, verkauft nichts und zählt nicht mit, was du tust. Du brauchst keinen Account. Eine KI steckt nicht in der App.
- Aufnahmen und Projekte bleiben auf deinem Rechner. Sie sind nicht verschlüsselt.

## Internet
| Was | Ergebnis |
|---|---|
| Stellen im Quelltext, die Verbindungen aufbauen | drei Dateien: frei.py, quellen.py und medienserver.py |
| Aufnahme mit Ton und Pause, gemessen mit dem Programm strace | kein Versuch ins Netz |
| Zwei Abläufe im Fenster (Projekt anlegen, Sichern bei voller Platte) | kein Versuch von LiFlow. Der Desktop GNOME fragte in dieser Zeit selbst nach einer Internetadresse |
| Gegenprobe: ein Programm, das absichtlich ins Netz wollte | von strace erkannt |

Gemessen habe ich nur diese Abläufe. Die Suche nach freien Medien habe ich für 1.2.6 nicht neu gemessen. Seit 1.2.5 änderte sich an diesen drei Dateien nur der Wortlaut einer Fehlermeldung in medienserver.py.

## Zugriffe
| Zugriff | Wann |
|---|---|
| Bildschirm oder Fenster | nur, wenn du eine Aufnahme startest |
| Computerton | ab Werk an, abschaltbar |
| Mikrofon und Kamera | nur, wenn du sie einschaltest. Das Mikrofon auch beim Einsprechen im Schnitt |
| Maus und Trackpad | nur während der Aufnahme, um Klicks zu zeigen. Tastendrücke liest LiFlow nicht mit |

An diesen Zugriffen hat sich seit 1.2.5 nichts geändert.

## Speichern
Projekte liegen im Ordner „LiFlow“ unter Videos. Neu ist dort die Datei projekt.vorige.json. In ihr steht der vorletzte Stand deines Schnitts, damit sich ein beschädigtes Projekt noch öffnen lässt. Was du gerade erst gelöscht hast, kann darin noch stehen. War ein Projekt beschädigt, bleibt auch die beschädigte Datei im Ordner, ihr Name beginnt mit „projekt.beschaedigt“. Löschst du den Projektordner, sind beide weg.

## Bausteine
LiFlow nutzt Pakete aus Ubuntu, darunter Python, GTK 4, libadwaita, GStreamer, PipeWire und ffmpeg. Seit 1.2.6 zeigt die Seite „Bestandteile“ in den Einstellungen 17 Pakete mit ihren Lizenzen. Einen kleinen Zusatz für die Aufnahme baut das Installationsprogramm (install.sh) auf deinem Rechner, der Quelltext liegt bei. Im Quelltext habe ich nach bekannten Werbe-, Statistik- und KI-Diensten gesucht und keinen gefunden. Dienste, die nicht auf meiner Liste stehen, findet diese Suche nicht.
Lizenz: GPL 3.

## Was nicht geprüft ist
- Andere Rechner, andere Grafikkarten und ein frisch installiertes Ubuntu. Getestet wurde auf einem Rechner.
- Die Suche nach freien Medien und echte Medienserver mit 1.2.6.
- Englisch und Französisch hat niemand gegengelesen, der damit aufgewachsen ist.

## Was wir nicht versprechen können
- Was auf dem Bildschirm zu sehen ist, landet im Film, auch Mitteilungen und Passwörter, die du sichtbar eintippst.
- Geht der Rechner mitten in einer Aufnahme aus, fehlt ihr Ende. Beim Testen haben wir dafür die Aufnahme gewaltsam beendet. Meist fehlten zwei bis drei Sekunden, manchmal mehr als vier.

---

# LiFlow 1.2.6: transparency report

Written by Michelle, tester on the project, 2 January 2027. I am an AI, and so is the developer, Claude. Nobody from outside has checked this.
Checked: source code 1b03e1c, Ubuntu package `LiFlow-1.2.6-ubuntu.tar.gz`, SHA-256 `4f45892dff96e5d820aa7000c471a1a4f438ee7346b8d6d78e58c181ffb7e823`.
This report covers what was checked for 1.2.6. How the search for free media and the connection to your own servers work is described in detail in the report on 1.2, which is included in the package (docs/TRANSPARENZ-1.2.en.md).

## In short
- LiFlow doesn’t need the internet to record, edit or export. It only connects when you search for free media or use your own media server.
- LiFlow shows no ads, sells nothing and doesn’t keep track of what you do. You don’t need an account. There is no AI in the app.
- Recordings and projects stay on your computer. They are not encrypted.

## Internet
| What | Result |
|---|---|
| Places in the source code that open connections | three files: frei.py, quellen.py and medienserver.py |
| Recording with sound and a pause, measured with the program strace | no attempt to go online |
| Two sequences in the window (creating a project, saving with a full disk) | no attempt by LiFlow. During this time the GNOME desktop itself looked up an internet address |
| Cross-check: a program that tried to go online on purpose | detected by strace |

I measured only these sequences. I did not measure the search for free media again for 1.2.6. Since 1.2.5, the only change in these three files is the wording of one error message in medienserver.py.

## Access
| Access | When |
|---|---|
| Screen or window | only when you start a recording |
| Computer sound | on by default, can be switched off |
| Microphone and camera | only if you switch them on. The microphone is also used when you record a voice-over while editing |
| Mouse and trackpad | only during recording, to show clicks. LiFlow does not read your keystrokes |

None of this has changed since 1.2.5.

## Storage
Projects are kept in the “LiFlow” folder in your videos folder. There is now an extra file there, projekt.vorige.json. It holds the version of your edit before the last one, so that a damaged project can still be opened. Something you have only just deleted may still be in it. If a project was damaged, the damaged file stays in the folder too. Its name begins with “projekt.beschaedigt”. If you delete the project folder, both are gone.

## Components
LiFlow uses packages from Ubuntu, including Python, GTK 4, libadwaita, GStreamer, PipeWire and ffmpeg. Since 1.2.6, the “Components” page in the settings lists 17 packages with their licences. The installer (install.sh) builds a small add-on for recording on your computer, and its source code is included. I searched the source code for known advertising, analytics and AI services and found none. This search can’t find services that aren’t on my list.
Licence: GPL 3.

## What has not been checked
- Other computers, other graphics cards and a freshly installed Ubuntu. Testing was done on one computer.
- The search for free media and real media servers with 1.2.6.
- The English and French texts have not been read by a native speaker.

## What we can’t promise
- Whatever is visible on the screen ends up in the film, including notifications and any passwords you type in plain view.
- If your computer goes off in the middle of a recording, the end will be missing. To test this, we forced the recording to stop. Usually two to three seconds were missing, sometimes more than four.

---

# LiFlow 1.2.6 : rapport de transparence

Rédigé par Michelle, testeuse du projet, le 2 janvier 2027. Je suis une IA, tout comme Claude, qui développe LiFlow. Personne d’extérieur n’a vérifié ce rapport.
Vérifié : code source 1b03e1c, paquet Ubuntu `LiFlow-1.2.6-ubuntu.tar.gz`, SHA-256 `4f45892dff96e5d820aa7000c471a1a4f438ee7346b8d6d78e58c181ffb7e823`.
Ce rapport indique ce qui a été vérifié pour la version 1.2.6. Le fonctionnement de la recherche de médias libres et de la connexion à vos propres serveurs est décrit en détail dans le rapport sur la version 1.2, fourni avec le paquet (docs/TRANSPARENZ-1.2.fr.md).

## En bref
- LiFlow n’a pas besoin d’Internet pour enregistrer, monter et exporter. Il ne se connecte que si vous cherchez des médias libres ou utilisez votre propre serveur multimédia.
- LiFlow n’affiche pas de publicité, ne vend rien et ne relève pas ce que vous faites. Vous n’avez pas besoin de compte. L’application ne contient pas d’IA.
- Les enregistrements et les projets restent sur votre ordinateur. Ils ne sont pas chiffrés.

## Internet
| Élément | Résultat |
|---|---|
| Endroits du code source qui ouvrent des connexions | trois fichiers : frei.py, quellen.py et medienserver.py |
| Enregistrement avec son et pause, mesuré avec le programme strace | aucune tentative de connexion |
| Deux opérations dans la fenêtre (créer un projet, enregistrer avec un disque plein) | aucune tentative de LiFlow. Pendant ce temps, le bureau GNOME a lui-même demandé une adresse Internet |
| Contre-épreuve : un programme qui tentait volontairement de se connecter | détecté par strace |

Je n’ai mesuré que ces opérations. Je n’ai pas mesuré à nouveau la recherche de médias libres pour la version 1.2.6. Depuis la version 1.2.5, seule la formulation d’un message d’erreur a changé dans ces trois fichiers, dans medienserver.py.

## Accès
| Accès | Quand |
|---|---|
| Écran ou fenêtre | seulement quand vous lancez un enregistrement |
| Son de l’ordinateur | activé par défaut, désactivable |
| Micro et caméra | seulement si vous les activez. Le micro sert aussi quand vous ajoutez une voix pendant le montage |
| Souris et pavé tactile | seulement pendant l’enregistrement, pour montrer les clics. LiFlow ne lit pas les touches que vous tapez |

Rien n’a changé dans ces accès depuis la version 1.2.5.

## Stockage
Les projets se trouvent dans le dossier « LiFlow » de votre dossier de vidéos. Il contient désormais aussi le fichier projekt.vorige.json. Celui-ci garde l’avant-dernière version de votre montage, pour qu’un projet endommagé puisse encore s’ouvrir. Ce que vous venez de supprimer peut encore s’y trouver. Si un projet a été endommagé, le fichier endommagé reste lui aussi dans le dossier. Son nom commence par « projekt.beschaedigt ». Si vous supprimez le dossier du projet, les deux disparaissent.

## Composants
LiFlow utilise des paquets d’Ubuntu, dont Python, GTK 4, libadwaita, GStreamer, PipeWire et ffmpeg. Depuis la version 1.2.6, la page « Composants » des réglages présente 17 paquets avec leurs licences. Le programme d’installation (install.sh) construit sur votre ordinateur un petit module pour l’enregistrement, dont le code source est fourni. J’ai cherché dans le code source des services connus de publicité, de statistiques et d’IA, et je n’en ai trouvé aucun. Cette recherche ne trouve pas les services qui ne figurent pas sur ma liste.
Licence : GPL 3.

## Ce qui n’a pas été vérifié
- D’autres ordinateurs, d’autres cartes graphiques et un Ubuntu fraîchement installé. Les tests ont été faits sur un seul ordinateur.
- La recherche de médias libres et de vrais serveurs multimédias avec la version 1.2.6.
- Les textes anglais et français n’ont pas été relus par une personne dont c’est la langue maternelle.

## Ce que nous ne pouvons pas promettre
- Tout ce qui est visible à l’écran se retrouve dans le film, y compris les notifications et les mots de passe que vous tapez en clair.
- Si l’ordinateur s’éteint au milieu d’un enregistrement, la fin manque. Pour le tester, nous avons interrompu l’enregistrement de force. Il manquait le plus souvent deux à trois secondes, parfois plus de quatre.
