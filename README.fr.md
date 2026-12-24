# LiFlow

[Deutsch](README.md) · [English](README.en.md) · **Français**

Enregistrer l’écran, monter, exporter – pour Ubuntu avec GNOME (Wayland). Version 1.0.

![Éditeur avec aperçu et pistes](docs/bilder/schnitt-fr.png)

- **Enregistrer :** choisissez un écran, une fenêtre ou une zone et appuyez sur le bouton rouge, ou sur Maj+Ctrl+6. Pause avec Maj+Ctrl+7, arrêt avec Maj+Ctrl+6 ou le symbole orange en haut, ou automatiquement après une durée choisie. L’éditeur s’ouvre ensuite. Son point rouge permet d’enregistrer encore, aussi dans le projet ouvert.
- **Pistes :** enregistrement, caméra, son, textes, images, vidéos et musique sont des clips sur leurs propres pistes : déplacez-les librement, même d’une piste à l’autre, raccourcissez, scindez, superposez. La piste du haut est au premier plan. La caméra et le son restent liés à l’enregistrement tant que vous ne les dissociez pas.
- **Monter :** scinder (T), raccourcir le début et la fin (W, E), marquer une plage (I, O) et la supprimer avec Suppr, naviguer (J, K, L), sélectionner plusieurs clips (Maj-clic, cadre, Ctrl+A), copier et transférer les réglages (Maj+Ctrl+V) ; tout aussi par clic droit. Zoom (Z), texte (X), flèche et formes (H), projecteur (F), pixeliser (P), médias (M).
- **Mettre en forme :** taille, position, rotation, recadrage, ombre et couleur par clip ; titres avec police et filet décoratif ; formats 16:9, 9:16, 1:1, 4:3 ou libre.
- **Clips :** arrêt sur image à la position de lecture, lecture inversée, détacher le son d’une vidéo, verrouiller (tout par clic droit).
- **Voix off :** enregistrez le micro dans l’onglet Son pendant que le film défile en silence ; la musique peut baisser pendant que vous parlez.
- **Sous-titres :** saisie dans l’onglet Texte ou avec U, import et export SRT ; incrustés dans l’image ou en piste activable.
- **Exporter :** MP4, GIF, son seul (M4A, MP3, WAV) ou l’image à la position de lecture (PNG) ; au choix, uniquement la plage marquée.
- **Repères :** à poser avec N (Maj+Ctrl+8 pendant l’enregistrement), cliquer pour nommer, faire glisser, naviguer avec la virgule et le point. Les repères nommés deviennent des chapitres.
- **Animation de texte :** apparition et disparition par caractère, mot ou ligne, avec direction, durée, distance, chevauchement et courbe.
- **Image :** miroir, flou et suppression d’un fond uni (fond vert, mais aussi bleu, blanc ou noir).
- **Transitions :** fondu enchaîné, poussée, balayage, passage au noir : superposez deux clips d’une piste, ou choisissez dans la barre latérale ou par clic droit ; tirez la poignée pour la durée, le son suit.
- **Mouvement :** images clés pour toutes les valeurs d’image, le volume et les effets (losange à côté de la valeur), avec des courbes prêtes ou personnelles. « Mouvement » (B) pose le début et la fin d’un coup, « Retour » ramène à l’état précédent.
- **Médias :** vidéos, photos, GIF, musiques et sons libres directement depuis Wikimedia Commons et Openverse ou par votre propre serveur (adresse et code dans les réglages ; le programme serveur ne fait pas partie de ce dépôt), ou vos propres fichiers (glisser-déposer possible).
- **Générique :** générique de fin citant les auteurs ; désactivable dans les réglages.

Les enregistrements se trouvent dans `LiFlow`, dans votre dossier Vidéos. L’interface existe en allemand, anglais et français, au choix dans les réglages.

![Mise en forme d’un titre](docs/bilder/text-fr.png)

<img src="docs/bilder/start-fr.png" alt="Fenêtre de départ" width="320">

## Testé

Sur un seul ordinateur : Ubuntu 26.04 avec une carte graphique Intel. Les autres versions d’Ubuntu (25.04 au minimum), les autres cartes graphiques et l’affichage des clics sur d’autres ordinateurs n’ont pas été vérifiés. Les textes anglais et français n’ont pas encore été relus par des locuteurs natifs.

## Installer

Ubuntu 25.04 ou plus récent avec GNOME (Wayland). Installez une fois les paquets, puis LiFlow, sans root :

```
sudo apt install ffmpeg gcc libc6-dev python3-gi python3-gi-cairo python3-cairo gir1.2-gtk-4.0 gir1.2-adw-1 gir1.2-secret-1 gir1.2-gstreamer-1.0 gir1.2-gst-plugins-base-1.0 gstreamer1.0-pipewire gstreamer1.0-plugins-base gstreamer1.0-plugins-good gstreamer1.0-plugins-bad gstreamer1.0-libav
./install.sh
```

Le script indique les paquets manquants et compile lui-même le module d’enregistrement (`zusatz/pw-zusatz.c`). Si les en-têtes de PipeWire manquent, il les récupère dans l’archive d’Ubuntu, dans un dossier temporaire. Supprimer : `./install.sh --weg` (les enregistrements sont conservés) ; après confirmation, ou avec `--weg --alles`, les réglages, le cache et l’accès enregistré dans le trousseau sont aussi supprimés.

## Vie privée

Réseau : uniquement la recherche de médias, désactivable. Rien n’est recherché avant que vous ne lanciez une recherche ; LiFlow demande avant la première recherche directe. Sans serveur personnel, elle s’adresse directement à Wikimedia Commons et Openverse et charge aperçus et fichiers depuis les sites qui les hébergent (par exemple Flickr, Jamendo, Freesound), qui voient alors votre adresse IP. Avec un serveur personnel, ils ne voient que lui. Aucune télémétrie.

Les clics sont lus depuis la souris et le pavé tactile, jamais depuis le clavier : un filtre dans le noyau ne laisse passer que les boutons de souris et les touchers. Ubuntu bloque d’abord l’accès ; « Autoriser la souris et le pavé tactile… » dans l’onglet Pointeur installe une fois une règle udev. Elle vaut pour tous les programmes de la personne connectée et n’ouvre pas les claviers. Supprimer : `sudo rm /etc/udev/rules.d/70-liflow-klicks.rules`.

Ce que LiFlow envoie, enregistre et utilise est décrit dans le [rapport de transparence](docs/TRANSPARENZ-1.0.md) (en allemand).

Tests : `tests/modell.sh` (modèle, son, export) et `tests/fenster.sh` (éditeur dans une session invisible). Le code et les commentaires sont en allemand.

## Licence

GPL 3, voir [LICENSE](LICENSE).
