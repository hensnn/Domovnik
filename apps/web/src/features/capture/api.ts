import { useQuery } from "@tanstack/react-query";

import { get, post } from "../../api/client";
import { api_ } from "../../api/hooks";
import type { ChangeSet } from "../../api/types";
import type { QueuedCapture } from "../../lib/captureQueue";

export type CaptureStatus = "new" | "processing" | "ready" | "done" | "failed" | "discarded";

export interface CaptureItem {
  id: string;
  kind: "photo" | "text";
  status: CaptureStatus;
  text: string | null;
  file_id: string | null;
  context_location: { id: string; full_name: string | null } | null;
  analysis_id: string | null;
  change_set: ChangeSet | null;
  conversation_id: string | null;
  reply: string | null;
  questions: { question: string; options: string[] }[];
  error: string | null;
  created_at: string | null;
  processed_at: string | null;
}

export interface CaptureList {
  items: CaptureItem[];
  counts: Record<"new" | "processing" | "ready" | "failed", number>;
  running: boolean;
}

/** Fronta rychlého příjmu; dokud AI něco zpracovává, sama se obnovuje. */
export const useCaptures = (enabled = true) =>
  useQuery({
    queryKey: ["captures"],
    queryFn: () =>
      get<CaptureList>("/captures", { status: ["new", "processing", "ready", "failed"] }),
    enabled,
    refetchInterval: (q) => {
      const d = q.state.data;
      return d && (d.running || d.counts.processing > 0) ? 2500 : false;
    },
  });

export const captureApi = {
  create: (body: {
    kind: "photo" | "text";
    file_id?: string;
    text?: string;
    context_location_id?: string | null;
  }) => post<CaptureItem>("/captures", body),
  process: () => post<{ started: boolean }>("/captures/process"),
  setStatus: (id: string, status: "done" | "discarded" | "new") =>
    post<CaptureItem>(`/captures/${id}/status`, { status }),
};

/** Odešle jeden záznam (fotku nejdřív nahraje). Používá se online i při odesílání fronty. */
export async function sendCapture(
  entry: Pick<QueuedCapture, "kind" | "text" | "file" | "fileName" | "context_location_id">,
): Promise<CaptureItem> {
  if (entry.kind === "photo") {
    if (!entry.file) throw new Error("chybí soubor");
    const file =
      entry.file instanceof File
        ? entry.file
        : new File([entry.file], entry.fileName ?? "foto.jpg", { type: entry.file.type });
    const up = await api_.uploadFile(file);
    return captureApi.create({
      kind: "photo",
      file_id: up.file.id,
      text: entry.text || undefined,
      context_location_id: entry.context_location_id ?? undefined,
    });
  }
  return captureApi.create({
    kind: "text",
    text: entry.text,
    context_location_id: entry.context_location_id ?? undefined,
  });
}
