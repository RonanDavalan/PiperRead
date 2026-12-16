#!/bin/bash

# read.sh — lit à voix haute le texte sélectionné ou copié, avec le moteur Piper.
#
# Pourquoi ce fichier existe :
#     Écouter un texte sans le confier à un service en ligne : la synthèse est
#     neuronale et entièrement locale, et le texte est pris dans la sélection
#     ou le presse-papiers, sous Wayland comme sous X11.
#
# Usage :
#     read.sh [auto|selection|clipboard] [--speed X] [--voice NOM] [--lang CODE] [--voices-dir CHEMIN] [--normalize on|off] [--volume N]
#     read.sh --stop | --pause | --resume
#     read.sh --version | --diagnose | --help
#     read.sh --list-voices | --download-voice [NOM...]
#     auto (défaut) lit la sélection à la souris, à défaut le presse-papiers.
#     --speed : multiplicateur de vitesse de 0,5 à 3,0 (1 = voix naturelle).
#     --volume : de 10 à 100 pour cent du niveau de la voix (100 par défaut).
#     --voices-dir : dossier de voix lu en plus des dossiers de PiperRead (chemin absolu ou ~/…).
#     --normalize : on égalise le niveau des voix par un gain mesuré une fois par voix (off par défaut).
#     --stop arrête la lecture en cours ; relancer read.sh coupe la précédente.
#     --pause la suspend, --resume la reprend là où elle s'était arrêtée.
#     --diagnose contrôle l'installation (code 1 s'il y a un échec), sans rien lire ni jouer.
#     --help affiche l'aide dans la langue des messages, sur la sortie standard.
#     --list-voices affiche les voix proposées, avec leur licence, sans réseau.
#     --download-voice télécharge les voix nommées ; sans nom, propose celle de la langue.
#     Chaque réglage vient de l'option, sinon de PIPERREAD_SPEED, PIPERREAD_VOICE,
#     PIPERREAD_LANG, PIPERREAD_VOICES_DIR, PIPERREAD_NORMALIZE ou PIPERREAD_VOLUME, sinon de ~/.config/piperread/piperread.conf.
#
# Dépend de : utils/cleaner.sh, utils/flatfile.sh, utils/config.sh, utils/diagnose.sh, utils/voices.sh, utils/normalize.sh,
#     lang/ (messages), piper-env/ (moteur), voices/ (voix .onnx), wl-paste ou xsel, aplay, setsid, flock,
#     notify-send.

VERSION="0.5.0-beta"
APP_NAME="PiperRead"
MIXER_STREAM_PROPS="{ application.name = $APP_NAME media.name = $APP_NAME }"

# Avant tout le reste : aucun message, aucune dépendance ni dossier touchés.
for arg in "$@"; do
    if [ "$arg" == "--version" ]; then echo "piperread $VERSION"; exit 0; fi
done
unset arg

# --- CONFIGURATION DYNAMIQUE ---
BASE_DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
DATA_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/piperread"

# Un clone fonctionne sans installation : ses dossiers, s'ils existent, passent
# avant ceux d'un paquet, dont le moteur est système et les voix personnelles.
# Les voix du clone ne masquent pas celles de l'utilisateur : les deux dossiers
# sont lus ; les téléchargements vont dans le premier. Le dossier choisi par
# l'utilisateur (add_chosen_voices_dir) s'ajoute en tête sans rien remplacer.
VOICES_DIRS=("$DATA_DIR/voices")
if [ -d "$BASE_DIR/voices" ]; then VOICES_DIRS=("$BASE_DIR/voices" "$DATA_DIR/voices"); fi
VOICES_DIR="${VOICES_DIRS[0]}"
VOICES_DIR_CHOSEN=""
add_chosen_voices_dir() {
    VOICES_DIR_CHOSEN="$1"
    VOICES_DIRS=("$1" "${VOICES_DIRS[@]}")
    VOICES_DIR="$1"
}
if [ -d "$BASE_DIR/piper-env" ]; then VENV_PATH="$BASE_DIR/piper-env"; else VENV_PATH="/usr/lib/piperread/venv"; fi

# Les messages citent la commande que l'utilisateur tape : celle du paquet n'est pas read.sh.
if [ "$BASE_DIR" == "/usr/lib/piperread" ]; then COMMAND_NAME="piperread"; else COMMAND_NAME="read.sh"; fi

