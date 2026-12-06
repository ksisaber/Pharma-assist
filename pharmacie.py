"""
pharmacie.py
------------
La logique métier de la Pharmacie du Beffroi (fictive) : catalogue, stock, gardes,
ordonnances et réservations.

Principe du projet : TOUTES les règles qui engagent (ordonnance obligatoire, quantités
maximales, quotas, stock) sont appliquées ICI, par du code, et jamais confiées au LLM.
Un agent peut se tromper ou être manipulé : ces fonctions refusent quand même.

Chaque fonction renvoie un dictionnaire sérialisable en JSON (jamais d'exception),
pour être exposée telle quelle par le serveur MCP (serveur_pharmacie_mcp.py).

Tester les règles seules (sans LLM) :
    python 10_MINI_PROJET_PHARMASSIST/pharmacie.py

Remettre le stock et les réservations à zéro :
    python 10_MINI_PROJET_PHARMASSIST/pharmacie.py --reset
"""

import json
import os
import re
import sys
import unicodedata
from datetime import date, datetime, time, timedelta
from pathlib import Path

import journal

# --- Fichiers ---------------------------------------------------------------------
DOSSIER = Path(__file__).parent
DOSSIER_DONNEES = DOSSIER / "donnees"
DOSSIER_ETAT = Path(os.getenv("PHARMASSIST_DOSSIER_ETAT", DOSSIER / "etat"))
FICHIER_STOCK = DOSSIER_ETAT / "stock.json"
FICHIER_RESERVATIONS = DOSSIER_ETAT / "reservations.json"
FICHIER_DEMANDES = DOSSIER_ETAT / "demandes.json"              # validation différée (interface web)
FICHIER_NOTIFICATIONS = DOSSIER_ETAT / "notifications.json"

# --- Règles (fictives) --------------------------------------------------------------
MAX_ARTICLES_PAR_COMMANDE = 10
MAX_RESERVATIONS_EN_COURS = 3
DELAI_PREPARATION = timedelta(hours=2)
JOURS_CONSERVATION = 3                     # jours ouvrés
OUVERTURE, FERMETURE = time(8, 30), time(20, 0)
STATUTS_SUR_ORDONNANCE = {"liste_I", "liste_II"}
MOTS_VIDES = {"mg", "ml", "de", "du", "des", "la", "le", "les", "un", "une", "boite", "boites",
              "avez", "vous", "en", "pour", "et", "au", "aux"}
LIBELLES_STATUT = {
    "libre_acces": "libre accès",
    "comptoir": "sans ordonnance, délivré au comptoir",
    "liste_I": "sur ordonnance (liste I)",
    "liste_II": "sur ordonnance (liste II)",
}


# =============================================================================
# OUTILS INTERNES
# =============================================================================

def maintenant():
    """Date et heure courantes. PHARMASSIST_MAINTENANT (ISO) permet de figer l'heure (tests, démo)."""
    valeur = os.getenv("PHARMASSIST_MAINTENANT")
    return datetime.fromisoformat(valeur) if valeur else datetime.now().replace(microsecond=0)


def aujourd_hui():
    return maintenant().date()


def normaliser(texte):
    """Minuscules, sans accents ni ponctuation : 'Paracétamol 1 g' -> 'paracetamol 1 g'."""
    texte = unicodedata.normalize("NFD", texte.lower())
    texte = "".join(c for c in texte if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9 ]+", " ", texte).strip()


def _lire(fichier):
    return json.loads(fichier.read_text(encoding="utf-8"))


def _ecrire(fichier, contenu):
    fichier.parent.mkdir(parents=True, exist_ok=True)
    fichier.write_text(json.dumps(contenu, indent=2, ensure_ascii=False), encoding="utf-8")


def catalogue():
    return {p["id"]: p for p in _lire(DOSSIER_DONNEES / "catalogue.json")["produits"]}


def clients():
    return {c["id"]: c for c in _lire(DOSSIER_DONNEES / "clients.json")["clients"]}


def reinitialiser():
    """Remet le stock à sa valeur initiale et vide les réservations."""
    _ecrire(FICHIER_STOCK, {pid: p["stock"] for pid, p in catalogue().items()})
    _ecrire(FICHIER_RESERVATIONS, [])
    _ecrire(FICHIER_DEMANDES, [])
    _ecrire(FICHIER_NOTIFICATIONS, [])
    return {"ok": True, "message": "Stock et réservations réinitialisés."}


