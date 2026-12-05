import type { Metadata } from "next";
import Link from "next/link";
import Navigation from "@/components/Navigation";
import EtatApi from "@/components/EtatApi";
import "./globals.css";

export const metadata: Metadata = {
  title: "PharmAssist",
  description:
    "Équipe de 5 agents CrewAI pour une pharmacie fictive : RAG, serveur MCP, validation humaine et garde-fous.",
};

export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="fr">
      <body>
        <header className="entete">
          <div className="conteneur">
            <Link href="/" className="marque">
              <span className="marque-logo" aria-hidden>+</span>
              PharmAssist
            </Link>
            <Navigation />
            <div className="etat-api">
              <EtatApi />
            </div>
          </div>
        </header>
        <main className="conteneur">{children}</main>
        <footer className="pied">
          <div className="conteneur">
            Mini-projet M2 MIAS — Systèmes multi-agents. Pharmacie du Beffroi : établissement, clients, ordonnances
            et catalogue <strong>entièrement fictifs</strong>. PharmAssist ne donne aucun conseil médical.
          </div>
        </footer>
      </body>
    </html>
  );
}
