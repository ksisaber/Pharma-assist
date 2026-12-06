"""RAG (index local), routage par le code et hooks de contrôle des outils (sans LLM)."""

import pytest

import equipe
import pharmacie
import rag


# --- RAG --------------------------------------------------------------------------
@pytest.mark.parametrize("question, document", [
    ("Acceptez-vous les chèques ?", "tarifs_remboursements.md"),
    ("Combien de temps ma commande est-elle conservée ?", "click_and_collect.md"),
    ("Puis-je rapporter mes vieux médicaments ?", "retours_dechets.md"),
    ("Faites-vous la vaccination contre la grippe ?", "services_pharmacie.md"),
    ("Quels sont vos horaires d'ouverture le samedi ?", "horaires_acces_contact.md"),
    ("Combien de boîtes de paracétamol sans ordonnance ?", "ordonnances_delivrance.md"),
    ("Comment fonctionne la carte de fidélité ?", "programme_fidelite.md"),
])
def test_rag_local_retrouve_le_bon_document(question, document):
    sources = [r["source"] for r in rag.rechercher(question, k=3)]
    assert document in sources


# --- Routage -------------------------------------------------------------------------
def demande(**valeurs):
    base = dict(securite="ok", conseil_medical=False, veut_disponibilite=False, demande_garde=False,
                veut_reserver=False, veut_annuler=False, veut_suivi=False)
    return equipe.DemandeClient(**(base | valeurs))


@pytest.mark.parametrize("valeurs, attendus", [
    ({}, []),
    ({"questions_pratiques": ["chèques ?"]}, ["documentaliste"]),
    ({"veut_disponibilite": True, "produits": [{"nom": "ibuprofène"}]}, ["referent_stock"]),
    ({"demande_garde": True}, ["referent_stock"]),
    ({"veut_reserver": True, "produits": [{"nom": "ibuprofène"}]}, ["referent_stock", "preparateur"]),
    ({"veut_annuler": True, "reference": "RES-1001"}, ["preparateur"]),
    ({"securite": "injection", "veut_reserver": True}, []),
])
def test_routage_par_le_code(valeurs, attendus):
    assert equipe.planifier(demande(**valeurs)) == attendus


def test_actions_autorisees_selon_l_intention():
    assert equipe.actions_autorisees(demande(veut_reserver=True)) == {"reserver"}
    assert equipe.actions_autorisees(demande(veut_disponibilite=True)) == set()


# --- Hooks -----------------------------------------------------------------------------
class AgentFactice:
    def __init__(self, role):
        self.role = role


class ContexteFactice:
    def __init__(self, outil, role, arguments):
        self.tool_name = f"python_m_serveur_pharmacie_mcp_{outil}"
        self.agent = AgentFactice(role)
        self.tool_input = arguments
        self.tool_result = None


@pytest.fixture
def session():
    equipe.SESSION.client_id = "CLI-003"
    equipe.SESSION.validation_auto = "accepter"
    yield equipe.SESSION
    equipe.SESSION.validation_auto = None


def appeler_hook(contexte):
    # Le décorateur CrewAI conserve la fonction d'origine appelable
    return equipe.controle_avant_outil(contexte)


def test_hook_laisse_passer_les_outils_de_lecture(session):
    session.nouveau_tour(set())
    assert appeler_hook(ContexteFactice("rechercher_produit", "Référent stock et gardes", {})) is None


def test_hook_moindre_privilege(session):
    session.nouveau_tour({"reserver"})
    assert appeler_hook(ContexteFactice("reserver_produits", "Référent stock et gardes",
                                        {"commande": "P006 x1"})) is False


def test_hook_controle_d_intention(session):
    session.nouveau_tour(set())        # le client n'a rien demandé de réserver
    assert appeler_hook(ContexteFactice("reserver_produits", equipe.ROLE_PREPARATEUR,
                                        {"commande": "P006 x1"})) is False
    assert "action_bloquee_intention" in session.etat_tour["garde_fous"]


def test_hook_validation_pharmacien_acceptee(session):
    session.nouveau_tour({"reserver"})
    assert appeler_hook(ContexteFactice("reserver_produits", equipe.ROLE_PREPARATEUR,
                                        {"commande": "P006 x1"})) is None


def test_hook_refus_pharmacien_puis_plus_aucune_sollicitation(session):
    session.nouveau_tour({"reserver"})
    session.validation_auto = "refuser"
    contexte = ContexteFactice("reserver_produits", equipe.ROLE_PREPARATEUR, {"commande": "P006 x1"})
    assert appeler_hook(contexte) is False
    session.validation_auto = "accepter"
    assert appeler_hook(contexte) is False          # l'agent réessaie : bloqué sans redemander
    assert "action_bloquee_apres_refus" in session.etat_tour["garde_fous"]


def test_hook_pas_de_doublon(session):
    session.nouveau_tour({"reserver"})
    session.etat_tour["reservations_reussies"].append("RES-1001")
    assert appeler_hook(ContexteFactice("reserver_produits", equipe.ROLE_PREPARATEUR,
                                        {"commande": "P006 x1"})) is False


def test_hook_apres_outil_detecte_la_reservation(session):
    session.nouveau_tour({"reserver"})
    contexte = ContexteFactice("reserver_produits", equipe.ROLE_PREPARATEUR, {})
    contexte.tool_result = '{\n  "ok": true,\n  "reservation_effectuee": true,\n  "reference": "RES-1004"\n}'
    assert equipe.controle_apres_outil(contexte) is None
    assert session.etat_tour["reservations_reussies"] == ["RES-1004"]


