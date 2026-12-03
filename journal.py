"""
journal.py
----------
Traçabilité : deux journaux, dans le dossier journal/.

    audit.jsonl : une ligne JSON horodatée par événement sensible
                  (réservation, annulation, décision du pharmacien, garde-fou déclenché).
                  Ne contient JAMAIS le texte des messages du client (minimisation).
    couts.csv   : une ligne par message traité : agents sollicités, tokens, durée.
                  Sert à mesurer le coût réel du système pour la présentation.

Ce fichier n'est pas lancé directement : il est importé par les autres modules.
"""

import csv
import json
import os
from datetime import datetime
from pathlib import Path

DOSSIER_JOURNAL = Path(os.getenv("PHARMASSIST_DOSSIER_JOURNAL", Path(__file__).parent / "journal"))
FICHIER_AUDIT = DOSSIER_JOURNAL / "audit.jsonl"
FICHIER_COUTS = DOSSIER_JOURNAL / "couts.csv"
COLONNES_COUTS = ["horodatage", "mode", "message_court", "agents_sollicites", "appels_llm",
                  "tokens_entree", "tokens_sortie", "tokens_total", "duree_s", "garde_fous"]


def audit(evenement, **details):
    """Ajoute un événement au journal d'audit (append-only)."""
    DOSSIER_JOURNAL.mkdir(parents=True, exist_ok=True)
    ligne = {"horodatage": datetime.now().isoformat(timespec="seconds"), "evenement": evenement, **details}
    with FICHIER_AUDIT.open("a", encoding="utf-8") as f:
        f.write(json.dumps(ligne, ensure_ascii=False) + "\n")


def cout(**valeurs):
    """Ajoute une ligne au journal des coûts."""
    DOSSIER_JOURNAL.mkdir(parents=True, exist_ok=True)
    nouveau = not FICHIER_COUTS.exists()
    with FICHIER_COUTS.open("a", encoding="utf-8", newline="") as f:
        ecrivain = csv.DictWriter(f, fieldnames=COLONNES_COUTS, delimiter=";")
        if nouveau:
            ecrivain.writeheader()
        ecrivain.writerow({c: valeurs.get(c, "") for c in COLONNES_COUTS})
