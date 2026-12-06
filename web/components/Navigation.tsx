"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const LIENS = [
  { href: "/", libelle: "Présentation" },
  { href: "/demo", libelle: "Démo en direct" },
  { href: "/pharmacien", libelle: "Pharmacien" },
  { href: "/evaluation", libelle: "Évaluation" },
  { href: "/journal", libelle: "Journal" },
  { href: "/stock", libelle: "Stock" },
];

export default function Navigation() {
  const chemin = usePathname();
  return (
    <nav className="nav" aria-label="Navigation principale">
      {LIENS.map((lien) => (
        <Link key={lien.href} href={lien.href} className={chemin === lien.href ? "actif" : undefined}>
          {lien.libelle}
        </Link>
      ))}
    </nav>
  );
}
