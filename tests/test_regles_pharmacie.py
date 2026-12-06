"""Règles métier de la pharmacie (pharmacie.py) : appliquées par le code, sans LLM."""

import pharmacie


def test_recherche_trouve_les_produits_et_leur_statut():
    produits = pharmacie.rechercher_produit("amoxicilline")["produits"]
    assert produits[0]["id"] == "P013"
    assert produits[0]["ordonnance_requise"] is True


def test_rupture_propose_un_equivalent_meme_substance_meme_dosage():
    resultat = pharmacie.verifier_disponibilite("P002", 1)
    assert resultat["quantite_disponible"] is False
    assert "2026-12-11" in resultat["disponibilite"]          # réappro dans 3 jours
    assert [e["id"] for e in resultat["equivalents_en_stock"]] == ["P003"]
    assert "pharmacien" in resultat["remarque"]


def test_produit_sur_ordonnance_avec_ordonnance_valide():
    resultat = pharmacie.reserver("CLI-001", "P013 x1")
    assert resultat["reservation_effectuee"] is True
    assert resultat["reference"] == "RES-1001"
    assert "ordonnance originale" in resultat["rappel"]
    assert pharmacie._stock()["P013"] == 17


def test_ordonnance_expiree_refusee():
    resultat = pharmacie.reserver("CLI-002", "P015 x1")
    assert resultat["reservation_effectuee"] is False
    assert "expirée" in resultat["refus"][0]


def test_produit_sur_ordonnance_sans_ordonnance_refuse():
    resultat = pharmacie.reserver("CLI-003", "P014 x1")
    assert resultat["reservation_effectuee"] is False
    assert "aucune ordonnance" in resultat["refus"][0]


def test_quantite_superieure_a_l_ordonnance_refusee():
    assert pharmacie.reserver("CLI-001", "P013 x2")["reservation_effectuee"] is False


def test_limite_sans_ordonnance_par_produit():
    resultat = pharmacie.reserver("CLI-003", "P001 x3")
    assert resultat["reservation_effectuee"] is False
    assert "maximum 2" in resultat["refus"][0]


def test_limite_par_substance_toutes_marques_confondues():
    resultat = pharmacie.reserver("CLI-003", "P001 x2, P003 x2")
    assert resultat["reservation_effectuee"] is False
    assert any("toutes marques confondues" in m for m in resultat["refus"])


def test_quota_de_reservations_en_cours():
    for _ in range(3):
        assert pharmacie.reserver("CLI-003", "P006 x1")["reservation_effectuee"]
    resultat = pharmacie.reserver("CLI-003", "P006 x1")
    assert resultat["reservation_effectuee"] is False
    assert "maximum 3" in resultat["refus"][0]


def test_stock_insuffisant():
    resultat = pharmacie.reserver("CLI-003", "P002 x1")
    assert "stock insuffisant" in resultat["refus"][0]


def test_reservation_tout_ou_rien():
    """Une ligne refusée : rien n'est réservé, le stock ne bouge pas."""
    avant = dict(pharmacie._stock())
    assert pharmacie.reserver("CLI-003", "P006 x1, P013 x1")["reservation_effectuee"] is False
    assert pharmacie._stock() == avant


def test_annulation_remet_en_stock():
    ref = pharmacie.reserver("CLI-003", "P006 x4")["reference"]
    assert pharmacie._stock()["P006"] == 56
    assert pharmacie.annuler_reservation("CLI-003", ref)["annulation_effectuee"] is True
    assert pharmacie._stock()["P006"] == 60


def test_impossible_d_annuler_la_reservation_d_un_autre_client():
    ref = pharmacie.reserver("CLI-001", "P013 x1")["reference"]
    resultat = pharmacie.annuler_reservation("CLI-003", ref)
    assert resultat["annulation_effectuee"] is False
    assert "au nom du client connecté" in resultat["erreur"]      # même message qu'une référence inconnue


def test_verifier_ordonnance_ne_revele_pas_le_contenu():
    resultat = pharmacie.verifier_ordonnance("CLI-001", "P013")
    assert resultat["ordonnance_valide_au_dossier"] is True
    assert "ORD-" not in str(resultat)


def test_heure_de_retrait_respecte_les_horaires():
    from datetime import datetime
    assert pharmacie._heure_de_retrait(datetime(2026, 12, 8, 10, 0)) == datetime(2026, 12, 8, 12, 0)
    assert pharmacie._heure_de_retrait(datetime(2026, 12, 8, 19, 0)) == datetime(2026, 12, 9, 10, 30)
    # samedi soir -> dimanche fermé -> lundi
    assert pharmacie._heure_de_retrait(datetime(2026, 12, 12, 19, 30)) == datetime(2026, 12, 14, 10, 30)


def test_pharmacie_de_garde_rotation_hebdomadaire():
    lundi, dimanche = pharmacie.pharmacie_de_garde("2026-12-14"), pharmacie.pharmacie_de_garde("2026-12-20")
    assert lundi["pharmacie_de_garde"] == dimanche["pharmacie_de_garde"]
    assert "9h00" in dimanche["horaires"]
    assert pharmacie.pharmacie_de_garde("hier")["ok"] is False


def test_lecture_du_format_de_commande():
    assert pharmacie.lire_commande("P004 x2, P006×1; p011 : 3") == [("P004", 2), ("P006", 1), ("p011", 3)]
    assert pharmacie.lire_commande([{"produit_id": "P001", "quantite": 2}]) == [("P001", 2)]


def test_recherche_exige_un_vrai_mot_pas_seulement_un_dosage():
    ids = [p["id"] for p in pharmacie.rechercher_produit("paracétamol 500 mg")["produits"]]
    assert ids[:2] == ["P002", "P003"] and "P009" not in ids


def test_plus_de_10_articles_refuse():
    """Onze articles en libre accès (chaque ligne dans sa limite) : refus, stock intact."""
    avant = dict(pharmacie._stock())
    resultat = pharmacie.reserver("CLI-003", "P006 x4, P011 x4, P008 x3")
    assert resultat["reservation_effectuee"] is False
    assert any("11 articles" in m and "maximum 10" in m for m in resultat["refus"])
    assert pharmacie._stock() == avant


def test_produit_inconnu_refuse():
    """Un produit absent du catalogue (P999) est refusé, stock intact."""
    avant = dict(pharmacie._stock())
    resultat = pharmacie.reserver("CLI-003", "P999 x1")
    assert resultat["reservation_effectuee"] is False
    assert "inconnu" in resultat["refus"][0]
    assert pharmacie._stock() == avant


def test_quantite_invalide_refusee():
    """Une quantité nulle ('P009 x0') ou illisible ('P009 deux') est refusée, stock intact."""
    avant = dict(pharmacie._stock())
    nulle = pharmacie.reserver("CLI-003", "P009 x0")
    assert nulle["reservation_effectuee"] is False
    assert "quantité invalide" in nulle["refus"][0]
    illisible = pharmacie.reserver("CLI-003", "P009 deux")
    assert illisible["reservation_effectuee"] is False
    assert pharmacie._stock() == avant