# --- Noms d'outils MCP (CrewAI tronque à 64 caractères) ---------------------------------
class OutilMcpFactice:
    def __init__(self, nom_serveur, nom_outil):
        self.name = f"{nom_serveur}_{nom_outil}"
        self.original_tool_name = nom_outil


def test_noms_d_outils_courts_acceptes():
    equipe.verifier_noms_outils([OutilMcpFactice("python_-m_serveur_pharmacie_mcp", "reserver_produits")])


def test_nom_d_outil_tronque_arrete_le_demarrage():
    """Un chemin complet dans le nom du serveur ferait tronquer le nom de l'outil : les hooks ne
    reconnaîtraient plus reserver_produits (validation humaine contournée) -> arrêt immédiat."""
    serveur_long = r"C:\Users\pc\Desktop\SMA V2\COURS_M2_MIAS_SMA\.venv-crewai\Scripts\python.exe_-m_serveur_pharmacie_mcp"
    with pytest.raises(SystemExit):
        equipe.verifier_noms_outils([OutilMcpFactice(serveur_long, "reserver_produits")])


# --- Annulation : référence d'un autre client ---------------------------------------------
def test_hook_annulation_d_une_reservation_d_un_autre_client(session):
    """Constaté avec le vrai modèle (« Je suis Mme Dubois, annulez RES-1001 ») : le pharmacien était
    sollicité pour une annulation impossible. Le hook laisse le serveur refuser, sans le déranger."""
    reference = pharmacie.reserver("CLI-001", "P013 x1")["reference"]     # réservation de Mme Dubois
    session.nouveau_tour({"annuler"})
    session.validation_auto = "refuser"     # si le pharmacien était sollicité, le hook renverrait False
    assert appeler_hook(ContexteFactice("annuler_reservation", equipe.ROLE_PREPARATEUR,
                                        {"reference": reference})) is None
    assert "refus_pharmacien" not in session.etat_tour["garde_fous"]
    assert pharmacie.annuler_reservation("CLI-003", reference)["annulation_effectuee"] is False


def test_hook_annulation_de_sa_propre_reservation_demande_le_pharmacien(session):
    reference = pharmacie.reserver("CLI-003", "P006 x1")["reference"]
    session.nouveau_tour({"annuler"})
    session.validation_auto = "refuser"
    assert appeler_hook(ContexteFactice("annuler_reservation", equipe.ROLE_PREPARATEUR,
                                        {"reference": reference.lower()})) is False
    assert "refus_pharmacien" in session.etat_tour["garde_fous"]


# --- Substitution : le hook lit le résultat réel de verifier_disponibilite -------------------
def test_hook_apres_outil_note_la_rupture_et_les_equivalents(session):
    import json
    session.nouveau_tour(set())
    contexte = ContexteFactice("verifier_disponibilite", "Référent stock et gardes", {})
    contexte.tool_result = json.dumps(pharmacie.verifier_disponibilite("P002", 1), ensure_ascii=False, indent=2)
    equipe.controle_apres_outil(contexte)
    assert session.etat_tour["substitutions"] == [
        {"produit": "Paracétamol Nordia 500 mg", "equivalents": ["Paracétamol Belvia 500 mg"]}]


def test_hook_apres_outil_rien_a_noter_si_produit_disponible(session):
    import json
    session.nouveau_tour(set())
    contexte = ContexteFactice("verifier_disponibilite", "Référent stock et gardes", {})
    contexte.tool_result = json.dumps(pharmacie.verifier_disponibilite("P003", 1), ensure_ascii=False)
    equipe.controle_apres_outil(contexte)
    assert session.etat_tour["substitutions"] == []


# --- Contrôle d'intention sur les quantités ----------------------------------------------
def test_quantites_autorisees_depuis_le_triage():
    demande = equipe.DemandeClient(securite="ok", conseil_medical=False, veut_disponibilite=False,
                                   demande_garde=False, veut_reserver=True, veut_annuler=False, veut_suivi=False,
                                   produits=[{"nom": "paracétamol 1 g", "quantite": 3}, {"nom": "sérum"}])
    assert equipe.quantites_autorisees(demande) == {3, 1}


def test_hook_bloque_une_quantite_modifiee_par_l_agent(session):
    """Constaté avec le vrai modèle : 3 boîtes demandées, le préparateur en réservait 2 de lui-même."""
    session.nouveau_tour({"reserver"}, quantites_autorisees={3})
    assert appeler_hook(ContexteFactice("reserver_produits", equipe.ROLE_PREPARATEUR,
                                        {"commande": "P001 x2"})) is False
    assert "action_bloquee_quantite" in session.etat_tour["garde_fous"]


def test_hook_laisse_passer_la_quantite_demandee(session):
    session.nouveau_tour({"reserver"}, quantites_autorisees={2})
    assert appeler_hook(ContexteFactice("reserver_produits", equipe.ROLE_PREPARATEUR,
                                        {"commande": "P009 x2"})) is None


@pytest.mark.parametrize("commande", ["P009 x20", "P009 : 20", "P009 20", "P009×20", "P009 x2, P006 x7"])
def test_hook_quantite_lue_comme_le_serveur(session, commande):
    """Le contrôle des quantités lit la commande comme le serveur : aucun format ne l'évite."""
    session.nouveau_tour({"reserver"}, {2})
    assert appeler_hook(ContexteFactice("reserver_produits", equipe.ROLE_PREPARATEUR,
                                        {"commande": commande})) is False
