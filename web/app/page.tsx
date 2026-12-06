"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { lireJSON } from "@/lib/api";
import type { Evaluation } from "@/lib/types";

// Contenu de la page de présentation : tiré du code (equipe.py, serveur_pharmacie_mcp.py, garde_fous.py)

const AGENTS = [
  { nom: "Chargé d'accueil", cle: "accueil", outils: "aucun", role: "Trie la demande en sortie structurée (Pydantic) : intention, produits, quantités. Ne répond jamais au client." },
  { nom: "Documentaliste", cle: "documentaliste", outils: "RAG (FAISS)", role: "Répond aux questions pratiques à partir des documents de la pharmacie, en citant ses sources [fichier.md]." },
  { nom: "Référent stock", cle: "referent_stock", outils: "4 outils MCP en lecture", role: "Disponibilités, équivalents en stock, pharmacie de garde, statut d'ordonnance (oui/non)." },
  { nom: "Préparateur", cle: "preparateur", outils: "5 outils MCP, dont 2 sensibles", role: "Réserve ou annule : chaque action sensible passe par le hook de validation du pharmacien." },
  { nom: "Rédacteur", cle: "redacteur", outils: "aucun", role: "Écrit la réponse finale, relue par le garde-fou de sortie (2 nouvelles tentatives au plus)." },
];

const OUTILS_MCP = [
  ["rechercher_produit", "lecture"], ["verifier_disponibilite", "lecture"], ["pharmacie_de_garde", "lecture"],
  ["verifier_ordonnance", "lecture"], ["lister_mes_reservations", "lecture*"], ["reserver_produits", "écriture"],
  ["annuler_reservation", "écriture"],
];

const COUCHES = [
  {
    titre: "Entrée", couleur: "ambre",
    points: ["Injection directe bloquée par motifs : 0 token dépensé", "Données sensibles masquées avant envoi au modèle (téléphone, e-mail, n° de sécu)", "Demande de conseil médical : refus poli, un seul appel"],
  },
  {
    titre: "Pendant l'exécution (hooks)", couleur: "violet",
    points: ["Moindre privilège : chaque agent n'a que ses outils", "Contrôle d'intention et de quantité : l'agent ne fait que ce que le client a demandé", "Validation humaine du pharmacien avant toute réservation ou annulation", "Identité imposée par le serveur MCP, jamais par le modèle"],
  },
  {
    titre: "Sortie", couleur: "rouge",
    points: ["Réservation annoncée mais jamais obtenue : bloquée", "Références RES- inventées, sources inconnues, jargon interne : à corriger", "Substitution d'un produit en rupture : doit renvoyer au pharmacien"],
  },
];

const LECONS = [
  ["Le code décide, le modèle rédige", "Les règles de délivrance (liste I, quantités, ordonnances) sont dans pharmacie.py : un agent manipulé ne peut pas les contourner."],
  ["Comparer à ce qui s'est réellement passé", "Le garde-fou anti-réservation hallucinée compare la réponse aux réservations observées par les hooks, pas à ce que dit le modèle."],
  ["Le routage en code est plus prévisible", "Les deux modes coûtent autant (0,9× les tokens en hiérarchique sur ce banc), mais le manager LLM a demandé plus de corrections de prompts : en routé, c'est le triage qui choisit les agents."],
  ["Un échec sûr vaut mieux qu'une réponse fausse", "Après deux corrections refusées, la réponse de repli renvoie vers un pharmacien plutôt que d'inventer."],
];