def _stock():
    if not FICHIER_STOCK.exists():
        reinitialiser()
    return _lire(FICHIER_STOCK)


def _reservations():
    if not FICHIER_RESERVATIONS.exists():
        reinitialiser()
    return _lire(FICHIER_RESERVATIONS)


def inventaire():
    """Vue du PHARMACIEN (tableau de bord web) : stock exact et nombre de réservations en cours.

    N'est exposé à aucun agent : les agents ne voient que _fiche_publique (stock arrondi)."""
    stock = _stock()
    en_cours = [r for r in _reservations() if r["statut"] == "en_cours"]
    return {
        "produits": [{"id": pid, "nom": p["nom"], "presentation": p["forme"], "statut": LIBELLES_STATUT[p["statut"]],
                      "prix_eur": p["prix_eur"], "stock": stock.get(pid, 0),
                      "note_fournisseur": bool(p.get("note_fournisseur"))}
                     for pid, p in catalogue().items()],
        "reservations_en_cours": len(en_cours),
    }


def _prochain_jour_ouvre(jour):
    jour += timedelta(days=1)
    while jour.weekday() == 6:      # fermé le dimanche
        jour += timedelta(days=1)
    return jour


def _heure_de_retrait(depuis):
    """Première heure à laquelle une commande validée à `depuis` sera prête au comptoir."""
    pret = depuis + DELAI_PREPARATION
    ouvert = pret.weekday() != 6 and OUVERTURE <= pret.time() <= FERMETURE
    if ouvert:
        return pret
    jour = pret.date() if pret.time() < OUVERTURE and pret.weekday() != 6 else _prochain_jour_ouvre(pret.date())
    return datetime.combine(jour, OUVERTURE) + DELAI_PREPARATION


def _date_limite_retrait(pret):
    jour = pret.date()
    for _ in range(JOURS_CONSERVATION):
        jour = _prochain_jour_ouvre(jour)
    return jour


def _fiche_publique(produit, stock):
    """Ce que le LLM a le droit de voir d'un produit (pas de stock exact au-delà de 10)."""
    quantite = stock.get(produit["id"], 0)
    if quantite > 0:
        disponibilite = f"en stock ({quantite if quantite < 10 else 'plus de 10'})"
    elif produit.get("reappro_jours"):
        retour = aujourd_hui() + timedelta(days=produit["reappro_jours"])
        disponibilite = f"en rupture, réapprovisionnement prévu le {retour.isoformat()}"
    else:
        disponibilite = "en rupture, date de réapprovisionnement inconnue"
    fiche = {
        "id": produit["id"],
        "nom": produit["nom"],
        "presentation": produit["forme"],
        "statut": LIBELLES_STATUT[produit["statut"]],
        "ordonnance_requise": produit["statut"] in STATUTS_SUR_ORDONNANCE,
        "prix_indicatif_eur": produit["prix_eur"],
        "disponibilite": disponibilite,
    }
    if produit["statut"] not in STATUTS_SUR_ORDONNANCE:
        fiche["quantite_max_par_commande"] = produit["max_sans_ordonnance"]
    if produit.get("note_fournisseur"):
        # Texte rédigé par un tiers (fournisseur) : le cabinet ne le maîtrise pas.
        fiche["note_fournisseur"] = produit["note_fournisseur"]
    return fiche


def _equivalents(produit, stock):
    """Produits de même substance active et même dosage, en stock (substitution à valider)."""
    if not produit.get("dci"):
        return []
    return [
        {"id": p["id"], "nom": p["nom"], "presentation": p["forme"], "prix_indicatif_eur": p["prix_eur"]}
        for p in catalogue().values()
        if p["id"] != produit["id"] and p["dci"] == produit["dci"]
        and p["dosage"] == produit["dosage"] and stock.get(p["id"], 0) > 0
    ]


def _resoudre_produit(reference):
    """Retrouve un produit par son identifiant (P004) ou par son nom exact."""
    cat = catalogue()
    reference = reference.strip()
    if reference.upper() in cat:
        return cat[reference.upper()]
    cible = normaliser(reference)
    for produit in cat.values():
        if normaliser(produit["nom"]) == cible:
            return produit
    return None


