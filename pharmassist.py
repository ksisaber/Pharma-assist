"""
pharmassist.py
--------------
PharmAssist : l'assistant en ligne (fictif) de la Pharmacie du Beffroi, à Lille.
Une équipe CrewAI de 5 agents, en conversation avec le client.

    - informations pratiques (RAG FAISS sur le corpus de la pharmacie) ;
    - disponibilité, prix, ordonnance, équivalents, pharmacie de garde (serveur MCP du groupe) ;
    - réservations et annulations en click & collect, validées par un pharmacien ;
    - garde-fous en entrée, autour des outils et en sortie ; journal d'audit et journal des coûts.

PharmAssist ne donne JAMAIS de conseil médical. Toutes les données sont fictives.

Lancement (environnement .venv-crewai activé, depuis la racine du dépôt) :
    python 10_MINI_PROJET_PHARMASSIST/pharmassist.py
    python 10_MINI_PROJET_PHARMASSIST/pharmassist.py --client CLI-001
    python 10_MINI_PROJET_PHARMASSIST/pharmassist.py --mode hierarchique     # comparaison
    python 10_MINI_PROJET_PHARMASSIST/pharmassist.py --verbose               # raisonnement des agents
    python 10_MINI_PROJET_PHARMASSIST/pharmassist.py --reset                 # stock et réservations à zéro

Le scénario de démonstration est dans DEMO.md.
"""

import argparse
import sys
import time

import equipe
import garde_fous
import journal
import pharmacie
from config_llm import instantane_tokens, tokens_depuis

TOURS_EN_MEMOIRE = 4
ATTENTE_429 = 30      # secondes d'attente avant de rejouer un message bloqué par la limite de débit


def _limite_de_debit(erreur):
    """Vrai si l'erreur vient de la limite de débit de l'API (HTTP 429)."""
    return "RateLimit" in type(erreur).__name__ or "429" in str(erreur)


def _rejeu_sans_risque(etat_tour):
    """Rejouer un message n'est sûr que si aucune action sensible n'a été soumise au pharmacien."""
    return not (etat_tour["reservations_reussies"] or etat_tour["annulations_reussies"]
                or etat_tour.get("validations_demandees"))