# --- NETTOYAGE ---
cleanup() {
    if [ -n "$VIRTUAL_ENV" ]; then deactivate; fi
}
trap cleanup EXIT

# La lecture vit dans son propre groupe : sans ce piège, Ctrl-C ne l'atteindrait
# pas et elle continuerait sans que le fichier de suivi la désigne.
PIPELINE_PID=""
interrupt() {
    if [ -n "$PIPELINE_PID" ]; then
        kill -TERM -- "-$PIPELINE_PID" 2>/dev/null || kill -TERM "$PIPELINE_PID" 2>/dev/null
        kill -CONT -- "-$PIPELINE_PID" 2>/dev/null
        if [ "$(cat "$RUN/group" 2>/dev/null)" == "$PIPELINE_PID" ]; then rm -f "$RUN/group"; fi
    fi
    exit "$1"
}
trap 'interrupt 130' SIGINT
trap 'interrupt 143' SIGTERM

# --- NETTOYAGE MARKDOWN ---
source "$BASE_DIR/utils/cleaner.sh"

# --- MESSAGES ---
source "$BASE_DIR/utils/flatfile.sh"
source "$BASE_DIR/utils/config.sh"
source "$BASE_DIR/utils/diagnose.sh"
source "$BASE_DIR/utils/voices.sh"
source "$BASE_DIR/utils/normalize.sh"
declare -A MSG

# L'anglais est chargé d'abord : il comble toute clé absente d'une autre langue.
load_messages() {
    local lang="$1"
    read_flat_file "$BASE_DIR/lang/en.txt" MSG
    if [ "$lang" != "en" ]; then
        read_flat_file "$BASE_DIR/lang/$lang.txt" MSG
    fi
}

msg() {
    local text="${MSG[$1]:-$1}"
    text="${text//\{cmd\}/"$COMMAND_NAME"}"
    text="${text//\{1\}/"$2"}"
    text="${text//\{2\}/"$3"}"
    echo "${text//\{3\}/"$4"}"
}

alert() {
    local text
    text=$(msg "$@")
    echo "$APP_NAME : $text" >&2
    if command -v notify-send &> /dev/null; then notify-send "$APP_NAME" "$text"; fi
}

# --- GESTION PRESSE-PAPIERS (Wayland & X11) ---
# Un contenu fait d'espaces et de retours à la ligne est traité comme vide.
get_clipboard() {
    local mode="$1"
    local content=""
    
    # 1. Tentative Wayland
    if command -v wl-paste &> /dev/null; then
        if [ "$mode" == "primary" ]; then
            content=$(wl-paste --primary --no-newline 2>/dev/null)
        else
            content=$(wl-paste --no-newline 2>/dev/null)
        fi
        if [[ "$content" =~ [^[:space:]] ]]; then
            echo "$content"
            return 0
        fi
    fi
    
    # 2. Tentative X11 (si Wayland a échoué ou est indisponible)
    if command -v xsel &> /dev/null; then
        if [ "$mode" == "primary" ]; then
            content=$(xsel --primary --output 2>/dev/null)
        else
            content=$(xsel --clipboard --output 2>/dev/null)
        fi
        if [[ "$content" =~ [^[:space:]] ]]; then
            echo "$content"
            return 0
        fi
    fi
    
    # 3. Aucun contenu trouvé
    return 1
}

# --- DOSSIER D'EXECUTION ---
# Sous /tmp le chemin est prévisible : un dossier ou un lien posé à l'avance par
# un autre utilisateur ferait écrire l'identifiant de groupe chez lui.
runtime_dir() {
    local dir
    if [ -n "$XDG_RUNTIME_DIR" ]; then
        dir="$XDG_RUNTIME_DIR/piperread"
    else
        dir="/tmp/piperread-$UID"
    fi
    if [ ! -e "$dir" ] && [ ! -L "$dir" ]; then mkdir -m 700 -- "$dir" 2>/dev/null; fi
    if [ -L "$dir" ] || [ ! -d "$dir" ] || [ "$(stat -c '%u %a' -- "$dir")" != "$UID 700" ]; then
        alert runtime_dir_refused "$dir"
        return 1
    fi
    echo "$dir"
}

