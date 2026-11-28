// Přizpůsobení rozhraní podle nastavení (ui.item_fields, ui.primary_input, ui.dashboard_widgets…).
// Čisté funkce – hodnoty nastavení čte volající přes `useSetting`.

import type { SettingDef } from "../api/types";

export type FieldPreset = "minimal" | "standard" | "full";
export type PrimaryInput = "photo" | "voice" | "text" | "mixed";

export const asPreset = (v: unknown): FieldPreset =>
  v === "minimal" || v === "standard" ? v : "full";

export const asInput = (v: unknown): PrimaryInput =>
  v === "voice" || v === "text" || v === "mixed" ? v : "photo";

/** Pole v hlavní části formuláře věci, která předvolba „minimal“ schovává. */
export type MainField = "category" | "status" | "tags";

/** Vyplněné pole se zobrazí vždy – schovávají se jen prázdná. */
export const showMainField = (preset: FieldPreset, filled: boolean, showAll = false) =>
  preset !== "minimal" || filled || showAll;

/**
 * Má být sekce „Další údaje“ rozbalená? „full“ = dosavadní chování (při úpravě ano),
 * úspornější předvolby jen když v ní něco vyplněného je.
 */
export const detailsOpen = (preset: FieldPreset, editing: boolean, hasDetails: boolean) =>
  preset === "full" ? editing : hasDetails;

export interface PrimaryAction {
  /** cíl odkazu; `null` = otevřít nabídku způsobů přidání */
  to: string | null;
  icon: "camera" | "mic" | "pen" | "plus";
  label: string;
  short: string;
}

/** Co dělá hlavní tlačítko (postranní menu i střed spodní lišty). */
export function primaryAction(input: PrimaryInput): PrimaryAction {
  switch (input) {
    case "voice":
      return {
        to: "/assistant?mic=1",
        icon: "mic",
        label: "nav.dictate",
        short: "nav.dictateShort",
      };
    case "text":
      return { to: "/assistant", icon: "pen", label: "nav.write", short: "nav.writeShort" };
    case "mixed":
      return { to: null, icon: "plus", label: "nav.add", short: "nav.addShort" };
    default:
      return { to: "/add-photo", icon: "camera", label: "nav.addPhoto", short: "nav.addShort" };
  }
}

export const DASHBOARD_WIDGETS = [
  "quick",
  "stats",
  "health",
  "capture",
  "alerts",
  "low_stock",
  "warranty",
  "expiring",
  "recent",
] as const;
export type DashboardWidget = (typeof DASHBOARD_WIDGETS)[number];

/** Seznam zapnutých dlaždic; neplatná hodnota = všechny. */
export function activeWidgets(value: unknown): DashboardWidget[] {
  if (!Array.isArray(value)) return [...DASHBOARD_WIDGETS];
  return DASHBOARD_WIDGETS.filter((w) => value.includes(w));
}

export const isBasic = (def: SettingDef) => !def.tags || def.tags.includes("basic");

/** Jednoduchý režim nastavení: jen položky označené „basic“ (starší API bez tagů = vše). */
export function visibleSettings(defs: SettingDef[], simple: boolean): SettingDef[] {
  if (!simple || !defs.some((d) => d.tags)) return defs;
  return defs.filter(isBasic);
}
