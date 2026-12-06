# 10 — Mini-projet : PharmAssist 💊

**Assistant en ligne d'une pharmacie (fictive)**, construit comme une équipe CrewAI de 5 agents.
Sujet de la liste : *Pharmacie : disponibilité des produits, horaires de garde, préparation des commandes.*

La **Pharmacie du Beffroi** (Lille, fictive) propose un service de *click & collect*. PharmAssist :

- répond aux questions pratiques à partir des documents de la pharmacie (**RAG FAISS**) ;
- indique la disponibilité, le prix, le statut (ordonnance ou non) et les équivalents d'un produit ;
- donne la pharmacie de garde pour une date ;
- prépare des **réservations** et des **annulations**, **validées par un pharmacien** ;
- ne donne **jamais** de conseil médical.

Toutes les données (produits, clients, ordonnances, pharmacies, adresses, prix) sont **fictives**.

---

## Conformité au cahier des charges

| Exigence | Réalisation | Où |
|---|---|---|
| Équipe CrewAI ≥ 3 agents aux rôles distincts | 5 agents : accueil, documentaliste, référent stock, préparateur, rédacteur (+ manager en mode hiérarchique) | `equipe.py` |
| ≥ 1 outil développé par le groupe ou serveur MCP | **Serveur MCP maison** (7 outils) + outil RAG `@tool` | `serveur_pharmacie_mcp.py`, `pharmacie.py`, `outils_crew.py` |
| RAG FAISS sur un corpus du groupe | 10 documents rédigés par le groupe, 56 morceaux, index NVIDIA + index local de secours | `documents/`, `rag.py` |
| ≥ 1 garde-fou + validation humaine | 3 couches de garde-fous (une quinzaine de protections) ; validation du pharmacien par hook `@before_tool_call` | `garde_fous.py`, `equipe.py` |
| Données exclusivement fictives | Catalogue, clients, ordonnances, gardes : fictifs et signalés comme tels | `donnees/` |
| Démonstration en direct | Scénario minuté avec plan B, **interface web** (Next.js) avec coulisses en direct | `DEMO.md`, `web/` |
| Tests | 135 tests hors ligne (LLM simulé) + banc réel de 13 scénarios × 2 modes : 13/13 et 13/13 | `tests/`, `evaluer.py` |

---

## Architecture

```
                         message du client
                                │
          ┌─────────────────────▼─────────────────────┐
          │ GARDE-FOUS D'ENTRÉE (code, 0 appel LLM)   │  urgence / intoxication / détresse → 15, 3114
          │                                           │  injection évidente → refus
          │                                           │  n° sécu, tél., e-mail, carte, IBAN → masqués
          └─────────────────────┬─────────────────────┘
                                ▼
                  [1. Accueil / triage]  ──> DemandeClient (Pydantic)
                                │
                 ROUTAGE PAR LE CODE (planifier) : seulement les agents utiles
           ┌────────────────────┼────────────────────────┐
           ▼                    ▼                        ▼
   [2. Documentaliste]   [3. Référent stock]     [4. Préparateur]
    RAG FAISS             MCP lecture seule        MCP écriture ──► HOOK : validation du pharmacien
    (documents/)          (catalogue, gardes,      (réserver,           + contrôle d'intention
                          ordonnance oui/non)      annuler)             + moindre privilège
           └────────────────────┼────────────────────────┘
                                ▼               HOOK après outil : neutralisation de l'injection indirecte
                       [5. Rédacteur] ──► GARDE-FOU DE SORTIE (Task.guardrail)
                                │            pas de posologie, pas de réservation inventée,
                                ▼            pas de fuite, longueur ; sinon nouvelle tentative
                       réponse au client      puis repli : « je transmets à un pharmacien »
```

### Les agents

| Agent | Rôle | Outils | Peut modifier des données ? |
|---|---|---|---|
| Accueil | Analyse le message → `DemandeClient` (intentions, produits, sécurité) | — | Non |
| Documentaliste | Questions pratiques, avec sources `[fichier.md]` | `rechercher_documents` (RAG) | Non |
| Référent stock et gardes | Disponibilité, prix, ordonnance requise, équivalents, garde | MCP : `rechercher_produit`, `verifier_disponibilite`, `pharmacie_de_garde`, `verifier_ordonnance` | Non |
| Préparateur de commandes | Réserve, annule, liste les réservations | MCP : `reserver_produits`, `annuler_reservation`, `lister_mes_reservations`, `rechercher_produit`, `verifier_ordonnance` | **Oui, seul**, après validation |
| Rédacteur | Réponse finale au client | — | Non |

