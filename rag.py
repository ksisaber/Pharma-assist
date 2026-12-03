"""
rag.py
------
Recherche documentaire (RAG) dans le corpus de la pharmacie (dossier documents/), avec FAISS.

Même principe que l'étape 08 du cours :
    1. découper les documents Markdown en morceaux, un par section « ## »
    2. transformer les morceaux en vecteurs (embeddings)
    3. les ranger dans un index FAISS (produit scalaire sur vecteurs normalisés = cosinus)
    4. retrouver les k morceaux les plus proches d'une question

Ajout du projet : DEUX index sont construits.
    - « nvidia » : embeddings sémantiques de l'API NVIDIA (index principal) ;
    - « local »  : vecteurs de n-grammes de caractères calculés sur la machine, sans API.
Si l'API d'embedding ne répond pas pendant la démonstration (503, délai dépassé),
la recherche bascule automatiquement sur l'index local : dégradation gracieuse,
moins précise mais sans interruption du service.

Construire les index à l'avance (recommandé) :
    python 10_MINI_PROJET_PHARMASSIST/indexer_documents.py
"""

import hashlib
import json
import os
import re
import time
import unicodedata
from pathlib import Path

import faiss
import numpy as np
from dotenv import load_dotenv

load_dotenv()

DOSSIER = Path(__file__).parent
DOSSIER_DOCUMENTS = DOSSIER / "documents"
DOSSIER_INDEX = DOSSIER / "index_faiss"
FICHIER_MORCEAUX = DOSSIER_INDEX / "morceaux.json"

MODELE_EMBEDDING = os.getenv("NVIDIA_EMBEDDING_MODEL", "nvidia/nemotron-3.5-embed-1b")
BACKEND = os.getenv("PHARMASSIST_RAG_BACKEND", "auto")   # auto | nvidia | local
TAILLE_MAX_MORCEAU = 1000
TAILLE_LOT = 16
PAUSE_ENTRE_LOTS = 1
DIMENSION_LOCALE = 4096


# --- 1. Découpage -------------------------------------------------------------------
def regrouper_phrases(texte, taille_max):
    """Découpe un texte en morceaux d'au plus taille_max caractères, sans couper de phrase."""
    parties, courante = [], ""
    for phrase in re.split(r"(?<=[.!?])\s+", texte):
        if courante and len(courante) + 1 + len(phrase) > taille_max:
            parties.append(courante)
            courante = phrase
        else:
            courante = f"{courante} {phrase}".strip()
    if courante:
        parties.append(courante)
    return parties


def decouper_documents():
    """Un morceau par section « ## » (redécoupée si elle dépasse TAILLE_MAX_MORCEAU)."""
    morceaux = []
    for fichier in sorted(DOSSIER_DOCUMENTS.glob("*.md")):
        lignes = fichier.read_text(encoding="utf-8").splitlines()
        titre = lignes[0].lstrip("# ").strip() if lignes else fichier.stem
        section, contenu = None, []

        def ajouter():
            texte = " ".join(l for l in contenu if l.strip())
            if section and texte:
                for partie in regrouper_phrases(texte, TAILLE_MAX_MORCEAU):
                    morceaux.append({"source": fichier.name, "section": section,
                                     "texte": f"{titre} — {section}\n{partie}"})

        for ligne in lignes[1:]:
            if ligne.startswith("## "):
                ajouter()
                section, contenu = ligne[3:].strip(), []
            else:
                contenu.append(ligne)
        ajouter()
    return morceaux


# --- 2a. Embeddings NVIDIA (sémantiques) ---------------------------------------------------
def embedder_nvidia(textes, type_entree):
    """Vecteurs de l'API NVIDIA. type_entree : 'passage' (documents) ou 'query' (questions)."""
    from openai import OpenAI   # import local : l'index de secours n'en a pas besoin

    client = OpenAI(base_url=os.getenv("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1"),
                    api_key=os.getenv("NVIDIA_API_KEY"), timeout=60, max_retries=2)
    vecteurs = []
    for numero, debut in enumerate(range(0, len(textes), TAILLE_LOT)):
        if numero:
            time.sleep(PAUSE_ENTRE_LOTS)
        reponse = client.embeddings.create(
            model=MODELE_EMBEDDING, input=textes[debut:debut + TAILLE_LOT], encoding_format="float",
            extra_body={"input_type": type_entree, "truncate": "END"},
        )
        vecteurs.extend(e.embedding for e in reponse.data)
    vecteurs = np.array(vecteurs, dtype="float32")
    faiss.normalize_L2(vecteurs)
    return vecteurs


