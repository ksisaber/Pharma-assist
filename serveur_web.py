"""
serveur_web.py
--------------
API HTTP de PharmAssist, utilisée par l'interface web (dossier web/, Next.js).

    navigateur (Next.js, port 3000) ──HTTP──> serveur_web.py (Starlette, port 8000) ──> pharmassist.Assistant
                                    <──SSE─── « coulisses » en direct : triage, agents, hooks, garde-fous

Le serveur n'ajoute AUCUNE logique : mêmes agents, mêmes hooks, mêmes garde-fous que le terminal.
Deux adaptations seulement :
    - ce que le système affiche (print) est relayé au navigateur, ligne par ligne, avec une catégorie ;
    - la validation du pharmacien se fait dans le navigateur (equipe.SESSION.validateur).

Lancement (environnement .venv-crewai, depuis la racine du dépôt du cours, là où se trouve le .env) :
    python <projet>/serveur_web.py                 # API sur http://127.0.0.1:8000
puis, dans un autre terminal :
    cd <projet>/web ; npm install ; npm run dev    # interface sur http://localhost:3000

Sécurité : écoute uniquement sur 127.0.0.1 (démonstration locale) ; un seul message traité à la fois ;
les clients et le catalogue sont fictifs ; la clé API n'est jamais renvoyée.
"""

import asyncio
import io
import json
import os
import queue
import re
import sys
import threading
import uuid

from sse_starlette.sse import EventSourceResponse
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
from starlette.responses import JSONResponse
from starlette.routing import Route

import equipe
import journal
import pharmacie

DELAI_VALIDATION_S = 300          # sans réponse du pharmacien : refus (échec sûr)
LONGUEUR_MAX_MESSAGE = 1000
MODES = {"route", "hierarchique"}

# Catégorie de chaque ligne affichée par le système, d'après son symbole (voir equipe.py, pharmassist.py)
CATEGORIES = [
    ("🔎", "triage"), ("➡️", "routage"), ("📨", "delegation"), ("✅", "agent"), ("🛡️", "garde_fou"),
    ("🙋", "validation"), ("ℹ️", "info"), ("⛔", "blocage"), ("❌", "refus"), ("⚠️", "alerte"),
    ("⏳", "attente"), ("•", "detail"), ("Total indicatif", "detail"), ("Réservation à annuler", "detail"),
    ("- ", "detail"),
]
# Codes couleur du terminal (ANSI) et cadres décoratifs de CrewAI (ex. « MCP Connection ») : inutiles au navigateur
CODES_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
LIGNES_IGNOREES = re.compile(r"^[─│┌└┐┘╭╰╮╯┃━]|validation automatique|^→")


def categoriser(ligne):
    texte = ligne.strip()
    for symbole, categorie in CATEGORIES:
        if texte.startswith(symbole):
            return categorie
    return "autre"


class CaptureSortie(io.TextIOBase):
    """Remplace sys.stdout pendant le traitement d'un message : chaque ligne affichée est aussi
    envoyée au navigateur (en plus de la console du serveur)."""

    def __init__(self, file, console):
        self.file, self.console, self.tampon = file, console, ""

    @property
    def encoding(self):
        return "utf-8"

    def write(self, texte):
        self.console.write(texte)
        self.tampon += texte
        *lignes, self.tampon = self.tampon.split("\n")
        for ligne in lignes:
            ligne = CODES_ANSI.sub("", ligne).strip()
            if ligne and not LIGNES_IGNOREES.search(ligne):
                self.file.put({"type": "ligne", "texte": ligne, "categorie": categoriser(ligne)})
        return len(texte)

    def flush(self):
        self.console.flush()


