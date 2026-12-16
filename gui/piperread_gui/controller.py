"""
controller.py — état de lecture, piloté par le tray, exécuté sur un fil de fond.

Pourquoi ce fichier existe :
    Le tray (`tray.py`) ne doit jamais bloquer la boucle d'événements Qt le
    temps d'une synthèse ou d'une lecture audio ; ce fichier isole la chaîne
    de lecture (capture → nettoyage Markdown → phrases → serveur → audio)
    dans un fil Python séparé, piloté par des signaux Qt et deux événements
    (`threading.Event`) pour la pause et l'arrêt. Le nettoyage précède le
    découpage, dans le même ordre que le noyau (capture → nettoyage →
    synthèse).

    Le serveur de synthèse garde la voix chargée tant que l'interface vit :
    le recharger coûte plus d'une seconde, payée sinon à chaque lecture
    (décision « interface : voix gardée chargée, phrase suivante préparée
    pendant la lecture »). Démarrage, relance et synthèses passent tous par
    un unique fil de travail permanent (`_moteur`) : ils sont sérialisés
    sans verrou, une lecture demandée pendant le chargement attend
    simplement son tour, et le processus du serveur naît toujours du même
    fil. Pendant qu'une phrase est jouée, la suivante est déjà demandée à ce
    fil, pour qu'aucun blanc de synthèse ne s'ajoute entre deux phrases.

Entrée / sortie :
    Entrée : le chemin du modèle de voix, la langue de découpage, la
    vitesse (multiplicateur, 1.0 = voix naturelle), le volume (pour cent,
    appliqué aux échantillons phrase par phrase) et la préférence de
    télémétrie du moteur (`telemetry`, "off" par défaut, transmise telle
    quelle à `PiperHttpServer`), fixés à la construction puis modifiables par
    `appliquer_reglages` (dialogue de réglages, télémétrie exclue : préférence
    globale réglée dans `piperread.conf`, pas par lecture).
    Sortie : trois signaux Qt — `etat_change` (nouvel `Etat`),
    `phrase_courante` (numéro, total) et `erreur` (message, dans la langue
    résolue) — que le tray relie à l'affichage du menu. `demarrer_moteur`
    charge la voix en fond ; `arreter_moteur` arrête le serveur à la
    fermeture de l'interface.

Dépend de :
    `PySide6.QtCore` pour les signaux ; `clipboard.py`, `cleaner.py`,
    `sentences.py`, `server.py`, `synth_client.py`, `player.py` ;
    `config.py` (`speed_to_length_scale`) et `i18n.py`.
"""

import threading
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import TimeoutError as DelaiDepasse
from enum import Enum, auto
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from piperread_gui.cleaner import clean_markdown
from piperread_gui.clipboard import read_clipboard
from piperread_gui.config import speed_to_length_scale
from piperread_gui.i18n import load_messages, msg
from piperread_gui.loudness import voice_gain
from piperread_gui.player import play_wav_bytes
from piperread_gui.sentences import split_sentences
from piperread_gui.server import ErreurServeurPiper, PiperHttpServer
from piperread_gui.synth_client import ErreurSynthese, synthesize


_INTERVALLE_ATTENTE_SECONDES = 0.1


class Etat(Enum):
    ARRET = auto()
    LECTURE = auto()
    PAUSE = auto()


