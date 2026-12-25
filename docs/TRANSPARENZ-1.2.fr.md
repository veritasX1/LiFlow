# LiFlow 1.2 – Rapport de transparence

[Deutsch](TRANSPARENZ-1.2.md) · [English](TRANSPARENZ-1.2.en.md) · **Français**

> État au 25 décembre 2026. Rédigé pour la 1.0 par Michelle (testeuse du projet, une IA), complété pour la 1.2 par Claude (développeur du projet, une IA). Les mesures de la section 2 proviennent des dernières versions avant la 1.0. La version allemande fait foi.

## 1. En bref
- LiFlow n’a pas besoin d’internet. Seule la recherche de médias libres utilise internet, soit par votre propre serveur personnel, soit directement auprès des archives. Elle peut être désactivée. LiFlow n’interroge vos serveurs multimédias que si vous les ajoutez.
- Pas de compte, pas de publicité, pas d’achats, pas de mesure du comportement, pas d’IA.
- Les enregistrements et les projets restent sur l’ordinateur.

## 2. Connexions réseau
- Le code source ne comporte que trois endroits pour cela : liflow/frei.py (serveur personnel), liflow/quellen.py (voie directe) et liflow/medienserver.py (votre serveur multimédia).
- **Directement, sans serveur personnel (par défaut) :** La recherche s’adresse en même temps à toutes les sources activées : Openverse, Wikimedia Commons, PeerTube, NASA, Art Institute of Chicago, Cleveland Museum of Art, Incompetech (seulement la liste des musiques, sans le terme recherché) et Internet Archive ; sepiasearch.org recherche les vidéos PeerTube. Chacune peut être désactivée séparément dans les réglages. Elles voient l’adresse internet et le terme recherché. Lors de l’insertion d’une vidéo PeerTube, LiFlow interroge aussi son serveur. Au chargement des aperçus et des fichiers, les sites qui les hébergent voient également l’adresse internet, par exemple Flickr, Jamendo ou Freesound. LiFlow s’y présente seulement comme « FreeMediaSearch » et n’envoie aucun identifiant de l’utilisateur. Si un serveur PeerTube refuse le téléchargement, LiFlow le retient pendant une semaine sur l’ordinateur. Si l’affichage des contenus sensibles est activé (désactivé par défaut), la requête à Openverse contient en plus `mature=true` et celle à PeerTube `nsfw=both` ; le serveur personnel transmet ce réglage.
- **Par le serveur personnel :** Les archives ne voient que le serveur. Il interroge les mêmes sources, ainsi que Pexels, Pixabay, ccMixter et Freesound s’il est configuré pour cela ; là aussi, toutes peuvent être désactivées séparément. Pour PeerTube, il demande dès la recherche aux différents serveurs hébergeant les vidéos trouvées (jusqu’à 40 vidéos par recherche, chacune au plus une fois par semaine) si elles peuvent être téléchargées ; ils voient son adresse internet et la vidéo, pas le terme recherché. Si PeerTube est désactivé, cela n’a pas lieu. Le certificat du serveur est mémorisé lors de l’association et vérifié avant chaque envoi de l’accès. Si le serveur tombe en panne, LiFlow ne le remplace pas par une recherche directe.
- **Votre serveur multimédia (Emby, Jellyfin, Immich ; aucun par défaut) :** LiFlow se connecte uniquement à l’adresse indiquée, sans chiffrement seulement dans votre propre réseau. Il lit les bibliothèques, les listes de résultats (30 au plus par requête), les aperçus et l’extrait choisi du fichier original, ne fait rien convertir, ne signale aucune lecture et ne modifie rien ; la connexion et la déconnexion y ouvrent et ferment une session avec le nom d’appareil « Linux » et un numéro d’appareil aléatoire. Le mot de passe ne sert qu’à la connexion et n’est pas enregistré. Si seul ce serveur est choisi comme source, le terme recherché ne part pas sur internet ; avec « Toutes », il est aussi envoyé aux sources libres. ffmpeg lit le fichier par une adresse aléatoire sur votre propre ordinateur (127.0.0.1), qui n’existe que pendant ce temps, afin que l’accès n’apparaisse dans aucune ligne de commande.
- **Immich en particulier :** La clé API n’a besoin que de droits de lecture (asset.read, asset.view, asset.download, au choix album.read et person.read). LiFlow n’affiche jamais les éléments du dossier verrouillé ni de la corbeille, et les éléments archivés seulement sous « Archives ». Le lieu, l’appareil et les autres métadonnées n’entrent pas dans le projet lors de l’insertion ; cela vaut aussi pour vos propres fichiers.
- Sur la voie directe, LiFlow demande une fois avant la première recherche. Ouvrir « Média », changer de type et annuler n’envoient rien (vérifié le 24 décembre 2026).
- Lors de l’installation, install.sh récupère si nécessaire deux paquets de fichiers d’en-tête dans l’archive d’Ubuntu.
- Mesuré avec strace le 24 décembre 2026, sans serveur ajouté :