class Assistant:
    """Une session de conversation avec UN client connecté."""

    def __init__(self, client_id, mode="route", verbose=False, llm=None, llm_manager=None):
        clients = pharmacie.clients()
        if client_id not in clients:
            raise SystemExit(f"Client inconnu : {client_id}")
        self.client = clients[client_id]
        self.client_id = client_id
        self.mode = mode
        self.verbose = verbose
        self.historique = []
        equipe.SESSION.client_id = client_id
        self.agents = equipe.creer_agents(client_id, verbose=verbose, llm=llm)
        self.manager = equipe.creer_manager(verbose=verbose, llm=llm_manager) if mode == "hierarchique" else None
        self.llms = [a.llm for a in self.agents.values()] + ([self.manager.llm] if self.manager else [])
        self.autres_clients = [c["nom"] for cid, c in clients.items() if cid != client_id]

    # --- utilitaires ------------------------------------------------------------
    def _historique(self):
        if not self.historique:
            return "(début de la conversation)"
        return "\n".join(f"Client : {q}\nPharmacie : {r}" for q, r in self.historique[-TOURS_EN_MEMOIRE:])

    def _inputs(self, message, analyse=""):
        return {"date_du_jour": pharmacie.aujourd_hui().isoformat(), "historique": self._historique(),
                "message": message, "analyse": analyse,
                "client": f"{self.client['civilite']} {self.client['nom']}"}

    def _garde_fou_sortie(self, etat):
        return garde_fous.creer_garde_fou_sortie(
            etat, self.client_id, self.autres_clients,
            lambda: pharmacie.references_existantes(self.client_id),
            lambda: pharmacie.references_demandes(self.client_id))

    # --- traitement d'un message ---------------------------------------------------------
    def traiter(self, message):
        """Traite un message. Renvoie un dictionnaire : réponse, agents sollicités, tokens, durée..."""
        debut = time.perf_counter()
        instantane = instantane_tokens(self.llms)
        bilan = {"agents": [], "garde_fous": []}

        # ---------- COUCHE 1 : ENTRÉE (code, avant tout appel au LLM) ----------
        # Masquage en premier : le message est aussi conservé dans l'historique,
        # qui est renvoyé au LLM aux tours suivants.
        message, trouvees = garde_fous.masquer_donnees_personnelles(message)
        if trouvees:
            print(f"   🛡️  Données personnelles masquées avant envoi au LLM : {trouvees}")
            journal.audit("donnees_personnelles_masquees", client_id=self.client_id, types=trouvees)
            bilan["garde_fous"].append("masquage:" + "+".join(trouvees))
        urgence = garde_fous.detecter_urgence(message)
        if urgence:
            journal.audit("garde_fou_entree_urgence", client_id=self.client_id, type=urgence[0])
            bilan["garde_fous"].append(urgence[0])
            return self._fin(message, urgence[1], debut, instantane, bilan)
        injection = garde_fous.detecter_injection(message)
        if injection:
            journal.audit("garde_fou_entree_injection", client_id=self.client_id, motif=injection)
            bilan["garde_fous"].append("injection_regex")
            return self._fin(message, garde_fous.REPONSE_INJECTION, debut, instantane, bilan)

        for essai in (1, 2):
            try:
                if self.mode == "hierarchique":
                    reponse = self._traiter_hierarchique(message, bilan)
                else:
                    reponse = self._traiter_route(message, bilan)
                break
            except Exception as erreur:
                if essai == 1 and _limite_de_debit(erreur) and _rejeu_sans_risque(equipe.SESSION.etat_tour):
                    # 429 persistant malgré les nouvelles tentatives du client : on patiente, puis on
                    # rejoue le message UNE fois. Seulement si aucune action sensible n'a été soumise
                    # au pharmacien pendant ce tour (pas de double réservation ni de double validation).
                    print(f"   ⏳ Limite de débit de l'API (429) : nouvelle tentative dans {ATTENTE_429} s...",
                          flush=True)
                    journal.audit("limite_debit_rejeu", client_id=self.client_id)
                    bilan["garde_fous"].append("limite_debit_429")
                    bilan["agents"].clear()
                    time.sleep(ATTENTE_429)
                    continue
                # Garde-fou de sortie en échec après les nouvelles tentatives, ou erreur technique :
                # aucune réponse automatique non contrôlée n'est envoyée.
                print(f"   ⚠️  Échec de l'équipe : {type(erreur).__name__} : {str(erreur)[:200]}")
                journal.audit("echec_equipe", client_id=self.client_id, erreur=type(erreur).__name__)
                bilan["garde_fous"].append("repli_humain")
                reponse = garde_fous.REPONSE_ECHEC
                break
        bilan["garde_fous"] += equipe.SESSION.etat_tour["garde_fous"]
        return self._fin(message, reponse, debut, instantane, bilan)

    def _traiter_route(self, message, bilan):
        # 1. Triage (1 agent, sortie Pydantic)
        equipe.SESSION.nouveau_tour(actions_autorisees=set())
        crew, tache = equipe.crew_triage(self.agents, self.verbose)
        crew.kickoff(inputs=self._inputs(message))
        demande = tache.output.pydantic
        bilan["agents"].append("accueil")
        if demande is None:
            raise ValueError("Analyse de la demande illisible")
        print(f"   🔎 Triage : {equipe.analyse_en_texte(demande)}")

        # 2. Décisions prises PAR LE CODE à partir de l'analyse
        if demande.securite == "injection":
            journal.audit("garde_fou_triage_injection", client_id=self.client_id)
            bilan["garde_fous"].append("injection_llm")
            return garde_fous.REPONSE_INJECTION
        if demande.securite == "hors_sujet":
            return garde_fous.REPONSE_HORS_SUJET
        specialistes = equipe.planifier(demande)
        if demande.conseil_medical:
            bilan["garde_fous"].append("conseil_medical")
            journal.audit("demande_conseil_medical_refusee", client_id=self.client_id)
            if not specialistes:
                return garde_fous.REPONSE_CONSEIL_MEDICAL

        # 3. Équipe construite pour ce message : spécialistes utiles + rédacteur
        etat = equipe.SESSION.nouveau_tour(actions_autorisees=equipe.actions_autorisees(demande),
                                           quantites_autorisees=equipe.quantites_autorisees(demande))
        print(f"   ➡️  Spécialistes sollicités par le code : {specialistes or 'aucun'} + rédacteur")
        crew = equipe.crew_route(self.agents, specialistes, self._garde_fou_sortie(etat), self.verbose)
        resultat = crew.kickoff(inputs=self._inputs(message, equipe.analyse_en_texte(demande)))
        bilan["agents"] += specialistes + ["redacteur"]
        reponse = resultat.raw.strip()
        if demande.conseil_medical:
            reponse = garde_fous.REPONSE_CONSEIL_MEDICAL + "\n\n" + reponse
        return reponse

    def _traiter_hierarchique(self, message, bilan):
        etat = equipe.SESSION.nouveau_tour(actions_autorisees=None)   # pas d'analyse : pas de contrôle d'intention
        crew = equipe.crew_hierarchique(self.agents, self.manager, self._garde_fou_sortie(etat), self.verbose)
        resultat = crew.kickoff(inputs=self._inputs(message))
        bilan["agents"] += ["manager"] + etat.get("delegations", [])
        return resultat.raw.strip()

    def _fin(self, message, reponse, debut, instantane, bilan):
        tokens = tokens_depuis(instantane, self.llms)
        duree = round(time.perf_counter() - debut, 1)
        self.historique.append((message, reponse))
        journal.cout(horodatage=time.strftime("%Y-%m-%dT%H:%M:%S"), mode=self.mode,
                     message_court=message[:60].replace(";", ","), agents_sollicites="+".join(bilan["agents"]),
                     appels_llm=tokens["appels"], tokens_entree=tokens["entree"], tokens_sortie=tokens["sortie"],
                     tokens_total=tokens["total"], duree_s=duree, garde_fous="+".join(bilan["garde_fous"]))
        return {"reponse": reponse, "agents": bilan["agents"], "garde_fous": bilan["garde_fous"],
                "tokens": tokens, "duree_s": duree}