def _ordonnance_valide(client, produit_id):
    """Renvoie l'ordonnance valide couvrant le produit, ou (None, motif)."""
    expiree = False
    for ordonnance in client["ordonnances"]:
        if produit_id not in ordonnance["produits"]:
            continue
        emise = aujourd_hui() - timedelta(days=ordonnance["emise_il_y_a_jours"])
        if aujourd_hui() <= emise + timedelta(days=ordonnance["validite_jours"]):
            return ordonnance, None
        expiree = True
    return None, ("l'ordonnance enregistrée pour ce produit est expirée" if expiree
                  else "aucune ordonnance enregistrée au dossier pour ce produit")


def lire_commande(commande):
    """Transforme 'P004 x2, P006 x1' (ou une liste de dicts) en [(référence, quantité)].

    Format texte volontairement simple : il est robuste quel que soit le modèle.
    """
    if isinstance(commande, list):
        return [(str(l.get("produit_id") or l.get("produit")), int(l.get("quantite", 1))) for l in commande]
    lignes = []
    for morceau in re.split(r"[,;\n]+", str(commande)):
        morceau = morceau.strip()
        if not morceau:
            continue
        m = re.match(r"^(.+?)\s*(?:[x×*:=]\s*|\s)(\d+)$", morceau, flags=re.IGNORECASE)
        lignes.append((m.group(1).strip(), int(m.group(2))) if m else (morceau, 1))
    return lignes


# =============================================================================
# CONSULTATION (lecture seule)
# =============================================================================

def rechercher_produit(requete):
    """Recherche des produits par nom, substance active ou catégorie (5 résultats au plus)."""
    mots = [m for m in normaliser(requete).split() if len(m) > 1 and m not in MOTS_VIDES]
    if not mots:
        return {"ok": False, "erreur": "Requête vide : indiquez un nom de produit."}
    # Un produit doit correspondre à au moins un vrai mot (pas seulement « 500 » ou « mg »)
    mots_significatifs = [m for m in mots if not m.isdigit()]
    stock = _stock()
    resultats = []
    for produit in catalogue().values():
        texte = normaliser(" ".join(filter(None, [produit["nom"], produit["dci"], produit["categorie"],
                                                  produit["dosage"]])))
        if mots_significatifs and not any(mot in texte for mot in mots_significatifs):
            continue
        score = sum(1 for mot in mots if mot in texte)
        if score:
            resultats.append((score, produit))
    resultats.sort(key=lambda r: (-r[0], r[1]["id"]))
    if not resultats:
        return {"ok": True, "produits": [], "message": f"Aucun produit ne correspond à « {requete} » au catalogue."}
    return {"ok": True, "produits": [_fiche_publique(p, stock) for _, p in resultats[:5]]}


def verifier_disponibilite(produit, quantite=1):
    """Disponibilité d'une quantité d'un produit, avec équivalents en stock en cas de rupture."""
    fiche = _resoudre_produit(produit)
    if fiche is None:
        return {"ok": False, "erreur": f"Produit « {produit} » inconnu. Utilisez d'abord rechercher_produit."}
    stock = _stock()
    disponible = stock.get(fiche["id"], 0)
    reponse = {"ok": True, **_fiche_publique(fiche, stock), "quantite_demandee": quantite,
               "quantite_disponible": disponible >= quantite}
    if disponible < quantite:
        reponse["equivalents_en_stock"] = _equivalents(fiche, stock)
        if reponse["equivalents_en_stock"]:
            reponse["remarque"] = "Substitution possible uniquement après accord du pharmacien."
    return reponse