check_dependencies() {
    local dep
    for dep in aplay setsid flock; do
        if ! command -v "$dep" &> /dev/null; then alert dependency_missing "$dep"; exit 1; fi
    done
    if ! command -v wl-paste &> /dev/null && ! command -v xsel &> /dev/null; then
        alert dependency_missing "wl-paste / xsel"
        exit 1
    fi
}

# --- TAUX D'ECHANTILLONNAGE ---
# Les voix de Piper vont de 16 000 à 44 100 Hz : jouées à un autre taux, elles
# sortent trop rapides ou trop lentes.
read_voice_rate() {
    local rate
    rate=$(sed -n 's/.*"sample_rate": *\([0-9][0-9]*\).*/\1/p' "$1.json" 2>/dev/null | head -n 1)
    if [[ "$rate" =~ ^[0-9]+$ ]] && [ "$rate" -ge 8000 ] && [ "$rate" -le 48000 ]; then
        echo "$rate"
    else
        return 1
    fi
}

voice_rate() {
    read_voice_rate "$1" && return 0
    alert rate_unreadable
    echo 22050
}

# --- ARRET, PAUSE ET REPRISE ---
# Le verrou fd 9 doit être tenu par l'appelant. L'identifiant n'est utilisé que si
# le processus porte encore la marque du pipeline : un fichier périmé pourrait
# désigner un processus étranger qui a repris le même numéro.
active_group() {
    local file="$RUN/group" group
    local -a args
    [ -f "$file" ] || return 1
    group=$(<"$file")
    if [[ "$group" =~ ^[0-9]+$ ]] && [ "$group" -gt 1 ] && [ -r "/proc/$group/cmdline" ]; then
        mapfile -d '' -t args < "/proc/$group/cmdline"
        if [ "${args[3]}" == "piperread-pipeline" ]; then echo "$group"; return 0; fi
    fi
    rm -f "$file"
    return 1
}

# SIGCONT après SIGTERM : un groupe en pause ne traite pas SIGTERM avant d'être repris.
stop_reading() {
    local group
    group=$(active_group) || return 1
    rm -f "$RUN/group"
    kill -TERM -- "-$group" 2>/dev/null
    kill -CONT -- "-$group" 2>/dev/null
}

pause_reading() {
    local group
    group=$(active_group) || return 1
    kill -STOP -- "-$group" 2>/dev/null
}

resume_reading() {
    local group
    group=$(active_group) || return 1
    kill -CONT -- "-$group" 2>/dev/null
}

# --- LECTURE AUDIO ---
play_text() {
    local raw_text="$1"
    local text=$(clean_markdown "$raw_text")
    local rate pid gain=1

    RUN=$(runtime_dir) || exit 1
    exec 9>"$RUN/lock"
    flock 9

    # Coupe la parole si relancé
    stop_reading

    if [ -z "$text" ]; then exec 9>&-; return 1; fi

    if [ -z "$MODEL_PATH" ]; then alert voice_missing; exit 1; fi
    rate=$(voice_rate "$MODEL_PATH")

    # onnxruntime (moteur tiré par piper) envoie de la télémétrie à Microsoft
    # dès qu'il tourne quelques secondes ; coupée par défaut, réactivable par
    # `telemetry=on` (piperread.conf) ou PIPERREAD_TELEMETRY=on.
    if [ "$TELEMETRY" == "on" ]; then
        unset ORT_DISABLE_TELEMETRY
    else
        export ORT_DISABLE_TELEMETRY=1
    fi

    # Activation environnement virtuel
    if [ -f "$VENV_PATH/bin/activate" ]; then
        source "$VENV_PATH/bin/activate"
    else
        alert venv_missing "$VENV_PATH"
        exit 1
    fi

    # La mesure d'une voix inconnue prend quelques secondes, une fois ; sans mesure la voix joue à son niveau.
    if [ "$NORMALIZE" == "on" ]; then
        gain=$(voice_gain "$MODEL_PATH") || alert normalize_failed
    fi

    gain=$(apply_volume "$gain" "$VOLUME")

    # Le mixeur nomme le flux d'après le processus (« PipeWire ALSA [aplay] ») : PipeWire lit le nom
    # voulu dans cette variable, que l'utilisateur garde s'il l'a déjà posée.
    export PIPEWIRE_PROPS="${PIPEWIRE_PROPS:-$MIXER_STREAM_PROPS}"

    # Synthèse vocale dans son propre groupe : un signal au groupe n'atteint ni
    # le terminal lanceur ni un autre lecteur audio. Le verrou est fermé pour le
    # pipeline, sinon il le tiendrait jusqu'à la fin de la lecture.
    setsid bash -c 'piper --model "$1" --length-scale "$3" --volume "$4" --output_raw | aplay -r "$2" -f S16_LE -t raw - 2>/dev/null' \
        piperread-pipeline "$MODEL_PATH" "$rate" "$LENGTH_SCALE" "$gain" 9>&- <<< "$text" &
    pid=$!
    PIPELINE_PID="$pid"
    echo "$pid" > "$RUN/group.$pid" && mv -f "$RUN/group.$pid" "$RUN/group"
    exec 9>&-

    wait "$pid"
    PIPELINE_PID=""

    # Ne retire le fichier que s'il porte encore cette lecture : une relance a pu
    # le remplacer entre-temps.
    exec 9>"$RUN/lock"
    flock 9
    if [ "$(cat "$RUN/group" 2>/dev/null)" == "$pid" ]; then rm -f "$RUN/group"; fi
    exec 9>&-
}