class PlaybackController(QObject):
    etat_change = Signal(object)
    phrase_courante = Signal(int, int)
    erreur = Signal(str)

    def __init__(self, model_path: Path, lang: str, speed: float = 1.0, telemetry: str = "off", normalize: str = "off", volume: int = 100):
        super().__init__()
        self._model_path = Path(model_path)
        self._lang = lang
        self._speed = speed
        self._telemetry = telemetry
        self._normalize = normalize
        self._gain = 1.0
        self._volume = volume
        self._length_scale = speed_to_length_scale(speed)
        self._messages = load_messages(lang)
        self._etat = Etat.ARRET
        self._phrases: list[str] = []
        self._index = 0
        self._index_demande: int | None = None
        self._fil: threading.Thread | None = None
        self._evenement_pause = threading.Event()
        self._evenement_pause.set()
        self._evenement_arret = threading.Event()
        self._serveur: PiperHttpServer | None = None
        self._modele_du_serveur: Path | None = None
        self._moteur = ThreadPoolExecutor(max_workers=1, thread_name_prefix="piperread-moteur")

    @property
    def etat(self) -> Etat:
        return self._etat

    @property
    def model_path(self) -> Path:
        return self._model_path

    @property
    def lang(self) -> str:
        return self._lang

    @property
    def speed(self) -> float:
        return self._speed

    @property
    def volume(self) -> int:
        return self._volume

    @property
    def messages(self) -> dict[str, str]:
        return self._messages

    def appliquer_reglages(self, model_path: Path, lang: str, speed: float, volume: int | None = None) -> None:
        if volume is not None:
            self._volume = volume
        voix_changee = Path(model_path) != self._model_path
        self._model_path = Path(model_path)
        if lang != self._lang:
            self._lang = lang
            self._messages = load_messages(lang)
        self._speed = speed
        self._length_scale = speed_to_length_scale(speed)
        if voix_changee:
            self.demarrer_moteur()

    def demarrer_moteur(self) -> None:
        self._moteur.submit(self._serveur_pret).add_done_callback(self._signaler_echec_moteur)

    def arreter_moteur(self) -> None:
        self._moteur.submit(self._fermer_serveur).result()
        self._moteur.shutdown(wait=True)

    def _signaler_echec_moteur(self, futur: Future) -> None:
        erreur = futur.exception()
        if erreur is not None:
            self.erreur.emit(str(erreur))

    def _serveur_pret(self) -> PiperHttpServer:
        if (
            self._serveur is not None
            and self._serveur.est_actif
            and self._modele_du_serveur == self._model_path
        ):
            return self._serveur
        self._fermer_serveur()
        modele = self._model_path
        serveur = PiperHttpServer(modele, telemetry=self._telemetry)
        serveur.start()
        self._serveur = serveur
        self._modele_du_serveur = modele
        self._gain = self._mesurer_gain(serveur, modele)
        return serveur

    def _mesurer_gain(self, serveur: PiperHttpServer, modele: Path) -> float:
        if self._normalize != "on":
            return 1.0
        try:
            return voice_gain(modele, lambda texte: synthesize(serveur.base_url, texte))
        except (OSError, ValueError, ErreurSynthese):
            return 1.0

    def _fermer_serveur(self) -> None:
        if self._serveur is None:
            return
        self._serveur.stop()
        self._serveur = None
        self._modele_du_serveur = None

    def _synthetiser(self, phrase: str, length_scale: float) -> bytes:
        serveur = self._serveur_pret()
        return synthesize(serveur.base_url, phrase, length_scale=length_scale)

    def _demander_synthese(self, index: int) -> Future:
        return self._moteur.submit(self._synthetiser, self._phrases[index], self._length_scale)

    def _attendre_synthese(self, futur: Future) -> bytes | None:
        # Par intervalles courts : un arrêt demandé pendant le chargement de la voix
        # n'attend pas la fin de ce chargement.
        while True:
            try:
                return futur.result(timeout=_INTERVALLE_ATTENTE_SECONDES)
            except DelaiDepasse:
                if self._evenement_arret.is_set() and self._index_demande is None:
                    return None

    def _definir_etat(self, etat: Etat) -> None:
        self._etat = etat
        self.etat_change.emit(etat)

    def lire(self) -> None:
        if self._etat == Etat.PAUSE:
            self.reprendre()
            return
        if self._fil is not None and self._fil.is_alive():
            return

        texte = read_clipboard()
        if not texte.strip():
            self.erreur.emit(msg(self._messages, "gui_clipboard_empty"))
            return
        phrases = split_sentences(clean_markdown(texte), self._lang)
        if not phrases:
            self.erreur.emit(msg(self._messages, "gui_no_sentences"))
            return

        self._phrases = phrases
        self._index = 0
        self._index_demande = None
        self._evenement_arret.clear()
        self._evenement_pause.set()
        self._fil = threading.Thread(target=self._boucle_lecture, daemon=True)
        self._fil.start()

    def pause(self) -> None:
        if self._etat != Etat.LECTURE:
            return
        self._evenement_pause.clear()
        self._definir_etat(Etat.PAUSE)

    def reprendre(self) -> None:
        if self._etat != Etat.PAUSE:
            return
        self._evenement_pause.set()
        self._definir_etat(Etat.LECTURE)

    def arreter(self) -> None:
        if self._etat == Etat.ARRET:
            return
        self._evenement_arret.set()
        self._evenement_pause.set()
        if self._fil is not None:
            self._fil.join(timeout=5.0)
        self._fil = None
        self._definir_etat(Etat.ARRET)

    def phrase_precedente(self) -> None:
        self._sauter(-1)

    def phrase_suivante(self) -> None:
        self._sauter(1)

    def _sauter(self, delta: int) -> None:
        if self._etat == Etat.ARRET or not self._phrases:
            return
        cible = max(0, min(len(self._phrases) - 1, self._index + delta))
        if cible == self._index:
            return
        self._index_demande = cible
        self._evenement_arret.set()
        self._evenement_pause.set()

    def _boucle_lecture(self) -> None:
        preparee: tuple[int, Future] | None = None
        try:
            self._definir_etat(Etat.LECTURE)
            while self._index < len(self._phrases):
                if self._evenement_arret.is_set() and self._index_demande is None:
                    return
                index = self._index
                self.phrase_courante.emit(index + 1, len(self._phrases))
                if preparee is not None and preparee[0] == index:
                    futur = preparee[1]
                else:
                    if preparee is not None:
                        preparee[1].cancel()
                    futur = self._demander_synthese(index)
                preparee = None
                audio = self._attendre_synthese(futur)
                if audio is None:
                    return
                if index + 1 < len(self._phrases):
                    preparee = (index + 1, self._demander_synthese(index + 1))
                play_wav_bytes(
                    audio,
                    stop_event=self._evenement_arret,
                    pause_event=self._evenement_pause,
                    gain=self._gain * self._volume / 100,
                )

                if self._index_demande is not None:
                    self._index = self._index_demande
                    self._index_demande = None
                    self._evenement_arret.clear()
                    if self._etat == Etat.PAUSE:
                        self._evenement_pause.clear()
                    continue

                if self._evenement_arret.is_set():
                    return
                self._index += 1
        except (ErreurServeurPiper, ErreurSynthese) as erreur:
            self.erreur.emit(str(erreur))
        finally:
            if preparee is not None:
                preparee[1].cancel()
            if self._index_demande is None:
                self._definir_etat(Etat.ARRET)