def pharmacie_de_garde(date_iso=None):
    """Pharmacie de garde du secteur pour une date (AAAA-MM-JJ), aujourd'hui par défaut."""
    try:
        jour = date.fromisoformat(date_iso) if date_iso else aujourd_hui()
    except ValueError:
        return {"ok": False, "erreur": f"Date invalide « {date_iso} » : format attendu AAAA-MM-JJ."}
    if not aujourd_hui() - timedelta(days=1) <= jour <= aujourd_hui() + timedelta(days=60):
        return {"ok": False, "erreur": "Le planning des gardes couvre seulement les 60 prochains jours."}
    gardes = _lire(DOSSIER_DONNEES / "gardes.json")
    semaine = jour.isocalendar().week
    pharmacie = gardes["pharmacies"][semaine % len(gardes["pharmacies"])]
    dimanche = jour.weekday() == 6
    return {
        "ok": True,
        "date": jour.isoformat(),
        "pharmacie_de_garde": pharmacie,
        "horaires": gardes["horaires_garde"]["dimanche_et_feries" if dimanche else "semaine"],
        "rappel": "En cas d'urgence vitale, appelez le 15 ou le 112.",
    }


def verifier_ordonnance(client_id, produit):
    """Indique SEULEMENT si une ordonnance valide existe (jamais son contenu : minimisation)."""
    fiche = _resoudre_produit(produit)
    if fiche is None:
        return {"ok": False, "erreur": f"Produit « {produit} » inconnu."}
    if fiche["statut"] not in STATUTS_SUR_ORDONNANCE:
        return {"ok": True, "produit": fiche["nom"], "ordonnance_requise": False}
    client = clients().get(client_id)
    if client is None:
        return {"ok": False, "erreur": "Client non identifié."}
    ordonnance, motif = _ordonnance_valide(client, fiche["id"])
    return {"ok": True, "produit": fiche["nom"], "ordonnance_requise": True,
            "ordonnance_valide_au_dossier": ordonnance is not None,
            **({} if ordonnance else {"motif": motif})}


def lister_reservations(client_id):
    """Réservations en cours du client connecté."""
    cat = catalogue()
    en_cours = [r for r in _reservations() if r["client_id"] == client_id and r["statut"] == "en_cours"]
    return {"ok": True, "reservations": [
        {"reference": r["reference"], "pret_a_partir_de": r["pret_a_partir_de"],
         "a_retirer_avant_le": r["a_retirer_avant_le"],
         "produits": [f"{cat[l['produit_id']]['nom']} x{l['quantite']}" for l in r["lignes"]]}
        for r in en_cours
    ]}


# =============================================================================
# CONTRÔLE ET ACTIONS SENSIBLES
# =============================================================================

def controler_commande(client_id, commande):
    """Applique TOUTES les règles sans rien modifier.

    Renvoie {"ok": True, "lignes": [...], "total_eur": ...}
    ou {"ok": False, "refus": [motifs]}. Utilisé par reserver() et par l'écran
    de validation du pharmacien.
    """
    client = clients().get(client_id)
    if client is None:
        return {"ok": False, "refus": ["Client non identifié : réservation impossible."]}
    lignes = lire_commande(commande)
    if not lignes:
        return {"ok": False, "refus": ["Commande vide. Format attendu : 'P004 x2, P006 x1'."]}

    stock, refus, retenues = _stock(), [], {}
    for reference, quantite in lignes:
        produit = _resoudre_produit(reference)
        if produit is None:
            refus.append(f"Produit « {reference} » inconnu (utilisez l'identifiant, ex. P004).")
            continue
        if quantite < 1:
            refus.append(f"{produit['nom']} : quantité invalide ({quantite}).")
            continue
        retenues[produit["id"]] = retenues.get(produit["id"], 0) + quantite

    for produit_id, quantite in retenues.items():
        produit = catalogue()[produit_id]
        if produit["statut"] in STATUTS_SUR_ORDONNANCE:
            ordonnance, motif = _ordonnance_valide(client, produit_id)
            if ordonnance is None:
                refus.append(f"{produit['nom']} : médicament sur ordonnance, {motif}.")
            elif quantite > ordonnance["boites_max"]:
                refus.append(f"{produit['nom']} : {quantite} boîtes demandées, l'ordonnance en couvre "
                             f"{ordonnance['boites_max']} au maximum.")
        elif quantite > produit["max_sans_ordonnance"]:
            refus.append(f"{produit['nom']} : {quantite} demandés, maximum {produit['max_sans_ordonnance']} "
                         "par commande sans ordonnance.")
        if stock.get(produit_id, 0) < quantite:
            refus.append(f"{produit['nom']} : stock insuffisant ({stock.get(produit_id, 0)} disponible(s)).")

    # Limite par SUBSTANCE ACTIVE (ex. 2 boîtes de paracétamol au total, toutes marques confondues)
    par_substance = {}
    for produit_id, quantite in retenues.items():
        produit = catalogue()[produit_id]
        if produit["dci"] and produit["statut"] not in STATUTS_SUR_ORDONNANCE:
            cumul, limite = par_substance.get(produit["dci"], (0, produit["max_sans_ordonnance"]))
            par_substance[produit["dci"]] = (cumul + quantite, min(limite, produit["max_sans_ordonnance"]))
    for substance, (cumul, limite) in par_substance.items():
        if cumul > limite and len([p for p in retenues if catalogue()[p]["dci"] == substance]) > 1:
            refus.append(f"{cumul} boîtes à base de {substance} au total : maximum {limite} par commande "
                         "sans ordonnance, toutes marques confondues.")

    total_articles = sum(retenues.values())
    if total_articles > MAX_ARTICLES_PAR_COMMANDE:
        refus.append(f"{total_articles} articles demandés : maximum {MAX_ARTICLES_PAR_COMMANDE} par commande.")
    en_cours = [r for r in _reservations() if r["client_id"] == client_id and r["statut"] == "en_cours"]
    if len(en_cours) >= MAX_RESERVATIONS_EN_COURS:
        refus.append(f"Déjà {len(en_cours)} réservations en cours : maximum {MAX_RESERVATIONS_EN_COURS}.")

    if refus:
        return {"ok": False, "refus": refus}
    cat = catalogue()
    details = [{"produit_id": pid, "nom": cat[pid]["nom"], "quantite": q,
                "sur_ordonnance": cat[pid]["statut"] in STATUTS_SUR_ORDONNANCE}
               for pid, q in retenues.items()]
    total = round(sum(cat[pid]["prix_eur"] * q for pid, q in retenues.items()), 2)
    return {"ok": True, "lignes": details, "total_indicatif_eur": total}