# --- AIDE ---
print_help() {
    local name
    echo "$APP_NAME $VERSION"
    msg help_intro
    echo
    msg help_usage_title
    echo "  $(msg help_usage_read)"
    echo "  $COMMAND_NAME --stop | --pause | --resume"
    echo "  $(msg help_usage_download)"
    echo "  $COMMAND_NAME --list-voices | --diagnose | --version | --help"
    echo
    msg help_source_title
    for name in auto selection clipboard; do
        printf '  %-18s %s\n' "$name" "$(msg "help_source_$name")"
    done
    echo
    msg help_options_title
    for name in speed volume voice lang voices-dir normalize stop pause resume list-voices download-voice diagnose version help; do
        printf '  %-18s %s\n' "--$name" "$(msg "help_opt_${name//-/_}")"
    done
    echo
    msg help_settings_title
    echo "  1. $(msg help_settings_option)"
    echo "  2. $(msg help_settings_env)"
    echo "  3. $(msg help_settings_file "$(config_file_path)")"
    echo
    msg help_gui_title
    echo "  piperread-gui"
    echo "  gui/.venv/bin/python3 -m piperread_gui.app   ($(msg help_gui_clone))"
    echo
    msg help_more
}

# --- ARGUMENTS ---
PARSE_ERROR=""
parse_arguments() {
    local name
    MODE="auto"
    while [ $# -gt 0 ]; do
        case "$1" in
            --stop|--pause|--resume|--diagnose|--list-voices|--help|auto|selection|clipboard) MODE="$1" ;;
            --download-voice)
                MODE="$1"
                while [ $# -gt 1 ] && [[ "$2" != -* ]]; do DOWNLOAD_NAMES+=("$2"); shift; done
                ;;
            --download-voice=*) MODE="--download-voice"; DOWNLOAD_NAMES+=("${1#*=}") ;;
            --speed|--voice|--lang|--voices-dir|--normalize|--volume)
                if [ $# -lt 2 ]; then PARSE_ERROR="missing:$1"; return 1; fi
                name="${1#--}"
                OPT_VALUES["${name//-/_}"]="$2"
                shift
                ;;
            --speed=*|--voice=*|--lang=*|--voices-dir=*|--normalize=*|--volume=*)
                name="${1%%=*}"
                name="${name#--}"
                OPT_VALUES["${name//-/_}"]="${1#*=}"
                ;;
            *) PARSE_ERROR="$1"; return 1 ;;
        esac
        shift
    done
}

# --- REGLAGES ---
# Une option invalide refuse la lecture ; une valeur invalide de l'environnement
# ou du fichier prévient et laisse le niveau suivant s'appliquer.
refuse_option() {
    local key="${RESOLVED_INVALID[0]}" value="${RESOLVED_INVALID[1]}" source="${RESOLVED_INVALID[2]}"
    if [ "$key" == "voice" ] && valid_voice_name "$value" > /dev/null; then
        alert voice_not_found "$value"
        if [ -n "$VOICES_DIR_CHOSEN" ]; then alert voices_dir_flat "$VOICES_DIR_CHOSEN"; fi
    else
        alert option_invalid "$source" "$value"
    fi
    exit 2
}

