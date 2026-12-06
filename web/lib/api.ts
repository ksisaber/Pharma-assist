// Client de l'API Python (serveur_web.py). L'adresse se change avec NEXT_PUBLIC_PHARMASSIST_API.
import type { Evenement } from "./types";

export const API = process.env.NEXT_PUBLIC_PHARMASSIST_API ?? "http://127.0.0.1:8000";

async function lireErreur(reponse: Response): Promise<string> {
  try {
    const corps = await reponse.json();
    return corps.erreur ?? `Erreur HTTP ${reponse.status}`;
  } catch {
    return `Erreur HTTP ${reponse.status}`;
  }
}

export async function lireJSON<T>(chemin: string): Promise<T> {
  const reponse = await fetch(API + chemin, { cache: "no-store" });
  if (!reponse.ok) throw new Error(await lireErreur(reponse));
  return reponse.json() as Promise<T>;
}

export async function envoyerJSON<T>(chemin: string, corps: unknown): Promise<T> {
  const reponse = await fetch(API + chemin, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(corps),
  });
  if (!reponse.ok) throw new Error(await lireErreur(reponse));
  return reponse.json() as Promise<T>;
}

/** Envoie un message et lit le flux SSE des « coulisses » jusqu'à l'événement de fin. */
export async function envoyerMessage(
  corps: { client: string; mode: string; message: string; validation?: "immediate" | "differee" },
  surEvenement: (evenement: Evenement) => void,
  signal?: AbortSignal,
): Promise<void> {
  const reponse = await fetch(API + "/api/message", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(corps),
    signal,
  });
  if (!reponse.ok || !reponse.body) throw new Error(await lireErreur(reponse));

  const lecteur = reponse.body.pipeThrough(new TextDecoderStream()).getReader();
  let tampon = "";
  for (;;) {
    const { value, done } = await lecteur.read();
    if (done) break;
    tampon += value;
    // Un événement SSE se termine par une ligne vide (\n\n ou \r\n\r\n)
    let fin = tampon.search(/\r?\n\r?\n/);
    while (fin >= 0) {
      const bloc = tampon.slice(0, fin);
      tampon = tampon.slice(fin).replace(/^\r?\n\r?\n/, "");
      const donnees = bloc
        .split(/\r?\n/)
        .filter((ligne) => ligne.startsWith("data:"))
        .map((ligne) => ligne.slice(5).trimStart())
        .join("\n");
      if (donnees) surEvenement(JSON.parse(donnees) as Evenement);
      fin = tampon.search(/\r?\n\r?\n/);
    }
  }
}
