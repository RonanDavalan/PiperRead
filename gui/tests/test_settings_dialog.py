import pytest
from PySide6.QtWidgets import QApplication, QDialog

from piperread_gui import config
from piperread_gui.controller import PlaybackController
from piperread_gui.settings_dialog import SettingsDialog


@pytest.fixture(scope="module")
def application():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def _config_isole(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    for cle in ("PIPERREAD_SPEED", "PIPERREAD_VOICE", "PIPERREAD_LANG", "PIPERREAD_VOICES_DIR", "PIPERREAD_VOLUME"):
        monkeypatch.delenv(cle, raising=False)


def _voix(tmp_path, *noms):
    dossier = tmp_path / "voices"
    dossier.mkdir(exist_ok=True)
    for nom in noms:
        (dossier / f"{nom}.onnx").touch()
    return dossier


def test_dialogue_pre_rempli_avec_les_reglages_actuels(application, tmp_path):
    voices_dir = _voix(tmp_path, "alpha", "beta")
    controleur = PlaybackController(voices_dir / "beta.onnx", "fr", speed=1.75)

    dialogue = SettingsDialog(controleur)

    assert dialogue._voix.currentText() == "beta"
    assert dialogue._vitesse.value() == pytest.approx(1.75)
    assert dialogue._langue.currentData() == "fr"


def test_aucune_voix_desactive_le_champ(application, tmp_path):
    voices_dir = _voix(tmp_path, "seule")
    controleur = PlaybackController(voices_dir / "seule.onnx", "fr")
    (voices_dir / "seule.onnx").unlink()

    dialogue = SettingsDialog(controleur)

    assert not dialogue._voix.isEnabled()


def test_enregistrer_ecrit_le_fichier_et_met_a_jour_le_controleur(application, tmp_path):
    voices_dir = _voix(tmp_path, "alpha", "beta")
    controleur = PlaybackController(voices_dir / "alpha.onnx", "fr", speed=1.0)

    dialogue = SettingsDialog(controleur)
    dialogue._voix.setCurrentText("beta")
    dialogue._vitesse.setValue(2.0)
    dialogue._langue.setCurrentIndex(dialogue._langue.findData("en"))

    dialogue._enregistrer()

    valeurs, _ = config.load_config_file()
    assert valeurs == {"speed": "2.00", "voice": "beta", "lang": "en", "volume": "100"}

    assert controleur.model_path == voices_dir / "beta.onnx"
    assert controleur.lang == "en"
    assert controleur.speed == pytest.approx(2.0)


def test_voix_des_deux_dossiers_proposees_et_appliquees(application, tmp_path):
    clone = tmp_path / "clone"
    clone.mkdir()
    (clone / "fr_FR-siwis-medium.onnx").touch()
    utilisateur = tmp_path / "utilisateur"
    utilisateur.mkdir()
    (utilisateur / "fr_FR-gilles-low.onnx").touch()
    (utilisateur / "fr_FR-siwis-medium.onnx").touch()
    controleur = PlaybackController(clone / "fr_FR-siwis-medium.onnx", "fr", speed=1.0)

    dialogue = SettingsDialog(controleur, voices_dirs=[clone, utilisateur])

    noms = [dialogue._voix.itemText(i) for i in range(dialogue._voix.count())]
    assert noms == ["fr_FR-gilles-low", "fr_FR-siwis-medium"]
    assert dialogue._voix.currentText() == "fr_FR-siwis-medium"

    dialogue._voix.setCurrentText("fr_FR-gilles-low")
    dialogue._enregistrer()
    assert controleur.model_path == utilisateur / "fr_FR-gilles-low.onnx"


def test_annuler_ne_modifie_rien(application, tmp_path):
    voices_dir = _voix(tmp_path, "alpha")
    controleur = PlaybackController(voices_dir / "alpha.onnx", "fr", speed=1.0)

    dialogue = SettingsDialog(controleur)
    dialogue._vitesse.setValue(2.5)
    dialogue.reject()

    assert not config.config_file_path().exists()
    assert controleur.speed == 1.0


def test_case_de_lancement_automatique_reflete_et_modifie_l_etat(application, tmp_path, monkeypatch):
    from piperread_gui import autostart

    etat = {"actif": True, "appels": []}
    monkeypatch.setattr(autostart, "est_active", lambda: etat["actif"])
    monkeypatch.setattr(autostart, "activer", lambda icone=None: etat["appels"].append(("activer", icone)))
    monkeypatch.setattr(autostart, "desactiver", lambda: etat["appels"].append(("desactiver",)))
    voices_dir = _voix(tmp_path, "alpha")
    controleur = PlaybackController(voices_dir / "alpha.onnx", "fr")

    dialogue = SettingsDialog(controleur, tmp_path / "icone.svg")
    assert dialogue._lancement_auto.isChecked()
    dialogue._enregistrer()
    assert etat["appels"] == []

    dialogue = SettingsDialog(controleur, tmp_path / "icone.svg")
    dialogue._lancement_auto.setChecked(False)
    dialogue._enregistrer()
    assert etat["appels"] == [("desactiver",)]

    etat["actif"] = False
    dialogue = SettingsDialog(controleur, tmp_path / "icone.svg")
    dialogue._lancement_auto.setChecked(True)
    dialogue._enregistrer()
    assert etat["appels"][-1] == ("activer", tmp_path / "icone.svg")


def test_bouton_de_telechargement_present_et_libelle_traduit(application, tmp_path):
    voices_dir = _voix(tmp_path, "alpha")
    controleur = PlaybackController(voices_dir / "alpha.onnx", "fr")

    dialogue = SettingsDialog(controleur)

    assert dialogue._obtenir_voix.text() == controleur.messages["gui_settings_get_voice"]
    assert "…" in dialogue._obtenir_voix.text()


def test_bouton_ouvre_la_fenetre_de_voix_et_selectionne_la_voix_posee(application, tmp_path, monkeypatch):
    voices_dir = _voix(tmp_path, "alpha")
    controleur = PlaybackController(voices_dir / "alpha.onnx", "fr")
    dialogue = SettingsDialog(controleur, voices_dirs=[voices_dir])
    ouvertures = []

    class FausseFenetre:
        voix_installee = voices_dir / "beta.onnx"

        def exec(self):
            ouvertures.append(True)
            (voices_dir / "beta.onnx").touch()
            return QDialog.DialogCode.Accepted

    monkeypatch.setattr(dialogue, "_creer_fenetre_voix", lambda: FausseFenetre())

    dialogue._obtenir_voix.click()

    assert ouvertures == [True]
    assert [dialogue._voix.itemText(i) for i in range(dialogue._voix.count())] == ["alpha", "beta"]
    assert dialogue._voix.currentText() == "beta"
    valeurs, _ = config.load_config_file()
    assert "voice" not in valeurs


def test_fenetre_refusee_ne_change_rien(application, tmp_path, monkeypatch):
    voices_dir = _voix(tmp_path, "alpha")
    controleur = PlaybackController(voices_dir / "alpha.onnx", "fr")
    dialogue = SettingsDialog(controleur, voices_dirs=[voices_dir])

    class FausseFenetre:
        voix_installee = None

        def exec(self):
            return QDialog.DialogCode.Rejected

    monkeypatch.setattr(dialogue, "_creer_fenetre_voix", lambda: FausseFenetre())

    dialogue._obtenir_voix.click()

    assert dialogue._voix.currentText() == "alpha"


def test_fenetre_de_voix_cible_le_dernier_dossier_et_la_langue(application, tmp_path):
    clone = tmp_path / "clone"
    clone.mkdir()
    utilisateur = tmp_path / "utilisateur"
    utilisateur.mkdir()
    (clone / "alpha.onnx").touch()
    controleur = PlaybackController(clone / "alpha.onnx", "de")
    dialogue = SettingsDialog(controleur, voices_dirs=[clone, utilisateur])

    fenetre = dialogue._creer_fenetre_voix()

    assert fenetre._dossier_voix == utilisateur
    assert fenetre._choix.currentData() == "de_DE-thorsten-medium"
    assert "alpha" in dialogue._modeles


# --- dossier des voix choisi par l'utilisateur ---


def _dossier_choisi(tmp_path, *noms):
    dossier = tmp_path / "choisi"
    dossier.mkdir(exist_ok=True)
    for nom in noms:
        (dossier / f"{nom}.onnx").touch()
    return dossier


def test_dialogue_liste_les_voix_des_trois_dossiers(application, tmp_path):
    clone = tmp_path / "clone"
    clone.mkdir()
    (clone / "du-clone.onnx").touch()
    donnees = _voix(tmp_path, "des-donnees")
    choisi = _dossier_choisi(tmp_path, "du-dossier-choisi")
    controleur = PlaybackController(donnees / "des-donnees.onnx", "fr")

    dialogue = SettingsDialog(controleur, voices_dirs=[choisi, clone, donnees], voices_dir=str(choisi))

    noms = [dialogue._voix.itemText(i) for i in range(dialogue._voix.count())]
    assert noms == ["des-donnees", "du-clone", "du-dossier-choisi"]
    assert dialogue._champ_dossier.text() == str(choisi)


def test_saisir_un_dossier_relance_la_liste_des_voix(application, tmp_path):
    donnees = _voix(tmp_path, "alpha")
    choisi = _dossier_choisi(tmp_path, "zeta")
    controleur = PlaybackController(donnees / "alpha.onnx", "fr")
    dialogue = SettingsDialog(controleur, voices_dirs=[donnees])

    dialogue._champ_dossier.setText(str(choisi))
    dialogue._dossier_modifie()

    noms = [dialogue._voix.itemText(i) for i in range(dialogue._voix.count())]
    assert noms == ["alpha", "zeta"]


def test_enregistrer_ecrit_voices_dir_dans_le_fichier(application, tmp_path):
    donnees = _voix(tmp_path, "alpha")
    choisi = _dossier_choisi(tmp_path, "zeta")
    controleur = PlaybackController(donnees / "alpha.onnx", "fr")
    dialogue = SettingsDialog(controleur, voices_dirs=[donnees])

    dialogue._champ_dossier.setText(str(choisi))
    dialogue._dossier_modifie()
    dialogue._voix.setCurrentText("zeta")
    dialogue._enregistrer()

    assert dialogue.result() == QDialog.DialogCode.Accepted
    valeurs, _ = config.load_config_file()
    assert valeurs["voices_dir"] == str(choisi)
    assert valeurs["voice"] == "zeta"
    assert controleur.model_path == choisi / "zeta.onnx"


def test_dossier_inexistant_n_est_pas_enregistre_et_garde_le_dialogue_ouvert(application, tmp_path):
    donnees = _voix(tmp_path, "alpha")
    controleur = PlaybackController(donnees / "alpha.onnx", "fr")
    dialogue = SettingsDialog(controleur, voices_dirs=[donnees])

    dialogue._champ_dossier.setText(str(tmp_path / "absent"))
    dialogue._enregistrer()

    assert dialogue.result() != QDialog.DialogCode.Accepted
    assert not config.config_file_path().exists()
    assert dialogue.voices_dir is None


def test_dossier_relatif_est_refuse(application, tmp_path):
    donnees = _voix(tmp_path, "alpha")
    dialogue = SettingsDialog(PlaybackController(donnees / "alpha.onnx", "fr"), voices_dirs=[donnees])

    dialogue._champ_dossier.setText("voix")
    dialogue._enregistrer()

    assert dialogue.result() != QDialog.DialogCode.Accepted
    assert dialogue._champ_dossier.toolTip() != ""


def test_dossier_inchange_n_ajoute_pas_la_cle(application, tmp_path):
    donnees = _voix(tmp_path, "alpha")
    controleur = PlaybackController(donnees / "alpha.onnx", "fr")
    dialogue = SettingsDialog(controleur, voices_dirs=[donnees])

    dialogue._enregistrer()

    valeurs, _ = config.load_config_file()
    assert "voices_dir" not in valeurs


def test_vider_le_champ_ecrit_une_valeur_vide(application, tmp_path):
    donnees = _voix(tmp_path, "alpha")
    choisi = _dossier_choisi(tmp_path, "zeta")
    controleur = PlaybackController(donnees / "alpha.onnx", "fr")
    dialogue = SettingsDialog(controleur, voices_dirs=[choisi, donnees], voices_dir=str(choisi))

    dialogue._champ_dossier.setText("")
    dialogue._dossier_modifie()
    dialogue._enregistrer()

    valeurs, _ = config.load_config_file()
    assert valeurs["voices_dir"] == ""
    assert dialogue.voices_dirs == [donnees]


def test_telechargement_va_dans_le_dossier_choisi(application, tmp_path):
    donnees = _voix(tmp_path, "alpha")
    choisi = _dossier_choisi(tmp_path)
    controleur = PlaybackController(donnees / "alpha.onnx", "fr")
    dialogue = SettingsDialog(controleur, voices_dirs=[choisi, donnees], voices_dir=str(choisi))

    assert dialogue._dossier_de_telechargement() == choisi
    dialogue._champ_dossier.setText("")
    assert dialogue._dossier_de_telechargement() == donnees


def test_curseur_de_volume_pre_rempli_borne_et_libelle(application, tmp_path):
    voices_dir = _voix(tmp_path, "alpha")
    controleur = PlaybackController(voices_dir / "alpha.onnx", "fr", volume=70)

    dialogue = SettingsDialog(controleur)

    assert (dialogue._volume.minimum(), dialogue._volume.maximum(), dialogue._volume.value()) == (10, 100, 70)
    assert dialogue._valeur_volume.text() == "70 %"
    dialogue._volume.setValue(35)
    assert dialogue._valeur_volume.text() == "35 %"


def test_curseur_de_volume_enregistre_et_applique(application, tmp_path):
    voices_dir = _voix(tmp_path, "alpha")
    controleur = PlaybackController(voices_dir / "alpha.onnx", "fr")

    dialogue = SettingsDialog(controleur)
    dialogue._volume.setValue(40)
    dialogue._enregistrer()

    assert config.load_config_file()[0]["volume"] == "40"
    assert controleur.volume == 40
