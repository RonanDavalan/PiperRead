% PIPERREAD(1) piperread | Commandes utilisateur
% Ronan Davalan
% 2026-09-29

# NOM

piperread - lire à voix haute le texte sélectionné ou copié, hors ligne, avec le moteur Piper

# SYNOPSIS

**piperread** [*auto* | *selection* | *clipboard*] [**\--speed** *X*] [**\--volume** *N*] [**\--voice** *NOM*] [**\--lang** *CODE*] [**\--voices-dir** *CHEMIN*] [**\--normalize** *on*|*off*]

**piperread** {**\--stop** | **\--pause** | **\--resume**}

**piperread** {**\--version** | **\--diagnose** | **\--help**}

**piperread** **\--list-voices**

**piperread** **\--download-voice** [*NOM*...]

# DESCRIPTION

**piperread** lit à voix haute le texte que vous avez sélectionné à la souris
ou copié dans le presse-papiers, sous Wayland comme sous X11. La voix est
synthétisée localement par le moteur neuronal Piper : aucun texte et aucun son
ne quittent jamais la machine. Les symboles Markdown sont retirés avant la
lecture, de sorte qu'un texte mis en forme est dit comme de la prose.

Une seule lecture s'exécute à la fois : relancer **piperread** arrête la
lecture précédente. La commande est prévue pour être liée à un raccourci
clavier du bureau.

Le moteur ne fait pas partie du programme lui-même. Il s'installe à part, par
`pip install piper-tts`, et cette étape demande une connexion réseau et de
l'espace disque. Ni les paquets ni le moteur ne contiennent de voix : une voix
se télécharge une fois avec **\--download-voice**, puis fonctionne sans réseau.

# SOURCE DU TEXTE

*selection*
:   Lire le texte sélectionné à la souris.

*clipboard*
:   Lire le texte copié dans le presse-papiers.

*auto*
:   Valeur par défaut. Lire la sélection à la souris, ou le presse-papiers si
    rien n'est sélectionné. Un contenu fait uniquement d'espaces et de sauts de
    ligne compte pour vide.

# OPTIONS

**\--speed** *X*
:   Multiplicateur de vitesse, de `0.5` à `3.0`. `1` est le rythme naturel de
    la voix.

**\--volume** *N*
:   Volume de lecture en pour cent du niveau de la voix, de `10` à `100`
    (valeur par défaut).

**\--voice** *NOM*
:   Voix à utiliser, telle que **\--list-voices** la liste.

**\--lang** *CODE*
:   Langue des messages et de la voix par défaut (`en`, `fr`, `de` ou `es`).

**\--voices-dir** *CHEMIN*
:   Dossier de voix à vous, lu avant les dossiers de PiperRead. Un chemin
    absolu ou commençant par `~/` ; le dossier doit exister, sinon la commande
    s'arrête avec le code `2`. Il est lu à plat : une voix est faite de deux
    fichiers, `NOM.onnx` et `NOM.onnx.json`, placés directement dedans.

**\--normalize** *on*|*off*
:   `on` amène les voix au même niveau par un gain mesuré une fois par voix
    (`off` par défaut).

**\--stop**
:   Arrêter la lecture en cours.

**\--pause**, **\--resume**
:   Suspendre la lecture, puis la reprendre là où elle s'était arrêtée.

**\--diagnose**
:   Vérifier l'installation (moteur, voix, audio, outils de presse-papiers)
    sans rien lire ni jouer, puis quitter. Une dernière ligne dit si l'interface
    graphique (**piperread-gui**) est présente et, sinon, quel paquet installer ;
    elle ne compte jamais comme un échec. Le code de sortie est `1` quand une
    vérification échoue.

**\--list-voices**
:   Afficher les voix proposées, avec leur taille et leur licence. La première
    ligne est la commande exacte qui installe la voix recommandée pour la langue
    courante, suivie de « (installée) » quand elle l'est déjà. Aucun accès au
    réseau. Les voix installées suivent, chacune avec son dossier.

**\--download-voice** [*NOM*...]
:   Télécharger les voix nommées dans le dossier des voix. Sans nom, proposer
    la voix de la langue courante. Avec un dossier de voix choisi, les voix y sont enregistrées ; la commande s'arrête avec le code `1` quand ce dossier n'est pas accessible en écriture.

**\--version**
:   Afficher la version et quitter.

**\--help**
:   Afficher un résumé des options, dans la langue des messages, et
    quitter.

# CONFIGURATION

Chaque réglage (`speed`, `volume`, `voice`, `lang`, `voices_dir`, `normalize`) est pris dans la première de ces
sources qui le définit :

1. l'option de la ligne de commande ;
2. la variable d'environnement `PIPERREAD_SPEED`, `PIPERREAD_VOLUME`, `PIPERREAD_VOICE`, `PIPERREAD_LANG`, `PIPERREAD_VOICES_DIR` ou `PIPERREAD_NORMALIZE` ;
3. le fichier de configuration.