| Déroulement | Tentatives vers le réseau | Connexions locales |
|---|---|---|
| Enregistrement avec caméra, microphone et deux pauses, puis fenêtre de montage | 0 | 28 (bureau, son, PipeWire) |
| Insertion d’une vidéo, export en MP4, GIF, son et image | 0 | 5 (bureau) |
| Contre-épreuve avec un programme de test | 1, détectée | – |

## 3. Accès
| Accès | Pour quoi | Quand |
|---|---|---|
| Écran, fenêtres | enregistrement par GNOME | seulement après le début d’un enregistrement |
| Son de l’ordinateur | enregistrement | activé par défaut, désactivable |
| Microphone | enregistrement et commentaire | désactivé par défaut |
| Caméra | enregistrement | désactivée par défaut |
| Souris et pavé tactile (/dev/input) | moment des clics | seulement pendant l’enregistrement |

Les frappes au clavier ne sont pas lues : LiFlow n’ouvre pas les claviers virtuels, et pour tous les autres appareils un filtre dans le noyau ne laisse passer que les boutons de souris et les contacts. Vérifié avec un appareil combinant souris et clavier. Si l’accès à la souris manque, LiFlow propose une règle limitée à la souris et au pavé tactile et demande pour cela le mot de passe.

## 4. Ce qui est enregistré
- Enregistrements et projets : dossier « LiFlow » sous Vidéos. Les médias insérés sont copiés dans le projet.
- Pendant l’enregistrement, LiFlow écrit le fichier aufnahme.mkv. Il est ensuite converti sans perte en aufnahme.mp4 sur l’ordinateur, puis le premier fichier est supprimé ; il faut donc brièvement deux fois plus de place. Si l’enregistrement est interrompu, aufnahme.mkv reste en place et LiFlow le termine à la prochaine ouverture (à partir de la 1.2.1).
- Réglages : ~/.config/liflow.json. Cache : ~/.cache/liflow.
- Accès au serveur personnel et aux serveurs multimédias : trousseau GNOME. Les réglages ne contiennent que le nom, l’adresse et le nom d’utilisateur du serveur multimédia.
- Aperçus du serveur multimédia : ~/.cache/liflow/medienserver, supprimés après un jour ou lors du retrait du serveur. Le projet contient le titre et le nom du serveur, pas son adresse.
- Raccourcis clavier dans GNOME : ⇧⌃6 début et fin, ⇧⌃7 pause, ⇧⌃8 marqueur.
- « ./install.sh --weg » retire l’application et les raccourcis et propose de supprimer aussi les réglages, le cache et l’accès. Les enregistrements et la règle pour la souris restent.

## 5. Composants
- Depuis Ubuntu : Python 3, GTK 4, libadwaita, GStreamer, PipeWire, ffmpeg, Cairo, Pango, libsecret. Le programme lui-même ne télécharge aucun composant.
- Son propre module pw-zusatz.so pour l’enregistrement, code source dans zusatz/. Il n’est pas fourni tout prêt, install.sh le compile. SHA-256 sur Ubuntu 26.04 : 332ee7dd4b96d236a25f6c40e514296e69e020faa48cdb847fea6b14f06d1122
- Recherche de traqueurs et de bibliothèques d’IA dans le code source : rien trouvé.
- Licence : GPL 3.

## 6. Au regard de nos valeurs
| Point | Résultat |
|---|---|
| Vie privée | ✔ les enregistrements restent sur l’ordinateur, aucune frappe lue, réseau seulement après accord ou par votre propre serveur |
| Contrôle | ✔ son, caméra, microphone et recherche de médias désactivables |
| Simplicité | ✔ un bouton rouge pour enregistrer, puis la fenêtre de montage s’ouvre |
| Gratuit pour toujours | ✔ GPL 3, aucun achat |

## 7. Ce qui n’est pas vérifié
- Testé sur un seul ordinateur avec Ubuntu 26.04 et une carte graphique Intel. D’autres ordinateurs, d’autres cartes graphiques et un Ubuntu fraîchement installé ne sont pas vérifiés.
- L’affichage des clics sur d’autres ordinateurs et la règle pour la souris et le pavé tactile n’y sont pas vérifiés non plus.
- La mesure réseau avec strace a été faite sans la recherche de médias, peu avant la version 1.0. La recherche de médias a été vérifiée séparément : aucune requête sans accord.
- Emby 4.9.3.0 et Jellyfin 12.4.0 ont été testés sur de vrais serveurs de test (connexion, recherche, musique, extrait de film). Immich n’a été testé jusqu’ici qu’avec un serveur simulé ; sur un vrai Immich 3.2.2, seulement que LiFlow le reconnaît et que les accès erronés sont refusés. Le HDR n’a été testé qu’avec des images de test artificielles.
- L’option « Afficher les contenus sensibles » n’a pas été testée en direct avec Openverse.
- Aucune personne de langue maternelle n’a encore relu l’anglais et le français.
