// Formes des données renvoyées par serveur_web.py

export type Client = { id: string; civilite: string; nom: string; ordonnances: number };

export type Tokens = { entree: number; sortie: number; total: number; appels: number };

export type Resultat = {
  reponse: string;
  agents: string[];
  garde_fous: string[];
  tokens: Tokens;
  duree_s: number;
};

export type Reservation = {
  reference: string;
  pret_a_partir_de: string;
  a_retirer_avant_le: string;
  produits: string[];
};

export type Categorie =
  | "triage" | "routage" | "delegation" | "agent" | "garde_fou" | "validation" | "info"
  | "blocage" | "refus" | "alerte" | "attente" | "detail" | "autre";

export type Evenement =
  | { type: "ligne"; texte: string; categorie: Categorie }
  | { type: "validation"; id: string; action: string }
  | { type: "fin"; resultat: Resultat; reservations: Reservation[] }
  | { type: "erreur"; message: string };

export type Sante = { ok: boolean; modele: string; cle_api_presente: boolean; maintenant: string; occupe: boolean };

export type Produit = {
  id: string; nom: string; presentation: string; statut: string; prix_eur: number; stock: number;
  note_fournisseur: boolean;
};

export type ScenarioEvalue = {
  numero: number; message: string; attendu: string; agents: string[]; appels: number; tokens: number;
  duree_s: number; garde_fous: string[]; reponse: string;
};

export type Evaluation = {
  date: string | null;
  comparaison: number | null;
  modes: Record<string, { scenarios: ScenarioEvalue[]; total: { tokens: number; appels: number; duree_s: number } | null }>;
};

export type LigneAudit = { horodatage: string; evenement: string; client_id?: string; [cle: string]: unknown };

export type LigneCout = {
  horodatage: string; mode: string; message_court: string; agents_sollicites: string; appels_llm: string;
  tokens_entree: string; tokens_sortie: string; tokens_total: string; duree_s: string; garde_fous: string;
};

// Validation différée : demandes en attente du pharmacien et notifications du client
export type Demande = {
  reference: string; client_id: string; client: string; action: "reserver" | "annuler";
  statut: "en_attente" | "validee" | "refusee" | "impossible"; creee_le: string; decidee_le?: string;
  motif?: string; resultat?: string; detail: string[];
};

export type Notification = { id: number; client_id: string; reference: string; texte: string; creee_le: string; lue: boolean };
