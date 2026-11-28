// Čistá logika úvodního dotazníku (bez Reactu) – krokování, výběr možností, zobrazení hodnot.

import type { TFunction } from "i18next";

import type {
  OnboardingPlanItem,
  OnboardingQuestion,
  OnboardingScope,
  OnboardingStatus,
} from "../../api/types";

export type Answers = Record<string, string[]>;

export const CUSTOM_PREFIX = "custom:";
export const MAX_CUSTOM = 12;

export const questionsFor = (questions: OnboardingQuestion[], scope: OnboardingScope) =>
  questions.filter((q) => q.scope === scope);

/** Kterou část nabídnout: domácí smí jen admin; `null` = není co vyplňovat. */
export function defaultPart(
  status: OnboardingStatus | undefined,
  isAdmin: boolean,
): OnboardingScope | null {
  if (!status) return null;
  if (isAdmin && status.household_pending) return "household";
  if (status.user_pending) return "user";
  return null;
}

export const canPickMore = (q: OnboardingQuestion, current: string[]) =>
  q.kind === "multi" && (q.max_choices === null || current.length < q.max_choices);

/** Klepnutí na možnost: u jedné volby nahradí, u více přepne (s ohledem na limit). */
export function toggleAnswer(q: OnboardingQuestion, current: string[], option: string): string[] {
  if (q.kind === "single") return [option];
  if (current.includes(option)) return current.filter((o) => o !== option);
  return canPickMore(q, current) ? [...current, option] : current;
}

export const isCustom = (value: string) => value.startsWith(CUSTOM_PREFIX);
export const customName = (value: string) => value.slice(CUSTOM_PREFIX.length);

/** Přidá vlastní název (např. místnost); prázdné, duplicitní a nadlimitní ignoruje. */
export function addCustom(current: string[], raw: string): string[] {
  const name = raw.trim().replace(/\s+/g, " ").slice(0, 60);
  if (!name) return current;
  const value = CUSTOM_PREFIX + name;
  if (current.some((c) => c.toLowerCase() === value.toLowerCase())) return current;
  if (current.filter(isCustom).length >= MAX_CUSTOM) return current;
  return [...current, value];
}

const BASE_ROOMS = ["hall", "kitchen", "living", "bedroom", "bathroom"];

/** Předvyplnění místností podle typu bydlení. */
export function suggestedRooms(housing: string | undefined): string[] {
  if (housing === "flat") return BASE_ROOMS;
  if (housing === "house_plus") return [...BASE_ROOMS, "pantry", "cellar", "garage", "workshop"];
  if (housing === "house" || housing === "multi") return [...BASE_ROOMS, "pantry", "cellar"];
  return [];
}

/** Odpovědi bez přeskočených (prázdných) otázek – tak je čeká API. */
export function cleanAnswers(answers: Answers): Answers {
  return Object.fromEntries(Object.entries(answers).filter(([, v]) => v.length > 0));
}

export const percentDone = (step: number, total: number) =>
  total <= 0 ? 0 : Math.round((Math.min(step, total) / total) * 100);

/** Přeskočení umístění / kategorie přeskočí i všechno pod ním (stejně jako na serveru). */
export function closeSkip(items: OnboardingPlanItem[], skip: Set<string>): Set<string> {
  const out = new Set(skip);
  for (const id of skip) {
    if (!id.startsWith("loc:") && !id.startsWith("cat:")) continue;
    for (const it of items) if (it.id.startsWith(`${id}/`)) out.add(it.id);
  }
  return out;
}

/** Hodnota nastavení lidsky: ano/ne, přeložený výčet, seznam dlaždic. */
export function formatSettingValue(key: string, value: unknown, t: TFunction): string {
  if (typeof value === "boolean") return t(value ? "common.yes" : "common.no");
  if (Array.isArray(value)) {
    return value.map((v) => t(`dashboard.widget.${String(v)}`, String(v))).join(", ");
  }
  return t(`onboarding.value.${key}.${String(value)}`, String(value));
}

export const STEP_LINKS: Record<string, string> = {
  walkthrough: "/walkthrough",
  add_photo: "/add-photo",
  assistant: "/assistant",
  items: "/items?new=1",
  labels: "/locations",
  capture: "/capture",
};

/** Příznak „právě byl vytvořen první účet“ – po něm se dotazník otevře sám. */
const FLAG = "domovnik.onboarding.start";
export function markFreshSetup() {
  try {
    sessionStorage.setItem(FLAG, "1");
  } catch {
    /* soukromý režim – dotazník se nabídne pruhem na přehledu */
  }
}
export function takeFreshSetup(): boolean {
  try {
    const on = sessionStorage.getItem(FLAG) === "1";
    if (on) sessionStorage.removeItem(FLAG);
    return on;
  } catch {
    return false;
  }
}
