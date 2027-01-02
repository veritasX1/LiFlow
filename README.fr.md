# LiFlow

[Deutsch](README.md) · [English](README.en.md) · **Français**

Enregistrer l’écran, monter, exporter – pour Ubuntu avec GNOME (Wayland). Version 1.2.6.

![Éditeur avec aperçu et pistes](docs/bilder/schnitt-fr.png)

- **Enregistrer :** choisissez un écran, une fenêtre ou une zone et appuyez sur le bouton rouge, ou sur Maj+Ctrl+6. Pause avec Maj+Ctrl+7, arrêt avec Maj+Ctrl+6 ou le symbole orange en haut, ou automatiquement après une durée choisie. L’éditeur s’ouvre ensuite. Le bouton rouge à côté de la lecture permet d’enregistrer encore, aussi dans le projet ouvert.
- **Nouveau projet :** Ctrl+N, le bouton « Nouveau projet » ou un clic droit sur l’icône du dock ouvre aussitôt un projet vide (1920 × 1080, 60 images/s). La première vidéo ou le premier enregistrement en fixe le format. S’il reste inutilisé, il disparaît à la fermeture. Maj+Ctrl+R enregistre encore.
- **Enregistrer et ouvrir :** LiFlow enregistre chaque modification tout seul. Ctrl+S enregistre aussitôt et demande la première fois le nom et l’emplacement, Maj+Ctrl+S crée une copie complète avec les médias, Ctrl+O ouvre un projet. Le menu en haut propose aussi les projets récents et le dossier du projet.
- **Pistes :** enregistrement d’écran, caméra, audio, textes, images, vidéos et musique sont des clips sur leurs propres pistes : déplacez-les librement, même d’une piste à l’autre, raccourcissez, divisez, superposez. La piste du haut est au premier plan. La caméra et l’audio restent liés à l’enregistrement tant que vous ne les dissociez pas.
- **Monter :** diviser le clip au niveau du défileur (T), supprimer le début ou la fin jusqu’au défileur (W, E), sélectionner une étendue (I, O) et la supprimer avec comblement (Suppr) ou en laissant l’intervalle (Maj+Suppr), naviguer (J, K, L), sélectionner plusieurs clips (Maj-clic, cadre, Ctrl+A), copier et coller les propriétés (Maj+Ctrl+V) ; tout aussi par clic droit. Zoom (Z), zone de texte (X), flèche et formes (H), mise en évidence (F), pixeliser (P), média (M).
- **Mettre en forme :** taille, position, rotation, recadrage, ombre portée et couleur par clip ; titres avec police et filet décoratif ; canevas 16:9, 9:16, 1:1, 4:3 ou personnalisé.
- **Clips :** arrêt sur image au niveau du défileur, inverser le clip, détacher l’audio d’une vidéo, verrouiller (tout par clic droit).
- **Narration :** enregistrez le micro dans l’onglet Audio pendant que le film défile en silence ; l’atténuation baisse la musique pendant que vous parlez.
- **Sous-titres :** saisie dans l’onglet Texte ou avec U, import et export SRT ; gravés dans l’image ou en piste de sous-titres.
- **Exporter :** MP4, GIF, audio uniquement (M4A, MP3, WAV) ou l’image au niveau du défileur (PNG) ; au choix, uniquement l’étendue sélectionnée.
- **Marqueurs :** à ajouter avec N (Maj+Ctrl+8 pendant l’enregistrement), cliquer pour nommer, faire glisser, naviguer avec la virgule et le point. Les marqueurs nommés deviennent des chapitres.
- **Animation de texte :** animation d’entrée et de sortie par caractère, mot ou ligne, avec direction, durée, distance, chevauchement et type de courbe.
- **Image :** miroir, flou et suppression d’un fond uni (incrustation : vert, bleu, blanc ou noir).
- **Transitions :** fondu enchaîné, poussée, balayage, passage au noir : superposez deux clips d’une piste, ou choisissez dans la barre latérale ou par clic droit ; tirez la poignée pour la durée, l’audio suit.
- **Actions vidéo :** images clés pour toutes les valeurs d’image, le volume et les effets (losange à côté de la valeur) ; chaque image clé retient toutes les valeurs, avec un type de courbe prédéfini ou personnalisé. « Action vidéo » (B) pose le début et la fin d’un coup, « Réinitialiser » ramène à l’état précédent.
- **Médias :** vidéos, photos, GIF, musiques et sons libres directement depuis Openverse, Wikimedia Commons, PeerTube, NASA, Art Institute of Chicago, Cleveland Museum of Art, Incompetech et Internet Archive (désactivables un par un) ou par votre propre serveur (adresse et code dans les réglages ; le programme serveur ne fait pas partie de ce dépôt), ou vos propres fichiers (glisser-déposer possible).
- **Votre serveur multimédia :** rechercher et insérer films, épisodes, vidéos personnelles, photos et musiques depuis Emby, Jellyfin ou Immich (Réglages → Serveurs multimédias). Pour les films et la musique, LiFlow ne récupère que l’extrait choisi.
- **Générique :** générique de fin citant les auteurs ; désactivable dans les réglages.

Les enregistrements se trouvent dans `LiFlow`, dans votre dossier Vidéos. Si un enregistrement s’arrête à cause d’un plantage, d’une coupure de courant ou d’un disque plein, LiFlow le restaure à la prochaine ouverture. L’interface existe en allemand, anglais et français, au choix dans les réglages.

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

Réseau : uniquement la recherche de médias, désactivable. Rien n’est recherché avant que vous ne lanciez une recherche ; LiFlow demande avant la première recherche directe. Sans serveur personnel, elle s’adresse directement aux sources activées (voir Médias) et charge aperçus et fichiers depuis les sites qui les hébergent (par exemple Flickr, Jamendo, Freesound ou le serveur PeerTube concerné), qui voient alors votre adresse IP. Avec un serveur personnel, ils ne voient que lui. Votre serveur multimédia n’est contacté que si vous l’ajoutez. Aucune télémétrie.

Les clics sont lus depuis la souris et le pavé tactile, jamais depuis le clavier : un filtre dans le noyau ne laisse passer que les boutons de souris et les touchers. Ubuntu bloque d’abord l’accès ; « Autoriser la souris et le pavé tactile… » dans l’onglet Pointeur de la souris installe une fois une règle udev. Elle vaut pour tous les programmes de la personne connectée et n’ouvre pas les claviers. Supprimer : `sudo rm /etc/udev/rules.d/70-liflow-klicks.rules`.

Ce que LiFlow envoie, enregistre et utilise est décrit dans le [rapport de transparence](docs/TRANSPARENZ-1.2.fr.md).

Tests : `tests/modell.sh` (modèle, audio, export) et `tests/fenster.sh` (éditeur dans une session invisible). Le code et les commentaires sont en allemand.

## Licence

GPL 3, voir [LICENSE](LICENSE).
