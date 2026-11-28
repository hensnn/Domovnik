// Rychlý příjem bez spojení: záznam se uloží do IndexedDB a odešle, až bude síť.
// (Jen pro rychlý příjem – obecná offline fronta zápisů v aplikaci není.)

import { get, set } from "idb-keyval";

export interface QueuedCapture {
  id: string;
  kind: "photo" | "text";
  text?: string;
  file?: Blob;
  fileName?: string;
  context_location_id?: string | null;
  created_at: string;
}

const KEY = "domovnik.captureQueue";

async function read(): Promise<QueuedCapture[]> {
  try {
    return (await get<QueuedCapture[]>(KEY)) ?? [];
  } catch {
    return []; // IndexedDB není k dispozici (soukromý režim) – fronta je prázdná
  }
}

export const queuedCaptures = read;

/** Přidá záznam do fronty. Vrací `false`, když ho prohlížeč nedokázal uložit. */
export async function enqueueCapture(
  entry: Omit<QueuedCapture, "id" | "created_at">,
): Promise<boolean> {
  try {
    const list = await read();
    const id = `q${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
    await set(KEY, [...list, { ...entry, id, created_at: new Date().toISOString() }]);
    return true;
  } catch {
    return false;
  }
}

/**
 * Odešle frontu popořadě. Co se nepovede (pořád bez sítě), zůstane ve frontě pro příště;
 * první neúspěch odesílání zastaví, aby se pořadí nepřeházelo.
 */
export async function flushCaptures(
  send: (entry: QueuedCapture) => Promise<void>,
): Promise<{ sent: number; left: number }> {
  const list = await read();
  let sent = 0;
  for (const entry of list) {
    try {
      await send(entry);
      sent += 1;
    } catch {
      break;
    }
  }
  if (sent > 0) {
    try {
      await set(KEY, list.slice(sent));
    } catch {
      /* zápis se nepovedl – příště se pošlou znovu; server duplicitní fotky pozná podle obsahu */
    }
  }
  return { sent, left: list.length - sent };
}