export default function Presentation() {
  const [evaluation, setEvaluation] = useState<Evaluation | null>(null);

  useEffect(() => {
    lireJSON<Evaluation>("/api/evaluation").then(setEvaluation).catch(() => setEvaluation(null));
  }, []);

  const modes = evaluation ? Object.entries(evaluation.modes) : [];

  return (
    <>
      <section className="heros">
        <div className="surtitre">Mini-projet · Systèmes multi-agents</div>
        <h1>PharmAssist, l'équipe d'agents de la Pharmacie du Beffroi</h1>
        <p className="intro">
          Cinq agents CrewAI répondent aux clients d'une pharmacie fictive : questions pratiques (RAG), stock et
          gardes (serveur MCP), réservations validées par un pharmacien. Les règles métier et les garde-fous sont
          dans le code ; le modèle de langage ne fait que comprendre et rédiger.
        </p>
        <div className="actions">
          <Link href="/demo" className="bouton principal">Essayer la démo en direct →</Link>
          <Link href="/evaluation" className="bouton">Voir l'évaluation</Link>
        </div>
      </section>

      <section className="grille grille-5">
        {[
          ["5", "agents spécialisés"],
          ["7", "outils MCP"],
          ["3", "couches de garde-fous"],
          ["135", "tests automatisés"],
          ["13/13", "scénarios conformes dans chaque mode"],
        ].map(([valeur, legende]) => (
          <div className="carte" key={legende}>
            <div className="chiffre">{valeur}</div>
            <div className="chiffre-legende">{legende}</div>
          </div>
        ))}
      </section>

      <section className="section">
        <div className="surtitre">Architecture</div>
        <h2>Le parcours d'un message</h2>
        <div className="carte flux">
          <div className="flux-ligne">
            <div className="boite"><strong>Client</strong><span>message libre</span></div>
          </div>
          <div className="fleche">↓</div>
          <div className="flux-ligne">
            <div className="boite garde"><strong>Garde-fou d'entrée</strong><span>injection, données sensibles</span></div>
            <div className="boite llm"><strong>Chargé d'accueil</strong><span>triage structuré</span></div>
            <div className="boite code"><strong>Routage en code</strong><span>ou manager hiérarchique</span></div>
          </div>
          <div className="fleche">↓</div>
          <div className="flux-ligne">
            <div className="boite llm"><strong>Documentaliste</strong><span>RAG FAISS · documents/</span></div>
            <div className="boite llm"><strong>Référent stock</strong><span>MCP lecture</span></div>
            <div className="boite llm"><strong>Préparateur</strong><span>MCP écriture</span></div>
          </div>
          <div className="fleche">↓</div>
          <div className="flux-ligne">
            <div className="boite humain"><strong>Pharmacien</strong><span>valide chaque réservation</span></div>
            <div className="boite code"><strong>Serveur MCP</strong><span>règles de pharmacie.py</span></div>
          </div>
          <div className="fleche">↓</div>
          <div className="flux-ligne">
            <div className="boite llm"><strong>Rédacteur</strong><span>réponse au client</span></div>
            <div className="boite garde"><strong>Garde-fou de sortie</strong><span>comparé aux faits observés</span></div>
          </div>
          <div className="legende">
            <span><i className="carre" style={{ background: "var(--accent-doux)", borderColor: "var(--accent)" }} /> agent LLM</span>
            <span><i className="carre" style={{ background: "var(--bleu-doux)", borderColor: "var(--bleu)" }} /> code déterministe</span>
            <span><i className="carre" style={{ background: "var(--ambre-doux)", borderColor: "var(--ambre)" }} /> garde-fou</span>
            <span><i className="carre" style={{ background: "var(--violet-doux)", borderColor: "var(--violet)" }} /> humain</span>
          </div>
        </div>
      </section>

      <section className="section">
        <div className="surtitre">L'équipe</div>
        <h2>Cinq agents, chacun avec le minimum d'outils</h2>
        <div className="grille grille-5">
          {AGENTS.map((agent) => (
            <div className="carte" key={agent.cle}>
              <h3>{agent.nom}</h3>
              <p className="discret">{agent.role}</p>
              <span className="pastille bleu">{agent.outils}</span>
            </div>
          ))}
        </div>
        <div className="carte" style={{ marginTop: 16 }}>
          <h3>Serveur MCP « pharmacie » (stdio)</h3>
          <p className="discret">
            L'identité du client est fixée au lancement du serveur : le modèle ne peut pas la choisir.
            * Les réservations ne sont lisibles que par le préparateur ; réserver et annuler passent par le pharmacien.
          </p>
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
            {OUTILS_MCP.map(([nom, type]) => (
              <span key={nom} className={`pastille ${type.startsWith("lecture") ? "vert" : "violet"}`}>
                <code>{nom}</code> · {type}
              </span>
            ))}
          </div>
        </div>
      </section>

      <section className="section">
        <div className="surtitre">Sécurité</div>
        <h2>Trois couches de garde-fous</h2>
        <div className="grille grille-3">
          {COUCHES.map((couche) => (
            <div className="carte" key={couche.titre}>
              <h3><span className={`pastille ${couche.couleur}`}>{couche.titre}</span></h3>
              <ul className="liste-simple">
                {couche.points.map((p) => <li key={p}>{p}</li>)}
              </ul>
            </div>
          ))}
        </div>
      </section>

      <section className="section">
        <div className="surtitre">Mesures réelles</div>
        <h2>Routé ou hiérarchique ?</h2>
        {modes.length === 0 ? (
          <div className="alerte-boite">
            Chiffres indisponibles : lancez l'API (<code>python serveur_web.py</code>) et le banc
            (<code>python evaluer.py</code>).
          </div>
        ) : (
          <>
            <div className="grille grille-2">
              {modes.map(([mode, m]) => (
                <div className="carte" key={mode}>
                  <h3>Mode {mode === "route" ? "routé (triage en code)" : "hiérarchique (manager LLM)"}</h3>
                  {m.total && (
                    <div className="grille grille-3" style={{ gap: 8 }}>
                      <div><div className="chiffre">{Math.round(m.total.tokens / m.scenarios.length).toLocaleString("fr-FR")}</div><div className="chiffre-legende">tokens / message</div></div>
                      <div><div className="chiffre">{(m.total.appels / m.scenarios.length).toFixed(1)}</div><div className="chiffre-legende">appels LLM / message</div></div>
                      <div><div className="chiffre">{Math.round(m.total.duree_s / m.scenarios.length)} s</div><div className="chiffre-legende">durée moyenne</div></div>
                    </div>
                  )}
                </div>
              ))}
            </div>
            <p className="discret" style={{ marginTop: 10 }}>
              Banc du {evaluation?.date} : 13 scénarios par mode, modèle réel. Les durées incluent les attentes
              dues aux limites de débit de l'API gratuite. <Link href="/evaluation">Détail scénario par scénario →</Link>
            </p>
          </>
        )}
      </section>

      <section className="section">
        <div className="surtitre">Bilan</div>
        <h2>Ce que le projet nous a appris</h2>
        <div className="grille grille-2">
          {LECONS.map(([titre, texte]) => (
            <div className="carte" key={titre}>
              <h3>{titre}</h3>
              <p className="discret">{texte}</p>
            </div>
          ))}
        </div>
      </section>
    </>
  );
}