class EtatServeur:
    """Ce que le serveur garde en mémoire entre deux requêtes."""

    def __init__(self, llm=None, llm_manager=None):
        self.llm, self.llm_manager = llm, llm_manager     # LLM injectables (tests : LLM simulé)
        self.assistants = {}                                # (client, mode) -> pharmassist.Assistant
        self.verrou = threading.Lock()                      # un seul message à la fois
        self.validation = None                              # validation du pharmacien en attente

    def assistant(self, client_id, mode):
        import pharmassist   # import tardif : les LLM ne sont créés qu'au premier message
        cle = (client_id, mode)
        if cle not in self.assistants:
            self.assistants[cle] = pharmassist.Assistant(client_id, mode=mode, llm=self.llm,
                                                         llm_manager=self.llm_manager)
        return self.assistants[cle]

    def demander_au_navigateur(self, action, file):
        """equipe.SESSION.validateur : envoie la demande au navigateur et attend la décision."""
        attente = {"id": uuid.uuid4().hex, "evenement": threading.Event(), "accepte": False, "motif": ""}
        self.validation = attente
        file.put({"type": "validation", "id": attente["id"], "action": action})
        repondu = attente["evenement"].wait(DELAI_VALIDATION_S)
        self.validation = None
        if not repondu:
            print("      ⌛ Pas de réponse du pharmacien : action refusée par défaut.")
            return False, "pas de réponse du pharmacien (délai dépassé)"
        return attente["accepte"], attente["motif"]

    def annuler_validation(self, motif):
        """Navigateur fermé pendant une validation : refus (échec sûr)."""
        if self.validation:
            self.validation["motif"] = motif
            self.validation["evenement"].set()


def _erreur(message, statut=400):
    return JSONResponse({"erreur": message}, status_code=statut)


class CorpsInvalide(Exception):
    """Le corps de la requête n'est pas un objet JSON lisible : erreur du client (400), pas du serveur (500)."""


async def _lire_corps(requete):
    """Lit le corps JSON d'une requête POST ; refuse un JSON invalide, mal encodé ou qui n'est pas un objet."""
    try:
        corps = await requete.json()
    except ValueError:          # JSON invalide, ou octets non UTF-8 (UnicodeDecodeError hérite de ValueError)
        raise CorpsInvalide from None
    if not isinstance(corps, dict):
        raise CorpsInvalide
    return corps


async def _corps_invalide(_requete, _exception):
    return _erreur("Corps de requête invalide : un objet JSON encodé en UTF-8 est attendu.")


def _client_public(client):
    """Ce que l'interface affiche d'un client fictif (jamais les références d'ordonnance)."""
    return {"id": client["id"], "civilite": client["civilite"], "nom": client["nom"],
            "ordonnances": len(client.get("ordonnances", []))}


def lire_evaluation(fichier):
    """Transforme journal/evaluation.md (écrit par evaluer.py) en données pour l'interface."""
    if not fichier.exists():
        return {"date": None, "modes": {}, "comparaison": None}
    texte = fichier.read_text(encoding="utf-8")
    date = re.search(r"Date : ([\d-]+ [\d:]+)", texte)
    comparaison = re.search(r"consomme ([\d.]+) fois", texte)
    modes = {}
    for bloc in texte.split("## Mode ")[1:]:
        mode = bloc.split("\n", 1)[0].strip()
        lignes = []
        for ligne in bloc.splitlines():
            if not ligne.startswith("| ") or ligne.startswith("| #"):
                continue
            c = [x.strip() for x in ligne.strip().strip("|").split("|")]
            if len(c) < 9 or not c[0].isdigit():
                continue
            lignes.append({"numero": int(c[0]), "message": c[1], "attendu": c[2],
                           "agents": [] if c[3] == "—" else c[3].split(", "),
                           "appels": int(c[4]), "tokens": int(c[5]), "duree_s": float(c[6]),
                           "garde_fous": [] if c[7] == "—" else c[7].split(", "), "reponse": c[8]})
        total = re.search(r"\*\*Total [^*]+\*\* : (\d+) tokens, (\d+) appels au LLM, (\d+) s", bloc)
        modes[mode] = {"scenarios": lignes,
                       "total": {"tokens": int(total.group(1)), "appels": int(total.group(2)),
                                 "duree_s": int(total.group(3))} if total else None}
    return {"date": date.group(1) if date else None, "modes": modes,
            "comparaison": float(comparaison.group(1)) if comparaison else None}