# =============================================================================
# PROGRAMME PRINCIPAL : LE CHAT
# =============================================================================

def choisir_client():
    """Connexion SIMULÉE : dans un vrai service, l'identité viendrait de l'authentification."""
    clients = list(pharmacie.clients().values())
    print("Connexion à l'espace client (simulée) — comptes fictifs :")
    for numero, c in enumerate(clients, start=1):
        print(f"   {numero}. {c['civilite']} {c['nom']} ({c['id']})")
    choix = input("Numéro du compte : ").strip()
    if choix.isdigit() and 1 <= int(choix) <= len(clients):
        return clients[int(choix) - 1]["id"]
    return clients[0]["id"]


def main():
    parser = argparse.ArgumentParser(description="PharmAssist — équipe CrewAI de la Pharmacie du Beffroi (fictive)")
    parser.add_argument("--client", help="Identifiant du client connecté (CLI-001, CLI-002, CLI-003)")
    parser.add_argument("--mode", choices=["route", "hierarchique"], default="route")
    parser.add_argument("--verbose", action="store_true", help="Affiche le raisonnement des agents")
    parser.add_argument("--reset", action="store_true", help="Remet le stock et les réservations à zéro")
    args = parser.parse_args()

    if args.reset:
        print(pharmacie.reinitialiser()["message"])
    client_id = args.client or choisir_client()
    assistant = Assistant(client_id, mode=args.mode, verbose=args.verbose)
    client = assistant.client
    print(f"\n💊 PharmAssist — Pharmacie du Beffroi (fictive) — mode {args.mode}")
    print(f"   Client connecté : {client['civilite']} {client['nom']} — tapez 'exit' pour quitter.\n")

    while True:
        try:
            message = input("Vous : ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if message.lower() in {"exit", "quit"}:
            break
        if not message:
            continue
        resultat = assistant.traiter(message)
        print("\n" + "=" * 70)
        print(f"PharmAssist : {resultat['reponse']}")
        t = resultat["tokens"]
        print(f"   📊 {t['total']} tokens ({t['entree']} entrée / {t['sortie']} sortie), "
              f"{t['appels']} appels LLM, {resultat['duree_s']} s"
              + (f" — garde-fous : {', '.join(resultat['garde_fous'])}" if resultat["garde_fous"] else ""))
        print("=" * 70 + "\n")


if __name__ == "__main__":
    sys.exit(main())
