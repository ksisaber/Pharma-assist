"""Validation différée : le client n'attend pas le pharmacien, il est notifié de sa décision (sans LLM réel)."""

import json

import pytest
from starlette.testclient import TestClient

import equipe
import garde_fous
import pharmacie
import serveur_web
from llm_simule import LLMSimule
from test_rag_routage_hooks import ContexteFactice, appeler_hook


def stock(produit_id):
    return pharmacie._stock()[produit_id]


# --- Règles métier : demandes et décisions (pharmacie.py) ---------------------------------------
def test_une_demande_ne_reserve_rien_tant_que_le_pharmacien_n_a_pas_decide():
    avant = stock("P009")
    reference = pharmacie.creer_demande("CLI-003", "reserver", {"commande": "P009 x2"})
    assert reference == "DEM-1001"
    assert pharmacie.demandes("en_attente")[0]["detail"][0] == "Vitamine C Vitalis 500 mg x2"
    assert stock("P009") == avant
    assert pharmacie.lister_reservations("CLI-003")["reservations"] == []


def test_validation_cree_la_reservation_et_notifie_le_client():
    reference = pharmacie.creer_demande("CLI-003", "reserver", {"commande": "P009 x2"})
    resultat = pharmacie.decider_demande(reference, True)
    assert resultat["statut"] == "validee"
    assert pharmacie.lister_reservations("CLI-003")["reservations"][0]["reference"] == "RES-1001"
    (notification,) = pharmacie.notifications("CLI-003", non_lues_seulement=True)
    assert "DEM-1001 est validée" in notification["texte"] and "RES-1001" in notification["texte"]
    assert pharmacie.notifications("CLI-001") == []           # aucun autre client n'est notifié


def test_refus_notifie_le_motif_et_ne_touche_pas_au_stock():
    avant = stock("P009")
    reference = pharmacie.creer_demande("CLI-003", "reserver", {"commande": "P009 x2"})
    pharmacie.decider_demande(reference, False, "à voir au comptoir")
    assert stock("P009") == avant
    texte = pharmacie.notifications("CLI-003")[0]["texte"]
    assert "n'a pas été validée" in texte and "à voir au comptoir" in texte


def test_les_regles_sont_reverifiees_au_moment_de_la_decision():
    """Même validée par le pharmacien, une commande contraire aux règles n'est pas enregistrée."""
    reference = pharmacie.creer_demande("CLI-003", "reserver", {"commande": "P012 x3"})   # maximum 2
    resultat = pharmacie.decider_demande(reference, True)
    assert resultat["statut"] == "impossible"
    assert pharmacie.lister_reservations("CLI-003")["reservations"] == []
    assert "Rien n'a été réservé" in pharmacie.notifications("CLI-003")[0]["texte"]


def test_une_demande_ne_se_decide_qu_une_fois():
    reference = pharmacie.creer_demande("CLI-003", "reserver", {"commande": "P009 x1"})
    assert pharmacie.decider_demande(reference, True)["ok"]
    assert not pharmacie.decider_demande(reference, True)["ok"]
    assert len(pharmacie.lister_reservations("CLI-003")["reservations"]) == 1


def test_annulation_differee():
    reservation = pharmacie.reserver("CLI-003", "P009 x1")["reference"]
    reference = pharmacie.creer_demande("CLI-003", "annuler", {"reference": reservation})
    pharmacie.decider_demande(reference, True)
    assert pharmacie.lister_reservations("CLI-003")["reservations"] == []
    assert "est annulée" in pharmacie.notifications("CLI-003")[0]["texte"]


# --- Hook : la demande remplace l'attente ---------------------------------------------------------
@pytest.fixture
def session_differee():
    equipe.SESSION.client_id = "CLI-003"
    equipe.SESSION.validation_differee = True
    yield equipe.SESSION
    equipe.SESSION.validation_differee = False