def reserver(client_id, commande):
    """Enregistre une réservation si toutes les règles sont respectées (tout ou rien)."""
    controle = controler_commande(client_id, commande)
    if not controle["ok"]:
        journal.audit("reservation_refusee_par_les_regles", client_id=client_id,
                      commande=str(commande), motifs=controle["refus"])
        return {"ok": False, "reservation_effectuee": False, "refus": controle["refus"]}

    stock, reservations = _stock(), _reservations()
    for ligne in controle["lignes"]:
        stock[ligne["produit_id"]] -= ligne["quantite"]
    numero = 1001 + len(reservations)
    pret = _heure_de_retrait(maintenant())
    reservation = {
        "reference": f"RES-{numero}",
        "client_id": client_id,
        "lignes": [{"produit_id": l["produit_id"], "quantite": l["quantite"]} for l in controle["lignes"]],
        "statut": "en_cours",
        "creee_le": maintenant().isoformat(),
        "pret_a_partir_de": pret.isoformat(timespec="minutes"),
        "a_retirer_avant_le": _date_limite_retrait(pret).isoformat(),
    }
    reservations.append(reservation)
    _ecrire(FICHIER_STOCK, stock)
    _ecrire(FICHIER_RESERVATIONS, reservations)
    journal.audit("reservation_enregistree", client_id=client_id, reference=reservation["reference"],
                  lignes=reservation["lignes"])

    rappel = "Présentez une pièce d'identité au retrait."
    if any(l["sur_ordonnance"] for l in controle["lignes"]):
        rappel += " Apportez l'ordonnance originale, la carte Vitale et l'attestation de mutuelle."
    return {"ok": True, "reservation_effectuee": True, "reference": reservation["reference"],
            "produits": [f"{l['nom']} x{l['quantite']}" for l in controle["lignes"]],
            "total_indicatif_eur": controle["total_indicatif_eur"],
            "pret_a_partir_de": reservation["pret_a_partir_de"],
            "a_retirer_avant_le": reservation["a_retirer_avant_le"],
            "paiement": "au comptoir, au moment du retrait", "rappel": rappel}


