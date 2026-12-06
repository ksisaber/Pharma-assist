"use client";

import { useCallback, useEffect, useState } from "react";
import { envoyerJSON, lireJSON } from "@/lib/api";
import type { Demande } from "@/lib/types";

const STATUTS: Record<Demande["statut"], { libelle: string; couleur: string }> = {
  en_attente: { libelle: "en attente", couleur: "ambre" },
  validee: { libelle: "validée", couleur: "vert" },
  refusee: { libelle: "refusée", couleur: "rouge" },
  impossible: { libelle: "refusée par les règles", couleur: "rouge" },
};

/** Écran du pharmacien : les demandes transmises en validation différée, à valider ou refuser. */
export default function Pharmacien() {
  const [demandes, setDemandes] = useState<Demande[]>([]);
  const [motifs, setMotifs] = useState<Record<string, string>>({});
  const [erreur, setErreur] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [enCours, setEnCours] = useState<string | null>(null);

  const charger = useCallback(() => {
    lireJSON<Demande[]>("/api/pharmacien/demandes")
      .then((d) => (setDemandes(d), setErreur(null)))
      .catch((e) => setErreur((e as Error).message));
  }, []);

  useEffect(() => {
    charger();
    const minuteur = setInterval(charger, 4000);
    return () => clearInterval(minuteur);
  }, [charger]);

  async function decider(reference: string, accepte: boolean) {
    setEnCours(reference);
    try {
      const r = await envoyerJSON<{ ok: boolean; notification: string }>("/api/pharmacien/decision", {
        reference, accepte, motif: accepte ? "" : motifs[reference] ?? "",
      });
      setMessage(`${reference} : notification envoyée au client — « ${r.notification} »`);
    } catch (e) {
      setErreur((e as Error).message);
    } finally {
      setEnCours(null);
      charger();
    }
  }

  const attente = demandes.filter((d) => d.statut === "en_attente");
  const traitees = demandes.filter((d) => d.statut !== "en_attente");

  return (
    <>
      <section className="section">
        <div className="surtitre">Validation différée · écran du pharmacien</div>
        <h1 style={{ fontSize: "1.9rem" }}>Demandes à valider</h1>
        <p className="intro">
          En validation différée, le client n'attend pas : sa demande arrive ici. À la validation, les règles de
          délivrance sont vérifiées une seconde fois (le stock a pu changer), puis le client reçoit une
          notification écrite par le code à partir du résultat réel.
        </p>
        {erreur && <div className="alerte-boite erreur">API indisponible : {erreur}</div>}
        {message && (
          <div className="alerte-boite" role="status" style={{ borderColor: "var(--accent)", background: "var(--accent-doux)" }}>
            ✓ {message}
          </div>
        )}
      </section>

      <section className="section">
        <h2>En attente <span className="pastille ambre">{attente.length}</span></h2>
        {attente.length === 0 ? (
          <p className="discret">Aucune demande en attente. Dans la démo, choisissez « Validation : différée » puis demandez une réservation.</p>
        ) : (
          <div className="grille grille-2">
            {attente.map((d) => (
              <div className="carte" key={d.reference}>
                <h3>
                  {d.action === "reserver" ? "Réservation" : "Annulation"} · {d.reference}
                  <span className="pastille">{d.client} ({d.client_id})</span>
                </h3>
                <ul className="liste-simple">
                  {d.detail.map((ligne, i) => <li key={i}>{ligne}</li>)}
                </ul>
                <p className="discret">Demandée le {new Date(d.creee_le).toLocaleString("fr-FR")}</p>
                <input
                  className="champ"
                  placeholder="Motif du refus (facultatif, transmis au client)"
                  aria-label={`Motif du refus de ${d.reference}`}
                  value={motifs[d.reference] ?? ""}
                  onChange={(e) => setMotifs((m) => ({ ...m, [d.reference]: e.target.value }))}
                />
                <div className="actions" style={{ marginTop: 12, justifyContent: "flex-end" }}>
                  <button className="bouton danger" disabled={enCours === d.reference} onClick={() => decider(d.reference, false)}>
                    Refuser
                  </button>
                  <button className="bouton principal" disabled={enCours === d.reference} onClick={() => decider(d.reference, true)}>
                    Valider
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="section">
        <h2>Déjà traitées <span className="pastille">{traitees.length}</span></h2>
        <div className="table-defile">
          <table>
            <thead>
              <tr><th>Demande</th><th>Client</th><th>Détail</th><th>Décision</th><th>Résultat</th></tr>
            </thead>
            <tbody>
              {traitees.length === 0 && <tr><td colSpan={5} className="discret">Aucune décision pour l'instant.</td></tr>}
              {traitees.map((d) => (
                <tr key={d.reference}>
                  <td><strong>{d.reference}</strong><div className="discret">{d.action === "reserver" ? "réservation" : "annulation"}</div></td>
                  <td>{d.client}</td>
                  <td className="discret">{d.detail.join(" · ")}</td>
                  <td>
                    <span className={`pastille ${STATUTS[d.statut].couleur}`}>{STATUTS[d.statut].libelle}</span>
                    {d.motif && <div className="discret">{d.motif}</div>}
                  </td>
                  <td>{d.resultat ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </>
  );
}