def test_hook_differe_cree_une_demande_et_n_execute_pas_l_outil(session_differee):
    etat = session_differee.nouveau_tour({"reserver"}, {2})
    contexte = ContexteFactice("reserver_produits", equipe.ROLE_PREPARATEUR, {"commande": "P009 x2"})
    assert appeler_hook(contexte) is False                    # l'outil n'est pas exécuté
    assert etat["demandes_transmises"] == ["DEM-1001"]
    assert pharmacie.lister_reservations("CLI-003")["reservations"] == []
    # Un second essai de l'agent pendant le même message ne crée pas de seconde demande
    assert appeler_hook(contexte) is False
    assert len(pharmacie.demandes()) == 1


def test_hook_differe_garde_les_controles_d_intention(session_differee):
    session_differee.nouveau_tour({"reserver"}, {2})
    contexte = ContexteFactice("reserver_produits", equipe.ROLE_PREPARATEUR, {"commande": "P009 x20"})
    assert appeler_hook(contexte) is False
    assert pharmacie.demandes() == []                         # bloqué avant : aucune demande créée


# --- Garde-fou de sortie : la demande est annoncée telle qu'elle est --------------------------------
def verifier(texte, transmises=("DEM-1001",), existantes=()):
    etat = equipe.Session.nouvel_etat({"reserver"})
    etat["demandes_transmises"] = list(transmises)
    garde = garde_fous.creer_garde_fou_sortie(etat, "CLI-003", ["Dubois", "Lefebvre"], lambda: set(),
                                              lambda: set(existantes))
    return garde(texte)[0]


def test_sortie_doit_citer_la_demande_transmise():
    assert not verifier("Bonjour, la réservation n'a pas pu être faite.")
    assert verifier("Bonjour, votre demande DEM-1001 est transmise au pharmacien, en attente de sa validation.")


def test_sortie_ne_peut_pas_annoncer_une_reservation_en_attente():
    assert not verifier("Votre demande DEM-1001 : nous avons réservé vos 2 boîtes.")


def test_sortie_refuse_une_demande_inventee():
    assert not verifier("Votre demande DEM-1007 est en attente.", transmises=())
    assert verifier("Votre demande DEM-1007 est toujours en attente.", transmises=(), existantes=("DEM-1007",))


# --- API web ------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def app():
    return serveur_web.creer_app(llm=LLMSimule())


def test_parcours_web_complet_sans_attente(app):
    with TestClient(app) as client:
        evenements = []
        corps = {"client": "CLI-003", "mode": "route", "message": "Réservez-moi 2 boîtes de vitamine C",
                 "validation": "differee"}
        with client.stream("POST", "/api/message", json=corps) as r:
            for ligne in r.iter_lines():
                if ligne.startswith("data:"):
                    evenements.append(json.loads(ligne[5:].strip()))
        assert not any(e["type"] == "validation" for e in evenements)        # personne n'a attendu
        fin = evenements[-1]
        assert fin["type"] == "fin" and "DEM-1001" in fin["resultat"]["reponse"]
        assert fin["reservations"] == []
        assert equipe.SESSION.validation_differee is False                   # remis à zéro après le message

        (demande,) = client.get("/api/pharmacien/demandes?statut=en_attente").json()
        assert demande["client"] == "Mme Moreau" and demande["detail"][0] == "Vitamine C Vitalis 500 mg x2"
        # Une chaîne "true" ne vaut pas accord (échec sûr)
        client.post("/api/pharmacien/decision", json={"reference": "DEM-1001", "accepte": "true"})
        assert client.get("/api/reservations?client=CLI-003").json()["reservations"] == []
        assert "n'a pas été validée" in client.get("/api/notifications?client=CLI-003").json()[0]["texte"]

        client.post("/api/notifications/lues", json={"client": "CLI-003"})
        assert all(n["lue"] for n in client.get("/api/notifications?client=CLI-003").json())
        assert client.post("/api/pharmacien/decision", json={"reference": "DEM-9999", "accepte": True}).status_code == 404
