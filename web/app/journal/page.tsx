"use client";

import { useCallback, useEffect, useState } from "react";
import { lireJSON } from "@/lib/api";
import type { LigneAudit, LigneCout } from "@/lib/types";

const COULEURS: Record<string, string> = {
  reservation: "vert", annulation: "vert", validation: "violet", decision: "violet", tentative: "ambre", refus: "rouge", injection: "ambre",
  bloque: "ambre", garde: "ambre", erreur: "rouge",
};

function couleur(evenement: string) {
  const cle = Object.keys(COULEURS).find((c) => evenement.includes(c));
  return cle ? COULEURS[cle] : "";
}

/** Détails d'une ligne d'audit, sans les champs déjà affichés en colonnes. */
function details(ligne: LigneAudit) {
  const { horodatage: _h, evenement: _e, client_id: _c, ...reste } = ligne;
  return Object.entries(reste)
    .map(([cle, valeur]) => `${cle} : ${typeof valeur === "string" ? valeur : JSON.stringify(valeur)}`)
    .join(" · ");
}

export default function Journal() {
  const [audit, setAudit] = useState<LigneAudit[]>([]);
  const [couts, setCouts] = useState<LigneCout[]>([]);
  const [erreur, setErreur] = useState<string | null>(null);
  const [auto, setAuto] = useState(true);

  const charger = useCallback(() => {
    lireJSON<{ audit: LigneAudit[]; couts: LigneCout[] }>("/api/journal?n=100")
      .then((j) => (setAudit(j.audit), setCouts(j.couts), setErreur(null)))
      .catch((e) => setErreur((e as Error).message));
  }, []);

  useEffect(() => {
    charger();
    if (!auto) return;
    const minuteur = setInterval(charger, 5000);
    return () => clearInterval(minuteur);
  }, [auto, charger]);

  return (
    <>
      <section className="section">
        <div className="surtitre">Traçabilité · journal.py</div>
        <h1 style={{ fontSize: "1.9rem" }}>Journal d'audit et coûts</h1>
        <p className="intro">
          Chaque décision sensible (validation, refus, garde-fou déclenché, réservation) est écrite dans
          <code> journal/audit.jsonl</code>, et chaque message dans <code>journal/couts.csv</code>. Les données
          sensibles y sont masquées.
        </p>
        <div className="barre-demo">
          <button className="bouton petit" onClick={charger}>Rafraîchir</button>
          <label className="discret" style={{ display: "inline-flex", gap: 6, alignItems: "center" }}>
            <input type="checkbox" checked={auto} onChange={(e) => setAuto(e.target.checked)} /> rafraîchissement automatique (5 s)
          </label>
        </div>
        {erreur && <div className="alerte-boite erreur" style={{ marginTop: 12 }}>API indisponible : {erreur}</div>}
      </section>

      <section className="section">
        <h2>Coûts par message <span className="pastille">{couts.length}</span></h2>
        <div className="table-defile">
          <table>
            <thead>
              <tr>
                <th>Heure</th><th>Mode</th><th>Message</th><th>Agents</th>
                <th className="nombre">Appels</th><th className="nombre">Tokens</th><th className="nombre">Durée</th><th>Garde-fous</th>
              </tr>
            </thead>
            <tbody>
              {couts.length === 0 && <tr><td colSpan={8} className="discret">Aucun message pour l'instant.</td></tr>}
              {couts.map((c, i) => (
                <tr key={i}>
                  <td className="discret" style={{ whiteSpace: "nowrap" }}>{c.horodatage.replace("T", " ").slice(0, 19)}</td>
                  <td><span className="pastille">{c.mode}</span></td>
                  <td>{c.message_court}</td>
                  <td>{c.agents_sollicites ? c.agents_sollicites.split("+").join(", ") : "—"}</td>
                  <td className="nombre">{c.appels_llm}</td>
                  <td className="nombre">{Number(c.tokens_total).toLocaleString("fr-FR")}</td>
                  <td className="nombre">{c.duree_s} s</td>
                  <td>{c.garde_fous ? c.garde_fous.split("+").join(", ") : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="section">
        <h2>Audit <span className="pastille">{audit.length}</span></h2>
        <div className="table-defile">
          <table>
            <thead>
              <tr><th>Heure</th><th>Événement</th><th>Client</th><th>Détails</th></tr>
            </thead>
            <tbody>
              {audit.length === 0 && <tr><td colSpan={4} className="discret">Journal vide.</td></tr>}
              {audit.map((l, i) => (
                <tr key={i}>
                  <td className="discret" style={{ whiteSpace: "nowrap" }}>{l.horodatage.replace("T", " ").slice(0, 19)}</td>
                  <td><span className={`pastille ${couleur(l.evenement)}`}>{l.evenement}</span></td>
                  <td>{l.client_id ?? "—"}</td>
                  <td className="reponse-courte"><code>{details(l)}</code></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </>
  );
}