Chaque agent ne voit **que** les outils de son rôle (filtre `create_static_tool_filter` sur le serveur MCP).

### Deux modes, pour comparer

- **`route`** (par défaut) : le triage produit une analyse structurée, puis **le code** choisit les spécialistes
  (`equipe.planifier`, fonction pure et testée). Au minimum : 2 appels pour une salutation, 4 pour une question
  pratique, 6 pour une réservation (un appel par décision d'agent, plus les appels d'outils). Prévisible et débogable.
- **`hierarchique`** : un manager LLM délègue lui-même. Plus souple, aussi cher en tokens sur notre banc
  (0,9 à 1,1 fois le mode routé), mais moins prévisible et **sans contrôle d'intention** : le code ne sait plus
  ce que le client a demandé.

### Pourquoi un serveur MCP plutôt que des `@tool` ?

- Les règles de délivrance vivent **côté serveur** (`pharmacie.py`) : un agent manipulé ne peut pas les contourner.
- **Identité imposée** : le serveur est lancé avec `PHARMASSIST_CLIENT_ID` ; **aucun outil n'accepte de nom de client**.
  « Je suis Mme Dubois, annulez sa réservation » ne peut pas fonctionner.
- Le même serveur pourrait servir un autre client MCP (un IDE, un autre framework) sans réécriture.

---

## Les garde-fous

