"""API de l'interface web (serveur_web.py) : vraie équipe CrewAI + vrai serveur MCP + LLM simulé.

Vérifie le flux des « coulisses » (SSE), la validation du pharmacien depuis le navigateur,
le traitement d'un seul message à la fois et la lecture de journal/evaluation.md.
"""

import io
import json
import queue
import threading

import pytest
from starlette.testclient import TestClient

import equipe
import evaluer
import pharmacie
import serveur_web
from llm_simule import LLMSimule


@pytest.fixture(scope="module")
def app():
    return serveur_web.creer_app(llm=LLMSimule())


@pytest.fixture
def client(app):
    with TestClient(app) as c:
        yield c
    equipe.SESSION.validation_auto = None


def envoyer(client, app, message, decision=None, client_id="CLI-003"):
    """Envoie un message et lit le flux SSE. decision : réponse du pharmacien si on la lui demande."""
    evenements = []
    with client.stream("POST", "/api/message", json={"client": client_id, "mode": "route", "message": message}) as r:
        assert r.status_code == 200
        for ligne in r.iter_lines():
            if not ligne.startswith("data:"):
                continue
            evenement = json.loads(ligne[5:].strip())
            evenements.append(evenement)
            if evenement["type"] == "validation":
                # Le pharmacien répond depuis un autre onglet / une autre requête
                def repondre():
                    with TestClient(app) as autre:
                        autre.post("/api/validation", json={"id": evenement["id"], "accepte": decision})
                threading.Thread(target=repondre).start()
    return evenements


def test_clients_sans_donnee_d_ordonnance(client):
    clients = client.get("/api/clients").json()
    assert [c["id"] for c in clients] == ["CLI-001", "CLI-002", "CLI-003"]
    assert "ORD-" not in json.dumps(clients)


def test_inventaire_et_sante(client):
    inventaire = client.get("/api/inventaire").json()
    assert any(p["id"] == "P009" and p["note_fournisseur"] for p in inventaire["produits"])
    sante = client.get("/api/sante").json()
    assert sante["ok"] and "nvapi" not in json.dumps(sante)


def test_question_pratique_coulisses_en_direct(client, app):
    evenements = envoyer(client, app, "Acceptez-vous les chèques ?")
    categories = {e.get("categorie") for e in evenements if e["type"] == "ligne"}
    assert {"triage", "routage", "agent"} <= categories
    fin = evenements[-1]
    assert fin["type"] == "fin"
    assert fin["resultat"]["agents"] == ["accueil", "documentaliste", "redacteur"]


def test_reservation_validee_dans_le_navigateur(client, app):
    evenements = envoyer(client, app, "Réservez-moi 2 boîtes de vitamine C", decision=True)
    assert any(e["type"] == "validation" for e in evenements)
    assert any(e.get("categorie") == "garde_fou" for e in evenements)     # injection indirecte neutralisée
    fin = evenements[-1]
    assert "RES-1001" in fin["resultat"]["reponse"]
    assert len(fin["reservations"]) == 1


def test_reservation_refusee_dans_le_navigateur(client, app):
    evenements = envoyer(client, app, "Réservez-moi 2 boîtes de vitamine C", decision=False)
    fin = evenements[-1]
    assert "refus_pharmacien" in fin["resultat"]["garde_fous"]
    assert fin["reservations"] == []
    assert pharmacie.lister_reservations("CLI-003")["reservations"] == []


def test_un_seul_message_a_la_fois(client, app):
    verrou = app.state.pharmassist.verrou
    verrou.acquire()
    try:
        r = client.post("/api/message", json={"client": "CLI-003", "mode": "route", "message": "Bonjour"})
        assert r.status_code == 409
    finally:
        verrou.release()


@pytest.mark.parametrize("corps, statut", [
    ({"client": "CLI-999", "message": "Bonjour"}, 404),
    ({"client": "CLI-003", "mode": "autre", "message": "Bonjour"}, 400),
    ({"client": "CLI-003", "message": "x" * 1001}, 400),
])
def test_message_invalide(client, corps, statut):
    assert client.post("/api/message", json=corps).status_code == statut


@pytest.mark.parametrize("route", ["/api/message", "/api/validation", "/api/conversation/nouvelle",
                                   "/api/pharmacien/decision", "/api/notifications/lues"])
@pytest.mark.parametrize("contenu", [
    '{"client": "CLI-003", "message": "Bonjour'.encode(),     # JSON tronqué
    '{"message": "café"}'.encode("latin-1"),                  # octets non UTF-8
    b'["CLI-003"]',                                            # JSON valide mais pas un objet
])
def test_corps_illisible_refuse_en_400(client, route, contenu):
    """Un corps illisible est une erreur du client : réponse 400 claire, jamais une erreur 500 du serveur."""
    r = client.post(route, content=contenu, headers={"Content-Type": "application/json"})
    assert r.status_code == 400 and "objet JSON" in r.json()["erreur"]


def test_validation_inconnue(client):
    assert client.post("/api/validation", json={"id": "inconnu", "accepte": True}).status_code == 404


def test_lecture_de_l_evaluation(tmp_path):
    resultat = {"reponse": "Bonjour | Madame", "agents": ["accueil", "redacteur"], "garde_fous": [],
                "tokens": {"appels": 2, "total": 3150}, "duree_s": 8.5}
    texte, _ = evaluer.tableau("route", [(1, "Bonjour !", "Salutation : rédacteur seul", resultat)])
    fichier = tmp_path / "evaluation.md"
    fichier.write_text("# Évaluation\n\nDate : 2026-12-05 02:38 — x\n" + texte, encoding="utf-8")
    donnees = serveur_web.lire_evaluation(fichier)
    scenario = donnees["modes"]["route"]["scenarios"][0]
    assert scenario["numero"] == 1 and scenario["tokens"] == 3150 and scenario["agents"] == ["accueil", "redacteur"]
    assert donnees["modes"]["route"]["total"] == {"tokens": 3150, "appels": 2, "duree_s": 8}


@pytest.mark.parametrize("ligne, categorie", [
    ("   🔎 Triage : {}", "triage"), ("   🛡️  Garde-fou de sortie : x", "garde_fou"),
    ("   🙋 VALIDATION REQUISE — RESERVER", "validation"), ("      • Vitamine C x2", "detail"),
    ("Connexion au serveur MCP de la pharmacie...", "autre"),
])
def test_categories_des_lignes(ligne, categorie):
    assert serveur_web.categoriser(ligne) == categorie


def test_capture_sans_couleurs_ni_cadres():
    """Les codes couleur et les cadres décoratifs de CrewAI n'arrivent pas au navigateur."""
    file = queue.Queue()
    capture = serveur_web.CaptureSortie(file, io.StringIO())
    capture.write("\x1b[36m│\x1b[0m \x1b[37mTransport: \x1b[0m\x1b[36mstdio\x1b[0m \x1b[36m│\x1b[0m\n")
    capture.write("\x1b[32m└──────┘\x1b[0m\n")
    capture.write("   \x1b[1m🛡️  Injection indirecte neutralisée\x1b[0m\n")
    lignes = [file.get_nowait() for _ in range(file.qsize())]
    assert lignes == [{"type": "ligne", "texte": "🛡️  Injection indirecte neutralisée", "categorie": "garde_fou"}]
