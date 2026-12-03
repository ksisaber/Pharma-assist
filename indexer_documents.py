"""
indexer_documents.py
--------------------
Construit les deux index FAISS du corpus de la pharmacie (dossier index_faiss/) :
l'index sémantique NVIDIA et l'index local de secours.

À lancer AVANT la démonstration (l'API d'embedding peut être surchargée) :
    python 10_MINI_PROJET_PHARMASSIST/indexer_documents.py
"""

from rag import DOSSIER_INDEX, construire_index, decouper_documents

print(f"{len(decouper_documents())} morceaux à indexer...")
for backend, resultat in construire_index().items():
    print(f"   Index {backend:6} : {resultat}")
print(f"Index sauvegardés dans {DOSSIER_INDEX}")