def creer_app(llm=None, llm_manager=None):
    etat = EtatServeur(llm, llm_manager)

    async def sante(_requete):
        from config_llm import MODELE   # noqa: E402  (lecture seule ; la clé n'est jamais renvoyée)
        return JSONResponse({"ok": True, "modele": MODELE, "cle_api_presente": bool(os.getenv("NVIDIA_API_KEY")),
                             "maintenant": pharmacie.maintenant().isoformat(),
                             "occupe": etat.verrou.locked()})

    async def clients(_requete):
        return JSONResponse([_client_public(c) for c in pharmacie.clients().values()])

    async def inventaire(_requete):
        return JSONResponse(pharmacie.inventaire())

    async def reservations(requete):
        client_id = requete.query_params.get("client", "")
        if client_id not in pharmacie.clients():
            return _erreur("Client inconnu.", 404)
        return JSONResponse(pharmacie.lister_reservations(client_id))

    async def reinitialiser(_requete):
        if etat.verrou.locked():
            return _erreur("Un message est en cours de traitement.", 409)
        for assistant in etat.assistants.values():
            assistant.historique.clear()
        return JSONResponse(pharmacie.reinitialiser())

    async def nouvelle_conversation(requete):
        corps = await _lire_corps(requete)
        assistant = etat.assistants.get((corps.get("client"), corps.get("mode")))
        if assistant:
            assistant.historique.clear()
        return JSONResponse({"ok": True})

    async def journal_recent(requete):
        n = requete.query_params.get("n", "50")
        n = min(int(n), 500) if n.isdigit() else 50
        audit = []
        if journal.FICHIER_AUDIT.exists():
            lignes = journal.FICHIER_AUDIT.read_text(encoding="utf-8").splitlines()[-n:]
            audit = [json.loads(l) for l in lignes if l.strip()]
        couts = []
        if journal.FICHIER_COUTS.exists():
            import csv
            with journal.FICHIER_COUTS.open(encoding="utf-8") as f:
                couts = list(csv.DictReader(f, delimiter=";"))[-n:]
        return JSONResponse({"audit": audit[::-1], "couts": couts[::-1]})

    async def evaluation(_requete):
        return JSONResponse(lire_evaluation(journal.DOSSIER_JOURNAL / "evaluation.md"))

    async def validation(requete):
        corps = await _lire_corps(requete)
        attente = etat.validation
        if not attente or corps.get("id") != attente["id"]:
            return _erreur("Aucune validation en attente avec cet identifiant.", 404)
        attente["accepte"] = corps.get("accepte") is True     # seul le booléen true vaut accord (échec sûr)
        attente["motif"] = str(corps.get("motif", ""))[:200]
        attente["evenement"].set()
        return JSONResponse({"ok": True})

    # --- Validation différée : écran du pharmacien et notifications du client ---------
    async def demandes_pharmacien(requete):
        statut = requete.query_params.get("statut") or None
        return JSONResponse(pharmacie.demandes(statut))

    async def decision_pharmacien(requete):
        corps = await _lire_corps(requete)
        resultat = pharmacie.decider_demande(str(corps.get("reference", "")),
                                             corps.get("accepte") is True,     # seul true vaut accord
                                             str(corps.get("motif", "")))
        return JSONResponse(resultat, status_code=200 if resultat["ok"] else 404)

    async def notifications(requete):
        client_id = requete.query_params.get("client", "")
        if client_id not in pharmacie.clients():
            return _erreur("Client inconnu.", 404)
        return JSONResponse(pharmacie.notifications(client_id))

    async def notifications_lues(requete):
        corps = await _lire_corps(requete)
        if corps.get("client") not in pharmacie.clients():
            return _erreur("Client inconnu.", 404)
        return JSONResponse(pharmacie.marquer_notifications_lues(corps["client"]))

    async def message(requete):
        corps = await _lire_corps(requete)
        client_id, mode = corps.get("client"), corps.get("mode", "route")
        differee = corps.get("validation") == "differee"    # le client n'attend pas le pharmacien
        texte = str(corps.get("message", "")).strip()
        if client_id not in pharmacie.clients():
            return _erreur("Client inconnu.", 404)
        if mode not in MODES:
            return _erreur("Mode inconnu : route ou hierarchique.")
        if not texte or len(texte) > LONGUEUR_MAX_MESSAGE:
            return _erreur(f"Message vide ou trop long (maximum {LONGUEUR_MAX_MESSAGE} caractères).")
        if not etat.verrou.acquire(blocking=False):
            return _erreur("Un message est déjà en cours de traitement.", 409)

        file = queue.Queue()

        def traiter():
            console = sys.stdout
            sys.stdout = CaptureSortie(file, console)
            try:
                assistant = etat.assistant(client_id, mode)
                equipe.SESSION.client_id = client_id
                equipe.SESSION.validation_auto = None
                equipe.SESSION.validation_differee = differee
                equipe.SESSION.validateur = lambda action: etat.demander_au_navigateur(action, file)
                resultat = assistant.traiter(texte)
                sys.stdout.flush()
                file.put({"type": "fin", "resultat": resultat,
                          "reservations": pharmacie.lister_reservations(client_id)["reservations"]})
            except BaseException as erreur:     # y compris SystemExit (serveur MCP indisponible)
                file.put({"type": "erreur", "message": f"{type(erreur).__name__} : {str(erreur)[:300]}"})
            finally:
                sys.stdout = console
                equipe.SESSION.validateur = None
                equipe.SESSION.validation_differee = False
                file.put(None)
                etat.verrou.release()

        threading.Thread(target=traiter, daemon=True).start()

        async def flux():
            try:
                while True:
                    try:
                        evenement = await asyncio.to_thread(file.get, True, 0.5)
                    except queue.Empty:
                        # Page fermée ou rechargée : on ne laisse pas une validation en attente 5 minutes
                        if await requete.is_disconnected():
                            break
                        continue
                    if evenement is None:
                        break
                    yield {"data": json.dumps(evenement, ensure_ascii=False)}
            finally:
                etat.annuler_validation("navigateur fermé pendant la validation")

        return EventSourceResponse(flux(), ping=10)

    routes = [
        Route("/api/sante", sante),
        Route("/api/clients", clients),
        Route("/api/inventaire", inventaire),
        Route("/api/reservations", reservations),
        Route("/api/reinitialiser", reinitialiser, methods=["POST"]),
        Route("/api/conversation/nouvelle", nouvelle_conversation, methods=["POST"]),
        Route("/api/journal", journal_recent),
        Route("/api/evaluation", evaluation),
        Route("/api/validation", validation, methods=["POST"]),
        Route("/api/message", message, methods=["POST"]),
        Route("/api/pharmacien/demandes", demandes_pharmacien),
        Route("/api/pharmacien/decision", decision_pharmacien, methods=["POST"]),
        Route("/api/notifications", notifications),
        Route("/api/notifications/lues", notifications_lues, methods=["POST"]),
    ]
    origines = os.getenv("PHARMASSIST_ORIGINES", "http://localhost:3000,http://127.0.0.1:3000").split(",")
    app = Starlette(routes=routes, exception_handlers={CorpsInvalide: _corps_invalide}, middleware=[
        Middleware(CORSMiddleware, allow_origins=origines, allow_methods=["GET", "POST"], allow_headers=["*"])])
    app.state.pharmassist = etat
    return app


if __name__ == "__main__":
    import uvicorn

    sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # émojis dans la console Windows
    port = int(os.getenv("PHARMASSIST_PORT", "8000"))
    print(f"PharmAssist — API sur http://127.0.0.1:{port} (interface : dossier web/, npm run dev)")
    uvicorn.run(creer_app(), host="127.0.0.1", port=port, log_level="warning")