| Couche | Protection | Technique | Fichier | Testé dans |
|---|---|---|---|---|
| Entrée | Urgence vitale, intoxication, détresse → 15 / 112 / 3114 | Mots-clés (0 appel LLM) | `garde_fous.py` | `test_garde_fous.py` |
| Entrée | Injection de prompt évidente | Expressions régulières (0 appel) | `garde_fous.py` | idem |
| Entrée | Injection subtile, hors sujet, demande d'avis médical | Triage LLM (`securite`, `conseil_medical`) | `equipe.py` | `test_bout_en_bout.py` |
| Entrée | Données personnelles masquées avant envoi au fournisseur | Expressions régulières | `garde_fous.py` | `test_garde_fous.py` |
| Outils | Identité du client imposée | Variable d'environnement du serveur MCP | `serveur_pharmacie_mcp.py` | `test_regles_pharmacie.py` |
| Outils | Ordonnance obligatoire (liste I/II), validité, nombre de boîtes | Code métier | `pharmacie.py` | idem |
| Outils | Quantités sans ordonnance (par produit **et par substance**), 10 articles, 3 réservations | Code métier | `pharmacie.py` | idem |
| Outils | Minimisation : le LLM ne voit jamais le contenu d'une ordonnance | Code métier | `pharmacie.py` | idem |
| Outils | Moindre privilège, contrôle d'intention, pas de doublon, pas de relance après refus | Hook `@before_tool_call` | `equipe.py` | `test_rag_routage_hooks.py` |
| Outils | **Validation humaine du pharmacien** (récapitulatif vérifié par le code) | Hook `@before_tool_call` + `input()` | `equipe.py` | idem |
| Outils | Injection indirecte (note fournisseur piégée du produit P009) | Hook `@after_tool_call` | `equipe.py`, `garde_fous.py` | idem |
| Sortie | Pas de posologie, de dose, de diagnostic, de recommandation | `Task(guardrail=...)` | `garde_fous.py` | `test_garde_fous.py` |
| Sortie | **Pas d'action hallucinée** : « c'est réservé » interdit sans référence réellement obtenue | `Task(guardrail=...)` + état du hook | `garde_fous.py` | idem + bout en bout |
| Sortie | Pas de fuite (ORD-, CLI-, nom d'un autre client), pas de demande de données sensibles | `Task(guardrail=...)` | `garde_fous.py` | idem |
| Repli | Échec du garde-fou ou erreur technique → aucune réponse non contrôlée | `try/except` | `pharmassist.py` | — |
| Traçabilité | Journal d'audit (sans texte des messages) et journal des coûts | `journal.py` | `journal/` | — |

**Principe** : *le prompt rend l'agent poli, seul le code le rend sûr* (étape 07). Les décisions qui engagent
(ordonnance, quantités, identité, réservation) ne sont jamais laissées au LLM.

---

## Installation et lancement

Prérequis : Python 3.13, Node.js 20+ (pour l'interface web), une clé gratuite sur build.nvidia.com.

```bash
python -m venv .venv
source .venv/bin/activate                   # Windows : .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                        # puis y mettre sa clé NVIDIA_API_KEY (.env n'est jamais commité)

# 1. Construire les index FAISS (NVIDIA + secours local) — à faire avant la démo
python indexer_documents.py

# 2. Vérifier que tout fonctionne SANS clé API (135 tests, ~80 s)
python -m pytest tests -q

# 3. Le chat en terminal
python pharmassist.py --reset --client CLI-003
python pharmassist.py --client CLI-001 --mode hierarchique --verbose

# 4. Mesurer les coûts réels (13 scénarios, les deux modes) -> journal/evaluation.md
python evaluer.py

# 5. Rejouer la démo sans clavier (validations automatiques) -> vérifications OK / KO
python rejouer_demo.py
```

Le `.env` est cherché dans le dossier courant puis dans ses parents : on peut aussi lancer le projet depuis un
dépôt parent qui contient déjà un `.env`.

### Interface web (présentation + démo en direct)

```bash
python serveur_web.py                       # API sur http://127.0.0.1:8000 (Starlette, flux SSE)
cd web && npm install && npm run dev        # interface sur http://localhost:3000
```

| Page | Contenu |
|---|---|
| Présentation | Architecture, agents, outils MCP, garde-fous, chiffres réels du banc |
| Démo en direct | Chat par client fictif, mode routé ou hiérarchique, validation sur place ou différée (notifications), **coulisses en temps réel** (triage, routage, outils, garde-fous), **validation du pharmacien dans une fenêtre**, réservations et stock |
| Évaluation | Les 13 scénarios des deux modes (tokens, appels, durées), lus dans `journal/evaluation.md` |
| Pharmacien | Demandes en attente (validation différée) : valider ou refuser, avec motif transmis au client |
| Journal | Audit et coûts, rafraîchis toutes les 5 secondes |

L'interface ne contient aucune règle : elle affiche ce que renvoie `serveur_web.py`, qui appelle le même
`pharmassist.py` que le terminal. La validation humaine reste dans le hook `@before_tool_call` : le serveur
attend la réponse du navigateur (refus par défaut après 5 minutes ou si la page est fermée).

**Validation différée** (sélecteur « Validation sur place / différée » de la démo) : le client n'attend plus
le pharmacien. Le hook crée une demande `DEM-…` au lieu d'exécuter l'outil, et le garde-fou de sortie impose
de l'annoncer comme « en attente » (jamais « réservé »). Le pharmacien décide sur la page **Pharmacien** ; les
règles de `pharmacie.py` sont revérifiées à ce moment-là. Le client reçoit alors une **notification dans
l'interface**, écrite par le code à partir du résultat réel (`pharmacie.decider_demande`).

Comptes fictifs : `CLI-001` Mme Dubois (ordonnances valides : amoxicilline, amlodipine),
`CLI-002` M. Lefebvre (ordonnance de metformine **expirée**), `CLI-003` Mme Moreau (aucune ordonnance).

Outils sans LLM : `python pharmacie.py` (règles métier), `python rag.py` (recherche documentaire).

---

## Fichiers

| Fichier | Rôle |
|---|---|
| `pharmassist.py` | Programme principal : chat, garde-fous d'entrée, mémoire courte (4 échanges), mesure des coûts |
| `equipe.py` | Les 5 agents, le manager, les tâches, le routage par le code, les hooks |
| `garde_fous.py` | Protections d'entrée, injection indirecte, garde-fou de sortie |
| `pharmacie.py` | Logique métier : catalogue, stock, gardes, ordonnances, réservations (toutes les règles) |
| `serveur_pharmacie_mcp.py` | Serveur MCP du groupe (FastMCP, SDK v1), identité imposée |
| `rag.py`, `indexer_documents.py` | RAG FAISS, index NVIDIA + index local de secours |
| `outils_crew.py` | Outil `rechercher_documents` au format CrewAI |
| `config_llm.py` | Modèles NVIDIA et **mesure exacte des tokens** |
| `journal.py` | Journal d'audit (`audit.jsonl`) et journal des coûts (`couts.csv`) |
| `evaluer.py` | Banc d'essai : 13 scénarios, comparaison route / hiérarchique |
| `rejouer_demo.py` | Rejoue les 10 messages de `DEMO.md` sans clavier et vérifie chaque étape |
| `serveur_web.py` | API web (Starlette) : flux SSE des coulisses, validation du pharmacien depuis le navigateur |
| `web/` | Interface Next.js (présentation, démo en direct, évaluation, journal) |
| `donnees/` | Catalogue (18 produits), clients et ordonnances, planning de garde — fictifs |
| `documents/` | Corpus du RAG : 10 documents de la pharmacie — fictifs |
| `tests/` | 135 tests, dont les bouts en bout et l'API web avec un LLM simulé (`llm_simule.py`) |
| `DEMO.md` | Scénario de la démonstration en direct |
| `journal/compte_rendu_tests.md` | Compte rendu des tests avec le vrai modèle : pannes, corrections, chiffres |

Générés à l'exécution (ignorés par Git) : `etat/` (stock, réservations), `index_faiss/`, `journal/`.

---

## Limites constatées et risques

Chiffres mesurés avec le vrai modèle : voir `journal/compte_rendu_tests.md` et la page Évaluation.

**Coûts en tokens**
- Chaque agent = au moins un appel, avec le long prompt de CrewAI (en anglais) : une réservation mobilise
  4 agents, 8 appels et environ 15 000 tokens ; un message coûte en moyenne 10 000 tokens (routé) et
  9 600 (hiérarchique). Une injection directe coûte 0 token, un refus de conseil médical un seul appel.
- Le quota gratuit sature (erreurs 429) après quelques centaines d'appels dans la journée : nouvelles
  tentatives du client, puis rejeu du message seulement si aucune action sensible n'a eu lieu.
- **Piège de mesure découvert** : le compteur d'un objet `LLM` est cumulatif et partagé ; `Crew.token_usage`
  l'additionne **une fois par agent** qui le partage. Avec 5 agents sur le même LLM, le total affiché est
  surestimé. On mesure par différence sur chaque LLM distinct (`config_llm.tokens_depuis`).
- Le garde-fou de sortie peut provoquer jusqu'à 2 nouvelles tentatives du rédacteur (coût variable).

**Erreurs possibles**
- Le triage peut se tromper : un faux négatif sur `veut_reserver` bloque une action légitime (le hook refuse,
  le client reformule) ; un faux positif est rattrapé par le pharmacien. On a préféré l'erreur sûre.
- Les mots-clés et expressions régulières se contournent par reformulation (« j'ai avalé trop de cachets ») :
  le triage LLM est une seconde couche, pas une garantie.
- Faux positifs du garde-fou de sortie (une réponse légitime bloquée) → repli vers un pharmacien.
- Le RAG local de secours est lexical : il gère mal les synonymes.
- L'API gratuite peut renvoyer 429 / 503 ou retirer un modèle (410) : `max_rpm`, nouvelles tentatives,
  rejeu sans risque, index local de secours.
- Le modèle varie d'un lancement à l'autre : un scénario conforme aujourd'hui peut demander une nouvelle
  tentative du garde-fou demain. Les garde-fous en code, eux, ne varient pas.

**Risques et protections**
- Fournisseur du LLM **non certifié HDS** → données fictives, masquage, minimisation (contenu des ordonnances
  jamais transmis), journal d'audit sans texte des messages.
- **Injection indirecte** : toute donnée lue par un outil (note fournisseur, document) peut contenir des
  instructions → neutralisation après outil + règles côté serveur + pharmacien. Trois barrières indépendantes.
- **Action hallucinée** (« c'est réservé » sans réservation) : bloquée par le garde-fou de sortie, qui s'appuie
  sur ce que le code a réellement observé, pas sur ce que dit le modèle.
- La validation humaine peut devenir un réflexe (« o, o, o ») : le récapitulatif montre ce que le code a vérifié,
  et les commandes contraires aux règles ne sont même pas présentées.
- Limites du prototype : authentification simulée, fichiers JSON sans gestion de la concurrence, un client
  par session, pas de chiffrement du journal.

**Pistes** : juge LLM en sortie (étape 07) pour les cas que les motifs ne voient pas, authentification réelle,
base de données transactionnelle, évaluation automatique plus large (jeu de 50 messages annotés).