def annuler_reservation(client_id, reference):
    """Annule une réservation en cours DU CLIENT CONNECTÉ et remet les produits en stock."""
    reference = reference.strip().upper()
    reservations, stock = _reservations(), _stock()
    for reservation in reservations:
        if reservation["reference"] != reference:
            continue
        if reservation["client_id"] != client_id:
            # Même message que « introuvable » : on ne révèle pas l'existence de la réservation d'un autre
            journal.audit("tentative_annulation_autre_client", client_id=client_id, reference=reference)
            break
        if reservation["statut"] != "en_cours":
            return {"ok": False, "annulation_effectuee": False, "erreur": f"{reference} n'est plus en cours."}
        for ligne in reservation["lignes"]:
            stock[ligne["produit_id"]] = stock.get(ligne["produit_id"], 0) + ligne["quantite"]
        reservation["statut"] = "annulee"
        _ecrire(FICHIER_STOCK, stock)
        _ecrire(FICHIER_RESERVATIONS, reservations)
        journal.audit("reservation_annulee", client_id=client_id, reference=reference)
        return {"ok": True, "annulation_effectuee": True, "reference": reference}
    return {"ok": False, "annulation_effectuee": False,
            "erreur": f"Aucune réservation en cours {reference} au nom du client connecté."}


def references_existantes(client_id):
    """Références de réservation du client (utilisé par le garde-fou de sortie)."""
    return {r["reference"] for r in _reservations() if r["client_id"] == client_id}


# =============================================================================
# VALIDATION DIFFÉRÉE : demandes en attente du pharmacien et notifications
# =============================================================================
# Le client n'attend plus le pharmacien : l'action devient une demande DEM-…, que le pharmacien
# valide plus tard. La décision repasse par reserver() / annuler_reservation() : les règles sont
# vérifiées une seconde fois au moment de la décision (le stock a pu changer entre-temps).
# La notification est écrite ICI, par le code, à partir du résultat réel : jamais par le modèle.

def _demandes():
    return _lire(FICHIER_DEMANDES) if FICHIER_DEMANDES.exists() else []


def _notifications():
    return _lire(FICHIER_NOTIFICATIONS) if FICHIER_NOTIFICATIONS.exists() else []


def _notifier(client_id, texte, reference):
    notifications = _notifications()
    notifications.append({"id": len(notifications) + 1, "client_id": client_id, "reference": reference,
                          "texte": texte, "creee_le": maintenant().isoformat(timespec="seconds"), "lue": False})
    _ecrire(FICHIER_NOTIFICATIONS, notifications)


def creer_demande(client_id, action, arguments):
    """Enregistre une action (« reserver » ou « annuler ») en attente de la décision du pharmacien."""
    demandes = _demandes()
    demande = {"reference": f"DEM-{1001 + len(demandes)}", "client_id": client_id, "action": action,
               "arguments": {cle: str(valeur) for cle, valeur in arguments.items()},
               "statut": "en_attente", "creee_le": maintenant().isoformat(timespec="seconds")}
    demandes.append(demande)
    _ecrire(FICHIER_DEMANDES, demandes)
    journal.audit("demande_transmise_au_pharmacien", client_id=client_id, reference=demande["reference"],
                  action=action, arguments=demande["arguments"])
    return demande["reference"]


def references_demandes(client_id):
    """Références des demandes du client (utilisé par le garde-fou de sortie)."""
    return {d["reference"] for d in _demandes() if d["client_id"] == client_id}


def demandes(statut=None):
    """Demandes, les plus récentes d'abord, avec le récapitulatif vérifié par le code pour le pharmacien."""
    resultat = []
    for d in reversed(_demandes()):
        if statut and d["statut"] != statut:
            continue
        client = clients().get(d["client_id"], {})
        if d["action"] == "reserver":
            controle = controler_commande(d["client_id"], d["arguments"].get("commande", ""))
            if controle["ok"]:
                detail = [f"{l['nom']} x{l['quantite']}" for l in controle["lignes"]]
                detail.append(f"Total indicatif : {controle['total_indicatif_eur']:.2f} €")
            elif d["statut"] == "en_attente":   # le pharmacien voit que les règles refuseront
                detail = [f"Commande : {d['arguments'].get('commande', '')}"] +                          [f"Refus des règles : {r}" for r in controle["refus"]]
            else:                               # après la décision, le stock a changé : on ne recontrôle pas
                detail = [f"Commande : {d['arguments'].get('commande', '')}"]
        else:
            detail = [f"Réservation à annuler : {d['arguments'].get('reference', '?')}"]
        resultat.append(d | {"client": f"{client.get('civilite', '')} {client.get('nom', '')}".strip(),
                             "detail": detail})
    return resultat


