"""
Configuration commune des tests : dossiers d'état et de journal temporaires,
heure figée, index RAG local (aucun appel réseau, aucune clé API nécessaire).

Lancement (depuis la racine du dépôt, environnement .venv-crewai activé) :
    python -m pytest 10_MINI_PROJET_PHARMASSIST/tests -q
"""

import os
import sys
import tempfile
from pathlib import Path

DOSSIER_PROJET = Path(__file__).resolve().parent.parent
_TEMP = Path(tempfile.mkdtemp(prefix="pharmassist_tests_"))

# À faire AVANT d'importer les modules du projet (ils lisent ces variables à l'import)
os.environ["PHARMASSIST_DOSSIER_ETAT"] = str(_TEMP / "etat")
os.environ["PHARMASSIST_DOSSIER_JOURNAL"] = str(_TEMP / "journal")
os.environ["PHARMASSIST_MAINTENANT"] = "2026-12-08T10:00:00"      # un mardi, pharmacie ouverte
os.environ["PHARMASSIST_RAG_BACKEND"] = "local"
os.environ.setdefault("NVIDIA_API_KEY", "cle-factice-pour-les-tests")

sys.path[:0] = [str(DOSSIER_PROJET), str(DOSSIER_PROJET / "tests")]

import pytest  # noqa: E402

import pharmacie  # noqa: E402


@pytest.fixture(autouse=True)
def etat_propre():
    """Stock et réservations remis à zéro avant chaque test."""
    pharmacie.reinitialiser()
    yield
