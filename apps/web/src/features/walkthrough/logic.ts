// Čistá logika obchůzky: postup místnosti a výběr další zastávky.

export type StopState = "todo" | "done" | "skipped";
export type RoomState = "todo" | "in_progress" | "done";

export interface WalkLocation {
  id: string;
  name: string;
  full_name: string;
  kind: string;
}

export interface RoomSummary {
  location: WalkLocation;
  item_count: number;
  stops_total: number;
  stops_done: number;
  stops_skipped: number;
  state: RoomState;
}

export interface Overview {
  rooms: RoomSummary[];
  stops_total: number;
  stops_resolved: number;
}

export interface Stop extends WalkLocation {
  parent_id: string | null;
  depth: number;
  direct_item_count: number;
  item_count: number;
  state: StopState;
  marked_at: string | null;
}

export interface RoomDetail extends RoomSummary {
  stops: Stop[];
}

export const resolved = (r: Pick<RoomSummary, "stops_done" | "stops_skipped">) =>
  r.stops_done + r.stops_skipped;

export const percent = (done: number, total: number) =>
  total <= 0 ? 0 : Math.round((Math.min(done, total) / total) * 100);

/**
 * Další čekající zastávka. Hledá se nejdřív ZA právě vyřízenou (jde se dál po místnosti),
 * teprve pak od začátku; `null` = v místnosti už nic nečeká.
 */
export function nextStop(stops: Stop[], afterId?: string | null): Stop | null {
  const todo = (s: Stop) => s.state === "todo" && s.id !== afterId;
  const from = afterId ? stops.findIndex((s) => s.id === afterId) : -1;
  return stops.slice(from + 1).find(todo) ?? stops.find(todo) ?? null;
}

/** Místnost, kterou nabídnout po dokončení té současné (první nedokončená jiná). */
export function nextRoom(rooms: RoomSummary[], currentId: string): RoomSummary | null {
  const at = rooms.findIndex((r) => r.location.id === currentId);
  const open = (r: RoomSummary) => r.state !== "done" && r.location.id !== currentId;
  return rooms.slice(at + 1).find(open) ?? rooms.find(open) ?? null;
}

/** Druhy umístění, které dává smysl zakládat uvnitř místnosti. */
export const PLACE_KINDS = ["furniture", "shelf", "drawer", "box", "zone", "other"] as const;
