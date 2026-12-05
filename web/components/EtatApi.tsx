"use client";

import { useEffect, useState } from "react";
import { lireJSON } from "@/lib/api";
import type { Sante } from "@/lib/types";

/** Témoin de connexion à l'API Python (serveur_web.py), rafraîchi toutes les 15 secondes. */
export default function EtatApi() {
  const [sante, setSante] = useState<Sante | null>(null);
  const [hors_ligne, setHorsLigne] = useState(false);

  useEffect(() => {
    let actif = true;
    const verifier = () =>
      lireJSON<Sante>("/api/sante")
        .then((s) => actif && (setSante(s), setHorsLigne(false)))
        .catch(() => actif && setHorsLigne(true));
    verifier();
    const minuteur = setInterval(verifier, 15000);
    return () => {
      actif = false;
      clearInterval(minuteur);
    };
  }, []);

  if (hors_ligne) {
    return (
      <span className="pastille rouge" title="Lancer : python serveur_web.py">
        <span className="point rouge" /> API hors ligne
      </span>
    );
  }
  if (!sante) return <span className="pastille">Connexion…</span>;
  return (
    <span className={`pastille ${sante.cle_api_presente ? "vert" : "ambre"}`} title={sante.modele}>
      <span className={`point ${sante.cle_api_presente ? "vert" : "ambre"}`} />
      {sante.cle_api_presente ? sante.modele.split("/").pop() : "clé API absente"}
    </span>
  );
}