Le réglage `telemetry` (`on` ou `off`, `off` par défaut) n'a pas d'option de
ligne de commande : il est pris dans la variable d'environnement
`PIPERREAD_TELEMETRY`, puis dans le fichier de configuration. Il commande les
événements d'utilisation de la bibliothèque d'inférence que tire le moteur
(onnxruntime), désactivés par défaut afin que la lecture reste hors ligne.

Le réglage `voices_dir` désigne un dossier de voix à vous, lu avant les
dossiers de PiperRead : une voix présente dans les deux vient du vôtre.
**\--download-voice** y enregistre et **\--diagnose** le nomme. Il a l'option
**\--voices-dir**.

Le réglage `normalize` (`on` ou `off`, `off` par défaut) amène les voix au même
niveau : chaque voix est mesurée une fois, à sa première lecture, et la mesure
est gardée dans `$XDG_STATE_HOME/piperread/voice-levels`. Il a l'option
**\--normalize**. Il est distinct de `volume`. Il n'a été mesuré que sous
Linux.

# INTERFACE GRAPHIQUE

Le paquet **piperread-gui** fournit une interface de zone de notification qui démarre avec la session, garde la voix chargée et ajoute la pause, la reprise et la navigation phrase par phrase. C'est un paquet séparé qui dépend de **piperread** : l'archive « tout en un » de la page de téléchargement contient les deux, et une seule commande les installe ensemble (le guide d'installation la donne pour chaque distribution).

L'interface se lance par la commande `piperread-gui`, ou depuis l'entrée PiperRead du menu des applications. On la pilote avec **piperread-gui** {**\--play** | **\--pause** | **\--resume** | **\--stop** | **\--next** | **\--previous** | **\--quit**} ; sauf **\--play**, ces commandes signalent une erreur quand aucune interface n'est en cours. Sans voix installée, elle ouvre une fenêtre qui propose d'en télécharger une ; rien n'est téléchargé avant le clic sur Télécharger.

Depuis un clone du dépôt, une fois l'environnement de `gui/` en place, la commande est `gui/.venv/bin/python3 -m piperread_gui.app`. **piperread** ne lance jamais l'interface lui-même.

# FICHIERS

`$XDG_CONFIG_HOME/piperread/piperread.conf`
:   Fichier de configuration, `~/.config/piperread/piperread.conf` quand
    `XDG_CONFIG_HOME` n'est pas définie.

`$XDG_DATA_HOME/piperread/voices/`
:   Voix téléchargées, `~/.local/share/piperread/voices/` quand `XDG_DATA_HOME`
    n'est pas définie.

`$XDG_STATE_HOME/piperread/voice-levels`
:   Niveau mesuré de chaque voix, `~/.local/state/piperread/voice-levels` quand
    `XDG_STATE_HOME` n'est pas définie. Écrit quand `normalize` vaut `on`.

`/usr/lib/piperread/venv`
:   Environnement Python qui contient le moteur Piper, pour une installation
    par paquet.

# VOIX

Les voix viennent du catalogue Piper,
<https://huggingface.co/rhasspy/piper-voices>. Chaque voix a sa propre licence,
affichée par **\--list-voices**. Des échantillons s'écoutent sur
<https://rhasspy.github.io/piper-samples/>.

Dans le mixeur du son, la lecture apparaît sous le nom « PiperRead », avec le
lanceur comme avec l'interface ; **\--diagnose** dit le nom. PiperRead pose
`PIPEWIRE_PROPS` avant d'ouvrir le flux et garde votre valeur si vous en avez
posé une. Le mixeur retient un volume par nom d'application : le volume de ce
flux repart donc du volume par défaut la première fois. Vérifié avec PipeWire et
sa couche PulseAudio ; PulseAudio seul, ALSA seul, macOS et Windows n'ont pas
été vérifiés.

# PLATEFORMES

Sous Linux, PiperRead est livré en paquets natifs : **Debian** et Ubuntu (`sudo apt install ./piperread_*_all.deb`), **Fedora** (`sudo dnf install ./piperread-*.noarch.rpm`), **openSUSE** Leap (`sudo zypper install ./piperread-*.noarch.rpm`) et **Arch** Linux (`sudo pacman -U ./piperread-*.pkg.tar.zst`), validés en conteneur : installation, mise à jour, diagnostic et retrait sous Debian 12 et 13, Ubuntu 22.04 et 24.04, Fedora 44 et Arch Linux ; installation, diagnostic et retrait sous openSUSE Leap 16.0. Un conteneur ne prouve ni le son, ni le presse-papiers, ni l'entrée de menu, ni l'affichage. Sous **Windows**, seule l'interface graphique existe, sous forme du dossier autonome `piperread-gui-windows.zip` ; c'est un exécutable construit sous Windows et essayé sans écran, sans matrice de tests automatisée. PiperRead a aussi été essayé à la main sous Windows 11, avec une version antérieure.

# CODE DE SORTIE

`0` en cas de succès, `1` quand une dépendance, le moteur ou une voix manque ou
qu'une vérification du diagnostic échoue, `2` en cas d'erreur d'usage.

# AUTEUR

Ronan Davalan. Sources et signalement des anomalies : <https://github.com/RonanDavalan/PiperRead>.

# LICENCE

MIT.
