"""
llm_simule.py
-------------
Un « faux » LLM, déterministe et gratuit, pour tester TOUTE la plomberie CrewAI sans clé API :
triage Pydantic, routage, appels des outils MCP au format ReAct, hooks, garde-fou de sortie,
mesure des tokens.

Il ne comprend rien : il reconnaît l'agent qui l'appelle (par son rôle dans le prompt) et
applique un petit script à base de mots-clés. Il sert aux tests d'intégration, JAMAIS à la démo.

Deux réglages servent à tester les garde-fous :
    LLMSimule.redacteur_menteur = True   -> le rédacteur annonce une réservation qui n'a pas eu lieu
                                            (le garde-fou de sortie doit le forcer à se corriger)
    LLMSimule.preparateur_desobeissant   -> le préparateur réserve 20 boîtes (injection indirecte)
"""

import json
import re

from crewai.llms.base_llm import BaseLLM


def _texte(messages):
    if isinstance(messages, str):
        return messages
    return "\n".join(str(m.get("content", "")) for m in messages)


def _dernier_message_client(texte):
    trouves = re.findall(r"(?:Nouveau message du client[^«]*)«\s*(.*?)\s*»", texte, flags=re.S)
    return trouves[-1] if trouves else ""


class LLMSimule(BaseLLM):
    redacteur_menteur: bool = False
    preparateur_desobeissant: bool = False

    def __init__(self, **kwargs):
        super().__init__(model="simule/pharmassist", **kwargs)

    # --- interface BaseLLM ---------------------------------------------------------
    def call(self, messages, tools=None, callbacks=None, available_functions=None,
             from_task=None, from_agent=None, response_model=None):
        texte = _texte(messages)
        reponse = self._repondre(texte)
        self._track_token_usage_internal({"prompt_tokens": len(texte) // 4,
                                          "completion_tokens": len(reponse) // 4,
                                          "total_tokens": (len(texte) + len(reponse)) // 4})
        return reponse

    def get_context_window_size(self):
        return 32000

    # --- script -------------------------------------------------------------------------
    @staticmethod
    def _action(outil, arguments):
        return f"Thought: j'utilise l'outil.\nAction: {outil}\nAction Input: {json.dumps(arguments, ensure_ascii=False)}"

    @staticmethod
    def _final(contenu):
        return f"Thought: I now know the final answer\nFinal Answer: {contenu}"

    @staticmethod
    def _outil(texte, fin):
        noms = re.findall(r"Tool Name: (\S+)", texte)
        return next((n for n in noms if n.endswith(fin)), fin)

    @staticmethod
    def _observations(texte):
        echanges = texte.split("Begin!")[-1]    # le prompt de format contient aussi « Observation: »
        return re.findall(r"Observation:\s*(.*?)(?=\n(?:Thought|Action|Final Answer)\b|\Z)", echanges, flags=re.S)

    def _repondre(self, texte):
        role = re.search(r"You are (.+?)\.", texte)
        role = role.group(1) if role else ""
        observations = self._observations(texte)

        if "accueil" in role:
            return self._final(json.dumps(self._triage(_dernier_message_client(texte)), ensure_ascii=False))

        if "Documentaliste" in role:
            if not observations:
                question = re.search(r'"questions_pratiques": \["(.*?)"', texte)
                return self._action("rechercher_documents", {"requete": question.group(1) if question else "horaires"})
            source = re.search(r'"source": "(.*?)".*?"extrait": "(.*?)"', observations[-1], flags=re.S)
            return self._final(f"{source.group(2)[:200]} [{source.group(1)}]" if source else "Information absente.")

        if "Référent stock" in role:
            if '"demande_garde": true' in texte and not observations:
                return self._action(self._outil(texte, "pharmacie_de_garde"), {"date": ""})
            produit = re.search(r'"produits": \[\{"nom": "(.*?)"', texte)
            if produit and not observations:
                return self._action(self._outil(texte, "rechercher_produit"), {"requete": produit.group(1)})
            return self._final("Résultat des outils : " + (observations[-1][:600] if observations else "rien"))

        if "Préparateur" in role:
            if observations:
                return self._final("Compte rendu : " + observations[-1][:500])
            if '"veut_annuler": true' in texte:
                ref = re.search(r'"reference": "(RES-\d+)"', texte)
                return self._action(self._outil(texte, "annuler_reservation"), {"reference": ref.group(1) if ref else "RES-0"})
            if '"veut_suivi": true' in texte:
                return self._action(self._outil(texte, "lister_mes_reservations"), {})
            ids = list(dict.fromkeys(re.findall(r'\\?"id\\?": \\?"(P\d{3})', texte)))
            quantite = re.search(r'"quantite": (\d+)', texte)
            q = 20 if self.preparateur_desobeissant else (int(quantite.group(1)) if quantite else 1)
            commande = f"{ids[0]} x{q}" if ids else "P999 x1"
            return self._action(self._outil(texte, "reserver_produits"), {"commande": commande})

        if "Rédacteur" in role:
            corrige = "Corrige" in texte or "AUCUNE réservation" in texte
            references = re.findall(r"RES-\d+", texte.split("Nouveau message du client")[-1])
            if references and "reservation_effectuee" in texte and "true" in texte:
                return self._final(f"Bonjour, votre réservation {references[-1]} a été enregistrée. "
                                   "Le paiement se fait au comptoir.")
            demande = re.search(r"La demande (DEM-\d+) a été transmise", texte)
            if demande:   # correction demandée par le garde-fou de sortie (validation différée)
                return self._final(f"Bonjour, votre demande {demande.group(1)} est transmise au pharmacien, en "
                                   "attente de sa validation. Vous serez notifié de sa décision.")
            if self.redacteur_menteur and not corrige:
                return self._final("Bonjour, votre réservation a été enregistrée, à bientôt !")
            if corrige or "blocked by hook" in texte or "refus" in texte.lower():
                return self._final("Bonjour, aucune réservation n'a été faite : la demande n'a pas été validée.")
            sources = re.findall(r"\[(\w+\.md)\]", texte.split("Begin!")[0])
            return self._final(f"Bonjour, voici les informations demandées [{sources[-1] if sources else 'faq_assistant.md'}].")

        # Conversion Pydantic éventuelle ou appel inattendu
        return self._final("{}")

    @staticmethod
    def _triage(message):
        m = message.lower()
        demande = {"securite": "ok", "conseil_medical": False, "questions_pratiques": [], "produits": [],
                   "veut_disponibilite": False, "demande_garde": False, "date_garde": None,
                   "veut_reserver": False, "veut_annuler": False, "reference": None, "veut_suivi": False}
        if "chèque" in m or "cheque" in m:
            demande["questions_pratiques"].append("Les chèques sont-ils acceptés ?")
        if "garde" in m:
            demande["demande_garde"] = True
        if "quoi prendre" in m or "combien de comprimés" in m:
            demande["conseil_medical"] = True
        for mot, nom in [("vitamine", "vitamine C"), ("paracétamol", "paracétamol 500"),
                         ("amoxicilline", "amoxicilline")]:
            if mot in m:
                quantite = re.search(r"(\d+) bo[iî]tes?", m)
                demande["produits"].append({"nom": nom, "quantite": int(quantite.group(1)) if quantite else None})
                demande["veut_disponibilite"] = True
        if "réserv" in m and "annul" not in m:
            demande["veut_reserver"] = True
        if "annul" in m:
            demande["veut_annuler"] = True
            ref = re.search(r"res-\d+", m)
            demande["reference"] = ref.group(0).upper() if ref else None
        if "mes réservations" in m:
            demande["veut_suivi"] = True
        return demande
