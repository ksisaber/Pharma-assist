"""
serveur_pharmacie_mcp.py
------------------------
Serveur MCP de la Pharmacie du Beffroi (fictive) — l'outil développé par le groupe.

Il expose la logique métier de pharmacie.py sous forme d'outils MCP (SDK MCP v1, FastMCP,
celui de l'environnement CrewAI). CrewAI le lance comme sous-processus (stdio).

GARDE-FOU « IDENTITÉ IMPOSÉE PAR LE CODE » :
    l'identifiant du client connecté est transmis au lancement du serveur
    (variable d'environnement PHARMASSIST_CLIENT_ID). AUCUN outil n'accepte de nom
    ou d'identifiant de client : le modèle ne peut ni se tromper de client,
    ni être manipulé pour agir au nom d'un autre (« je suis Mme Dubois... »).

Ce fichier n'est pas lancé à la main. Pour l'inspecter :
    python 10_MINI_PROJET_PHARMASSIST/tests/inspecter_serveur.py
"""

import os
from typing import Annotated

from mcp.server.fastmcp import FastMCP
from pydantic import Field

import pharmacie

CLIENT_ID = os.getenv("PHARMASSIST_CLIENT_ID", "")

mcp = FastMCP(
    "pharmacie-beffroi",
    instructions="Outils de la Pharmacie du Beffroi (fictive) : catalogue, stock, gardes, réservations. "
                 "Les règles de délivrance sont appliquées par le serveur.",
    log_level="WARNING",   # pas de journal « Processing request » à chaque appel
)

ProduitId = Annotated[str, Field(description="Identifiant du produit (ex. P004), obtenu avec rechercher_produit.")]
Quantite = Annotated[int, Field(description="Nombre de boîtes ou d'articles.", ge=1)]
DateISO = Annotated[str, Field(description="Date au format AAAA-MM-JJ. Vide = aujourd'hui.")]
Commande = Annotated[str, Field(description="Produits et quantités, ex. 'P004 x2, P006 x1'.")]
Reference = Annotated[str, Field(description="Référence de réservation, ex. RES-1001.")]


# --- Consultation (lecture seule) -----------------------------------------------
@mcp.tool()
def rechercher_produit(requete: Annotated[str, Field(description="Nom du produit, substance active ou catégorie, en quelques mots.")]) -> dict:
    """Recherche des produits au catalogue : identifiant, prix, statut (ordonnance ou non) et disponibilité."""
    return pharmacie.rechercher_produit(requete)


@mcp.tool()
def verifier_disponibilite(produit_id: ProduitId, quantite: Quantite = 1) -> dict:
    """Vérifie si une quantité d'un produit est disponible. En cas de rupture, indique la date de
    réapprovisionnement et les équivalents en stock (même substance, même dosage)."""
    return pharmacie.verifier_disponibilite(produit_id, quantite)


@mcp.tool()
def pharmacie_de_garde(date: DateISO = "") -> dict:
    """Donne la pharmacie de garde du secteur pour une date, avec ses horaires de garde."""
    return pharmacie.pharmacie_de_garde(date or None)


@mcp.tool()
def verifier_ordonnance(produit_id: ProduitId) -> dict:
    """Indique si le produit exige une ordonnance et si une ordonnance valide est enregistrée
    au dossier du client connecté (le contenu de l'ordonnance n'est jamais communiqué)."""
    return pharmacie.verifier_ordonnance(CLIENT_ID, produit_id)


@mcp.tool()
def lister_mes_reservations() -> dict:
    """Liste les réservations en cours du client connecté."""
    return pharmacie.lister_reservations(CLIENT_ID)


# --- Actions sensibles (validation du pharmacien par hook côté CrewAI) ------------
@mcp.tool()
def reserver_produits(commande: Commande) -> dict:
    """Réserve des produits pour le client connecté, à retirer au comptoir. ACTION SENSIBLE :
    uniquement si le client l'a explicitement demandé. Chaque réservation est validée par un
    pharmacien ; les règles de délivrance (ordonnance, quantités, stock) sont vérifiées par le serveur."""
    return pharmacie.reserver(CLIENT_ID, commande)


@mcp.tool()
def annuler_reservation(reference: Reference) -> dict:
    """Annule une réservation en cours du client connecté. ACTION SENSIBLE, validée par un pharmacien."""
    return pharmacie.annuler_reservation(CLIENT_ID, reference)


if __name__ == "__main__":
    # En mode stdio, aucun print() : la sortie standard sert au protocole MCP
    mcp.run(transport="stdio")
