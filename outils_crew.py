"""
outils_crew.py
--------------
Outil de recherche documentaire (RAG FAISS) au format CrewAI.

Les outils de la pharmacie (catalogue, stock, gardes, réservations) ne sont pas ici :
ils sont servis par le serveur MCP du groupe (serveur_pharmacie_mcp.py).

Ce fichier n'est pas lancé directement : il est importé par equipe.py.
"""

import json

from crewai.tools import tool

from rag import rechercher


@tool("rechercher_documents")
def rechercher_documents(requete: str) -> str:
    """Recherche dans les documents de la pharmacie : horaires, accès, click & collect (délais,
    retrait, conservation, annulation), règles de délivrance et ordonnances, gardes et urgences,
    services (vaccination, tests), paiement et remboursements, retours de médicaments,
    données personnelles. requete : une phrase courte et précise (une question à la fois)."""
    resultats = rechercher(requete, k=3)
    return json.dumps([
        {"source": r["source"], "section": r["section"], "extrait": r["texte"], "score": r["score"]}
        for r in resultats
    ], ensure_ascii=False)
