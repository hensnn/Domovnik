import { describe, expect, it } from "vitest";

import type { OnboardingPlanItem, OnboardingQuestion, OnboardingStatus } from "../../api/types";
import i18n from "../../i18n";
import {
  addCustom,
  cleanAnswers,
  closeSkip,
  defaultPart,
  formatSettingValue,
  percentDone,
  questionsFor,
  suggestedRooms,
  toggleAnswer,
} from "./logic";

const single: OnboardingQuestion = {
  id: "detail",
  scope: "household",
  kind: "single",
  options: ["container", "important"],
  max_choices: null,
  allow_custom: false,
};
const multi: OnboardingQuestion = {
  id: "goals",
  scope: "household",
  kind: "multi",
  options: ["find", "stock", "value"],
  max_choices: 2,
  allow_custom: false,
};
const status = (household_pending: boolean, user_pending: boolean): OnboardingStatus => ({
  household: null,
  user: null,
  household_pending,
  user_pending,
});

describe("dotazník – logika", () => {
  it("vybírá část podle role a toho, co chybí", () => {
    expect(defaultPart(undefined, true)).toBeNull();
    expect(defaultPart(status(true, true), true)).toBe("household");
    expect(defaultPart(status(true, true), false)).toBe("user"); // domácí část jen admin
    expect(defaultPart(status(false, true), true)).toBe("user");
    expect(defaultPart(status(true, false), false)).toBeNull();
    expect(questionsFor([single, { ...single, id: "input", scope: "user" }], "user")).toHaveLength(
      1,
    );
  });

  it("jedna volba nahrazuje, více voleb přepíná a hlídá limit", () => {
    expect(toggleAnswer(single, ["container"], "important")).toEqual(["important"]);
    expect(toggleAnswer(multi, ["find"], "stock")).toEqual(["find", "stock"]);
    expect(toggleAnswer(multi, ["find", "stock"], "value")).toEqual(["find", "stock"]);
    expect(toggleAnswer(multi, ["find", "stock"], "find")).toEqual(["stock"]);
  });

  it("vlastní místnosti: bez prázdných, duplicit a nad limit", () => {
    expect(addCustom([], "  Kotelna  u  garáže ")).toEqual(["custom:Kotelna u garáže"]);
    expect(addCustom(["custom:Kotelna"], "kotelna")).toEqual(["custom:Kotelna"]);
    expect(addCustom(["kitchen"], "   ")).toEqual(["kitchen"]);
    const many = Array.from({ length: 12 }, (_, i) => `custom:M${i}`);
    expect(addCustom(many, "Další")).toHaveLength(12);
  });

  it("předvyplní místnosti podle bydlení a zahodí přeskočené odpovědi", () => {
    expect(suggestedRooms("flat")).not.toContain("garage");
    expect(suggestedRooms("house_plus")).toEqual(expect.arrayContaining(["garage", "workshop"]));
    expect(suggestedRooms(undefined)).toEqual([]);
    expect(cleanAnswers({ goals: ["find"], detail: [] })).toEqual({ goals: ["find"] });
    expect(percentDone(3, 12)).toBe(25);
    expect(percentDone(1, 0)).toBe(0);
  });

  it("přeskočení rodiče přeskočí i potomky", () => {
    const items: OnboardingPlanItem[] = [
      { id: "loc:Dům", kind: "location", path: ["Dům"], location_kind: "building" },
      { id: "loc:Dům/Kuchyň", kind: "location", path: ["Dům", "Kuchyň"], location_kind: "room" },
      { id: "cat:Nářadí", kind: "category", path: ["Nářadí"] },
    ];
    expect([...closeSkip(items, new Set(["loc:Dům"]))].sort()).toEqual([
      "loc:Dům",
      "loc:Dům/Kuchyň",
    ]);
    expect([...closeSkip(items, new Set(["cat:Nářadí"]))]).toEqual(["cat:Nářadí"]);
  });

  it("hodnoty nastavení zobrazuje lidsky", () => {
    const t = i18n.t.bind(i18n);
    expect(formatSettingValue("items.use_home_location", true, t)).toBe("Ano");
    expect(formatSettingValue("items.granularity", "container", t)).toBe("krabice a police");
    expect(formatSettingValue("ui.dashboard_widgets", ["stats", "recent"], t)).toBe(
      "Počty, Poslední pohyby",
    );
    expect(formatSettingValue("ai.followup_max_questions", 3, t)).toBe("3");
  });
});