# --- 2b. Embeddings locaux (secours, sans API) ------------------------------------------
def _normaliser(texte):
    texte = unicodedata.normalize("NFD", texte.lower())
    return "".join(c for c in texte if unicodedata.category(c) != "Mn")


def embedder_local(textes, type_entree=None):
    """Sac de n-grammes de caractères (3 à 5) haché dans DIMENSION_LOCALE cases.

    Pas de sens profond (synonymes mal gérés), mais rapide, gratuit, déterministe,
    et suffisant pour retrouver une section qui partage des mots avec la question.
    """
    vecteurs = np.zeros((len(textes), DIMENSION_LOCALE), dtype="float32")
    for i, texte in enumerate(textes):
        for mot in re.findall(r"[a-z0-9]+", _normaliser(texte)):
            mot = f" {mot} "
            for n in (3, 4, 5):
                for j in range(len(mot) - n + 1):
                    case = int(hashlib.md5(mot[j:j + n].encode()).hexdigest()[:8], 16) % DIMENSION_LOCALE
                    vecteurs[i, case] += 1.0
    vecteurs = np.log1p(vecteurs)        # atténue les n-grammes très fréquents
    faiss.normalize_L2(vecteurs)
    return vecteurs


EMBEDDERS = {"nvidia": embedder_nvidia, "local": embedder_local}


# --- 3. Index FAISS --------------------------------------------------------------------
def _fichier_index(backend):
    return DOSSIER_INDEX / f"index_{backend}.faiss"


def construire_index(backends=("local", "nvidia")):
    """Construit et sauvegarde les index demandés. Renvoie {backend: nombre de vecteurs ou erreur}."""
    morceaux = decouper_documents()
    if not morceaux:
        raise FileNotFoundError(f"Aucun document Markdown dans {DOSSIER_DOCUMENTS}.")
    DOSSIER_INDEX.mkdir(exist_ok=True)
    FICHIER_MORCEAUX.write_text(json.dumps(morceaux, indent=2, ensure_ascii=False), encoding="utf-8")
    bilan = {}
    for backend in backends:
        try:
            vecteurs = EMBEDDERS[backend]([m["texte"] for m in morceaux], "passage")
        except Exception as erreur:   # API indisponible, clé absente...
            bilan[backend] = f"échec : {type(erreur).__name__} : {erreur}"
            continue
        index = faiss.IndexFlatIP(vecteurs.shape[1])
        index.add(vecteurs)
        faiss.write_index(index, str(_fichier_index(backend)))
        bilan[backend] = f"{index.ntotal} vecteurs de {index.d} dimensions"
    return bilan


# --- 4. Recherche ------------------------------------------------------------------------
_index = {}
_morceaux = None
_nvidia_hors_service = False   # après un échec, on ne réessaie plus l'API pendant la session


def _charger(backend):
    global _morceaux
    if backend not in _index:
        if not _fichier_index(backend).exists():
            construire_index(backends=(backend,))
        if not _fichier_index(backend).exists():
            raise FileNotFoundError(f"Index {backend} indisponible.")
        _index[backend] = faiss.read_index(str(_fichier_index(backend)))
    if _morceaux is None:
        _morceaux = json.loads(FICHIER_MORCEAUX.read_text(encoding="utf-8"))
    return _index[backend]


def _chercher(backend, question, k):
    index = _charger(backend)
    scores, positions = index.search(EMBEDDERS[backend]([question], "query"), k)
    return [{**_morceaux[p], "score": round(float(s), 3), "index": backend}
            for s, p in zip(scores[0], positions[0]) if p != -1]


def rechercher(question, k=3):
    """Les k morceaux les plus proches de la question. Bascule sur l'index local si l'API échoue."""
    global _nvidia_hors_service
    if BACKEND == "local" or (BACKEND == "auto" and _nvidia_hors_service):
        return _chercher("local", question, k)
    try:
        return _chercher("nvidia", question, k)
    except Exception as erreur:
        if BACKEND == "nvidia":
            raise
        _nvidia_hors_service = True
        print(f"   ⚠️  RAG : API d'embedding indisponible ({type(erreur).__name__}), "
              "bascule sur l'index local de secours.", flush=True)
        return _chercher("local", question, k)


if __name__ == "__main__":
    for question in ["Acceptez-vous les chèques ?", "Combien de temps ma commande est-elle gardée ?",
                     "Puis-je rapporter mes vieux médicaments ?"]:
        print(f"\n? {question}")
        for r in rechercher(question):
            print(f"   [{r['score']:.3f} | {r['index']}] {r['source']} — {r['section']}")
