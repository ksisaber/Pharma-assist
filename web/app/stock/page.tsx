"use client";

import { useEffect, useState } from "react";
import { lireJSON } from "@/lib/api";
import type { Produit } from "@/lib/types";

export default function Stock() {
  const [produits, setProduits] = useState<Produit[]>([]);
  const [reservations, setReservations] = useState(0);
  const [erreur, setErreur] = useState<string | null>(null);
  const [rupturesSeulement, setRupturesSeulement] = useState(false);

  // Lecture de l'inventaire une seule fois, à l'ouverture de la page
  useEffect(() => {
    lireJSON<{ produits: Produit[]; reservations_en_cours: number }>("/api/inventaire")
      .then((j) => (setProduits(j.produits), setReservations(j.reservations_en_cours), setErreur(null)))
      .catch((e) => setErreur((e as Error).message));
  }, []);

  // Liste affichée : tous les produits, ou seulement ceux dont le stock vaut 0
  const affiches = rupturesSeulement ? produits.filter((p) => p.stock === 0) : produits;

  return (
    <>
      <section className="section">
        <div className="surtitre">Inventaire · pharmacie.py</div>
        <h1 style={{ fontSize: "1.9rem" }}>Stock de la pharmacie</h1>
        <p className="intro">
          Vue du pharmacien : stock exact de chaque produit. Les agents, eux, ne voient qu'un stock arrondi.
        </p>
        {erreur && <div className="alerte-boite erreur" style={{ marginTop: 12 }}>API indisponible : {erreur}</div>}
        <div className="grille grille-3" style={{ marginTop: 16 }}>
          <div className="carte">
            <div className="chiffre">{reservations}</div>
            <div className="chiffre-legende">réservations en cours</div>
          </div>
        </div>
      </section>

      <section className="section">
        <div style={{ display: "flex", gap: 12, alignItems: "center", flexWrap: "wrap", marginBottom: 12 }}>
          <h2 style={{ margin: 0 }}>Produits <span className="pastille">{affiches.length}</span></h2>
          <div className="segment" role="radiogroup" aria-label="Filtre">
            <button className={!rupturesSeulement ? "actif" : ""} onClick={() => setRupturesSeulement(false)}>Tout</button>
            <button className={rupturesSeulement ? "actif" : ""} onClick={() => setRupturesSeulement(true)}>Ruptures seulement</button>
          </div>
        </div>
        <div className="table-defile">
          <table>
            <thead>
              <tr>
                <th>Nom</th><th>Présentation</th><th>Statut</th>
                <th className="nombre">Prix</th><th className="nombre">Stock</th>
              </tr>
            </thead>
            <tbody>
              {affiches.length === 0 && <tr><td colSpan={5} className="discret">Aucun produit à afficher.</td></tr>}
              {affiches.map((p) => (
                <tr key={p.id}>
                  <td>{p.nom}</td>
                  <td>{p.presentation}</td>
                  <td>{p.statut}</td>
                  <td className="nombre">{p.prix_eur.toLocaleString("fr-FR", { minimumFractionDigits: 2 })} €</td>
                  <td className="nombre">
                    {p.stock === 0 ? <span className="pastille rouge">rupture</span> : p.stock}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </>
  );
}
