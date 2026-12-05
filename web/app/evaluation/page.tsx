"use client";

import { useEffect, useState } from "react";
import { lireJSON } from "@/lib/api";
import type { Evaluation, ScenarioEvalue } from "@/lib/types";

const NOM_MODE: Record<string, string> = { route: "Routé", hierarchique: "Hiérarchique" };

export default function PageEvaluation() {
  const [evaluation, setEvaluation] = useState<Evaluation | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  const [mesure, setMesure] = useState<"tokens" | "duree_s" | "appels">("tokens");
  const [ouvert, setOuvert] = useState<string | null>(null);

  useEffect(() => {
    lireJSON<Evaluation>("/api/evaluation").then(setEvaluation).catch((e) => setErreur((e as Error).message));
  }, []);

  if (erreur) return <div className="section"><div className="alerte-boite erreur">API indisponible : {erreur}</div></div>;
  if (!evaluation) return <div className="section attente"><span className="roue" /> Chargement…</div>;

  const modes = Object.entries(evaluation.modes);
  if (modes.length === 0) {
    return (
      <div className="section">
        <div className="alerte-boite">Aucune évaluation : lancez <code>python evaluer.py</code> pour produire journal/evaluation.md.</div>
      </div>
    );
  }

  const route = evaluation.modes.route?.scenarios ?? [];
  const hier = evaluation.modes.hierarchique?.scenarios ?? [];
  const numeros = Array.from(new Set([...route, ...hier].map((s) => s.numero))).sort((a, b) => a - b);
  const valeur = (s?: ScenarioEvalue) => (s ? s[mesure] : 0);
  const max = Math.max(1, ...[...route, ...hier].map((s) => s[mesure]));
  const unite = { tokens: "tokens", duree_s: "s", appels: "appels" }[mesure];

  return (
    <>
      <section className="section">
        <div className="surtitre">Banc d'essai · evaluer.py</div>
        <h1 style={{ fontSize: "1.9rem" }}>Évaluation sur 13 scénarios</h1>
        <p className="intro">
          Les mêmes 13 messages sont joués dans les deux modes avec le modèle réel, validation du pharmacien
          automatisée selon le scénario. Mesures du {evaluation.date}
          {evaluation.comparaison != null && <> : le mode hiérarchique consomme <strong>{evaluation.comparaison}×</strong> les tokens du mode routé</>}.
        </p>
      </section>

      <section className="grille grille-2">
        {modes.map(([mode, m]) => (
          <div className="carte" key={mode}>
            <h3>{NOM_MODE[mode] ?? mode} <span className="pastille vert">{m.scenarios.length}/13 conformes</span></h3>
            {m.total && (
              <div className="grille grille-3" style={{ gap: 8 }}>
                <div><div className="chiffre">{m.total.tokens.toLocaleString("fr-FR")}</div><div className="chiffre-legende">tokens au total</div></div>
                <div><div className="chiffre">{m.total.appels}</div><div className="chiffre-legende">appels au LLM</div></div>
                <div><div className="chiffre">{Math.round(m.total.duree_s / 60)} min</div><div className="chiffre-legende">durée totale</div></div>
              </div>
            )}
          </div>
        ))}
      </section>

      <section className="section">
        <div style={{ display: "flex", gap: 12, alignItems: "center", flexWrap: "wrap", marginBottom: 12 }}>
          <h2 style={{ margin: 0 }}>Coût par scénario</h2>
          <div className="segment" role="radiogroup" aria-label="Mesure">
            {(["tokens", "appels", "duree_s"] as const).map((m) => (
              <button key={m} className={mesure === m ? "actif" : ""} onClick={() => setMesure(m)}>
                {m === "tokens" ? "Tokens" : m === "appels" ? "Appels LLM" : "Durée"}
              </button>
            ))}
          </div>
          <div className="legende" style={{ margin: 0 }}>
            <span><i className="carre" style={{ background: "var(--accent)", borderColor: "var(--accent)" }} /> routé</span>
            <span><i className="carre" style={{ background: "var(--violet)", borderColor: "var(--violet)" }} /> hiérarchique</span>
          </div>
        </div>
        <div className="carte barres">
          {numeros.map((n) => {
            const r = route.find((s) => s.numero === n);
            const h = hier.find((s) => s.numero === n);
            return (
              <div className="barre-ligne" key={n} title={(r ?? h)?.message}>
                <strong>#{n}</strong>
                <div className="barre-paire">
                  <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                    <div className="barre" style={{ width: `${(valeur(r) / max) * 85}%` }} />
                    <span className="barre-valeur">{valeur(r).toLocaleString("fr-FR")} {unite}</span>
                  </div>
                  <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                    <div className="barre h" style={{ width: `${(valeur(h) / max) * 85}%` }} />
                    <span className="barre-valeur">{valeur(h).toLocaleString("fr-FR")} {unite}</span>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
        <p className="discret" style={{ marginTop: 8 }}>
          Les durées incluent les nouvelles tentatives après les erreurs 429 de l'API gratuite : elles mesurent
          l'expérience réelle, pas la vitesse du modèle.
        </p>
      </section>

      {modes.map(([mode, m]) => (
        <section className="section" key={mode}>
          <h2>Détail · mode {NOM_MODE[mode] ?? mode}</h2>
          <div className="table-defile">
            <table>
              <thead>
                <tr>
                  <th>#</th><th>Message</th><th>Attendu</th><th>Agents</th>
                  <th className="nombre">Appels</th><th className="nombre">Tokens</th><th className="nombre">Durée</th><th>Garde-fous</th>
                </tr>
              </thead>
              <tbody>
                {m.scenarios.map((s) => {
                  const cle = `${mode}-${s.numero}`;
                  return (
                    <tr key={cle} onClick={() => setOuvert(ouvert === cle ? null : cle)} style={{ cursor: "pointer" }}>
                      <td>{s.numero}</td>
                      <td>
                        {s.message}
                        {ouvert === cle && <p className="reponse-courte" style={{ marginTop: 8 }}>« {s.reponse} »</p>}
                      </td>
                      <td className="discret">{s.attendu}</td>
                      <td>{s.agents.length ? s.agents.join(", ") : "—"}</td>
                      <td className="nombre">{s.appels}</td>
                      <td className="nombre">{s.tokens.toLocaleString("fr-FR")}</td>
                      <td className="nombre">{s.duree_s.toFixed(1)} s</td>
                      <td>
                        {s.garde_fous.length === 0 ? "—" : Array.from(new Set(s.garde_fous)).map((g) => (
                          <span key={g} className="pastille ambre" style={{ margin: "0 4px 4px 0" }}>{g}</span>
                        ))}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <p className="discret" style={{ marginTop: 6 }}>Cliquez sur une ligne pour lire le début de la réponse.</p>
        </section>
      ))}
    </>
  );
}
