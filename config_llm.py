"""
config_llm.py
-------------
Modèles utilisés par les agents (API NVIDIA, compatible OpenAI, via le connecteur
"openai/" de CrewAI). Même configuration que l'étape 09 du cours ; le fichier .env
à la racine du dépôt est utilisé tel quel.

    llm_agents      : agents spécialisés (température 0, raisonnement court)
    llm_superviseur : manager du mode hiérarchique (NVIDIA_THINKING_MODEL s'il est défini)

Mesure des tokens : le compteur d'un objet LLM est CUMULATIF et partagé par tous les
agents qui l'utilisent. Crew.token_usage additionne ce compteur une fois par agent :
avec plusieurs agents sur le même LLM, le total est surestimé. On mesure donc nous-mêmes
la différence avant / après sur chaque LLM distinct (instantane_tokens / tokens_depuis).
"""

import logging
import os

from dotenv import find_dotenv, load_dotenv

# .env cherché à partir du dossier de ce fichier, puis à partir du dossier courant : le
# mini-projet peut ainsi être rangé hors du dépôt du cours, à condition de le lancer depuis
# la racine du dépôt (là où se trouve le .env). Les variables déjà définies ne sont pas écrasées.
load_dotenv()
load_dotenv(find_dotenv(usecwd=True))

# CrewAI avertit à chaque résultat d'outil qu'il estime sa taille (1 token ≈ 4 caractères) pour
# le contrôle de débordement du contexte. Les tokens comptés dans le journal, eux, viennent de
# l'API. Ce message n'apporte rien pendant une démonstration : on ne garde que les erreurs.
logging.getLogger("crewai.llms.base_llm").setLevel(logging.ERROR)

# Télémétrie CrewAI désactivée (à faire avant d'importer crewai)
os.environ.setdefault("CREWAI_DISABLE_TELEMETRY", "true")
os.environ.setdefault("OTEL_SDK_DISABLED", "true")

from crewai import LLM  # noqa: E402

URL_API = os.getenv("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1")
CLE_API = os.getenv("NVIDIA_API_KEY")
MODELE = os.getenv("NVIDIA_MODEL", "nvidia/nemotron-3.5-super-vl-120b-a12b")
MODELE_SUPERVISEUR = os.getenv("NVIDIA_THINKING_MODEL") or MODELE
EFFORT = os.getenv("NVIDIA_REASONING_EFFORT", "low")

MAX_RPM = 30                 # limite de l'API gratuite
NOUVELLES_TENTATIVES = 6     # 429 / erreurs réseau : le client réessaie avec une attente croissante (~25 s)
FENETRE_CONTEXTE = 32000

llm_agents = LLM(
    model=f"openai/{MODELE}", base_url=URL_API, api_key=CLE_API,
    temperature=0, max_tokens=2048, reasoning_effort=EFFORT, timeout=120, max_retries=NOUVELLES_TENTATIVES,
    context_window_size=FENETRE_CONTEXTE,
)

llm_superviseur = LLM(
    model=f"openai/{MODELE_SUPERVISEUR}", base_url=URL_API, api_key=CLE_API,
    temperature=0, max_tokens=4096, reasoning_effort="medium", timeout=180, max_retries=NOUVELLES_TENTATIVES,
    context_window_size=FENETRE_CONTEXTE,
)


# --- Mesure exacte des tokens -------------------------------------------------------
def _compteurs(llm):
    try:
        u = llm.get_token_usage_summary()
        return {"entree": u.prompt_tokens, "sortie": u.completion_tokens,
                "total": u.total_tokens, "appels": u.successful_requests}
    except Exception:
        return {"entree": 0, "sortie": 0, "total": 0, "appels": 0}


def instantane_tokens(llms):
    """Photographie des compteurs de chaque LLM distinct."""
    return {id(llm): _compteurs(llm) for llm in {id(l): l for l in llms}.values()}


def tokens_depuis(instantane, llms):
    """Tokens consommés depuis l'instantané, sommés sur les LLM distincts."""
    bilan = {"entree": 0, "sortie": 0, "total": 0, "appels": 0}
    for llm in {id(l): l for l in llms}.values():
        avant = instantane.get(id(llm), {"entree": 0, "sortie": 0, "total": 0, "appels": 0})
        apres = _compteurs(llm)
        for cle in bilan:
            bilan[cle] += apres[cle] - avant[cle]
    return bilan