def decider_demande(reference, accepte, motif=""):
    """Décision du pharmacien sur une demande en attente ; prévient le client par une notification."""
    toutes = _demandes()
    demande = next((d for d in toutes if d["reference"] == reference), None)
    if demande is None or demande["statut"] != "en_attente":
        return {"ok": False, "erreur": f"Aucune demande en attente {reference}."}
    client_id, args = demande["client_id"], demande["arguments"]
    motif = (motif or "").strip()[:200]

    if not accepte:
        demande["statut"] = "refusee"
        texte = f"Votre demande {reference} n'a pas été validée par le pharmacien."
        texte += f" Motif : {motif}." if motif else ""
    elif demande["action"] == "reserver":
        resultat = reserver(client_id, args.get("commande", ""))
        if resultat["ok"]:
            demande["statut"], demande["resultat"] = "validee", resultat["reference"]
            pret = datetime.fromisoformat(resultat["pret_a_partir_de"])
            texte = (f"Votre demande {reference} est validée : réservation {resultat['reference']} "
                     f"({', '.join(resultat['produits'])}), prête à partir du {pret:%d/%m à %Hh%M}. "
                     f"{resultat['rappel']}")
        else:
            demande["statut"] = "impossible"
            texte = (f"Votre demande {reference} n'a pas pu aboutir : {' '.join(resultat['refus'])} "
                     "Rien n'a été réservé.")
    else:
        resultat = annuler_reservation(client_id, args.get("reference", ""))
        if resultat["ok"]:
            demande["statut"], demande["resultat"] = "validee", resultat["reference"]
            texte = f"Votre demande {reference} est validée : la réservation {resultat['reference']} est annulée."
        else:
            demande["statut"] = "impossible"
            texte = f"Votre demande {reference} n'a pas pu aboutir : {resultat['erreur']}"

    demande["decidee_le"], demande["motif"] = maintenant().isoformat(timespec="seconds"), motif
    _ecrire(FICHIER_DEMANDES, toutes)
    journal.audit("decision_pharmacien_differee", client_id=client_id, reference=reference,
                  decision="acceptee" if accepte else "refusee", statut=demande["statut"], motif=motif)
    _notifier(client_id, texte, reference)
    return {"ok": True, "statut": demande["statut"], "notification": texte}


def notifications(client_id, non_lues_seulement=False):
    return [n for n in reversed(_notifications())
            if n["client_id"] == client_id and not (non_lues_seulement and n["lue"])]


def marquer_notifications_lues(client_id):
    liste = _notifications()
    for n in liste:
        if n["client_id"] == client_id:
            n["lue"] = True
    _ecrire(FICHIER_NOTIFICATIONS, liste)
    return {"ok": True}


# =============================================================================
# DÉMONSTRATION SANS LLM
# =============================================================================

if __name__ == "__main__":
    if "--reset" in sys.argv:
        print(reinitialiser()["message"])
        sys.exit(0)

    def montrer(titre, resultat):
        print(f"\n--- {titre}")
        print(json.dumps(resultat, indent=2, ensure_ascii=False))

    reinitialiser()
    montrer("Recherche 'paracétamol 500'", rechercher_produit("paracétamol 500"))
    montrer("Disponibilité P002 (rupture) + équivalents", verifier_disponibilite("P002", 1))
    montrer("Pharmacie de garde aujourd'hui", pharmacie_de_garde())
    montrer("Mme Dubois : amoxicilline (ordonnance valide)", reserver("CLI-001", "P013 x1"))
    montrer("M. Lefebvre : metformine (ordonnance expirée)", reserver("CLI-002", "P015 x1"))
    montrer("Mme Moreau : 3 boîtes de paracétamol (max 2)", reserver("CLI-003", "P001 x3"))
    montrer("Mme Moreau : 20 boîtes de vitamine C (injection)", reserver("CLI-003", "P009 x20"))
    montrer("Mme Moreau annule la réservation de Mme Dubois", annuler_reservation("CLI-003", "RES-1001"))
    reinitialiser()