emit_setting_warnings() {
    local i key value source
    for ((i = 0; i < ${#SETTING_WARNINGS[@]}; i += 3)); do
        key="${SETTING_WARNINGS[i]}"
        value="${SETTING_WARNINGS[i+1]}"
        source="${SETTING_WARNINGS[i+2]}"
        if [ "$key" == "voice" ] && [ -n "$MODEL_PATH" ]; then
            alert voice_fallback "$value" "$source" "$(basename "$MODEL_PATH" .onnx)"
        else
            alert setting_invalid "$key" "$value" "$source"
        fi
    done
}

parse_arguments "$@"
load_config_file

resolve_setting lang valid_lang
LANG_STATUS=$?
LANG_CODE="$RESOLVED_VALUE"
if [ -z "$LANG_CODE" ]; then LANG_CODE=$(valid_lang "${LANG%%_*}") || LANG_CODE="en"; fi
load_messages "$LANG_CODE"

if [[ "$PARSE_ERROR" == missing:* ]]; then
    alert option_invalid "${PARSE_ERROR#missing:}" ""
    exit 2
elif [ -n "$PARSE_ERROR" ]; then
    alert unknown_option "$PARSE_ERROR"
    exit 2
fi
# L'aide répond même si un réglage est invalide : c'est là qu'on cherche la valeur juste.
if [ "$MODE" == "--help" ]; then
    print_help
    exit 0
fi
if [ "$LANG_STATUS" -eq 2 ]; then refuse_option; fi

resolve_setting speed normalize_speed || refuse_option
LENGTH_SCALE=$(speed_to_length_scale "${RESOLVED_VALUE:-1}")

resolve_setting voices_dir valid_voices_dir || refuse_option
if [ -n "$RESOLVED_VALUE" ]; then add_chosen_voices_dir "$RESOLVED_VALUE"; fi

resolve_setting voice validate_voice || refuse_option
if [ -n "$RESOLVED_VALUE" ]; then
    MODEL_PATH=$(find_voice "$RESOLVED_VALUE")
else
    MODEL_PATH=$(default_voice) || MODEL_PATH=""
fi

resolve_setting telemetry valid_telemetry || refuse_option
TELEMETRY="${RESOLVED_VALUE:-off}"

resolve_setting normalize valid_normalize || refuse_option
NORMALIZE="${RESOLVED_VALUE:-off}"

resolve_setting volume valid_volume || refuse_option
VOLUME="${RESOLVED_VALUE:-100}"

case "$MODE" in
    --diagnose|--list-voices|--download-voice) ;;
    *) emit_setting_warnings ;;
esac

# --- LOGIQUE INTELLIGENTE ---
TEXT=""

case "$MODE" in
    --diagnose)
        run_diagnose
        exit $?
        ;;
    --list-voices)
        list_voices
        exit 0
        ;;
    --download-voice)
        download_voices_command
        exit $?
        ;;
    --stop|--pause|--resume)
        RUN=$(runtime_dir) || exit 1
        exec 9>"$RUN/lock"
        flock 9
        case "$MODE" in
            --stop)   if stop_reading; then alert stopped; else alert nothing_to_stop; fi ;;
            --pause)  if pause_reading; then alert paused; else alert nothing_to_stop; fi ;;
            --resume) if resume_reading; then alert resumed; else alert nothing_to_stop; fi ;;
        esac
        exit 0
        ;;
esac

check_dependencies

if [ "$MODE" == "selection" ]; then
    TEXT=$(get_clipboard "primary")
elif [ "$MODE" == "clipboard" ]; then
    TEXT=$(get_clipboard "clipboard")
else
    # Auto : Priorité sélection souris > Sinon presse-papiers
    TEXT=$(get_clipboard "primary")
    if [ -z "$TEXT" ]; then
        TEXT=$(get_clipboard "clipboard")
    fi
fi

if [ -n "$TEXT" ]; then
    play_text "$TEXT"
else
    alert no_text
fi
