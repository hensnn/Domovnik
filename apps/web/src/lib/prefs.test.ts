import { describe, expect, it } from "vitest";

import type { SettingDef } from "../api/types";
import {
  activeWidgets,
  asInput,
  asPreset,
  detailsOpen,
  primaryAction,
  showMainField,
  visibleSettings,
} from "./prefs";

const def = (key: string, tags?: string[]) =>
  ({ key, group: key.split(".")[0], tags }) as SettingDef;

describe("přizpůsobení rozhraní", () => {
  it("neznámé hodnoty nastavení padají na dosavadní chování", () => {
    expect(asPreset(undefined)).toBe("full");
    expect(asPreset("minimal")).toBe("minimal");
    expect(asInput("cokoli")).toBe("photo");
    expect(asInput("voice")).toBe("voice");
  });

  it("předvolba polí: vyplněné pole se neschová nikdy", () => {
    expect(showMainField("minimal", false)).toBe(false);
    expect(showMainField("minimal", true)).toBe(true);
    expect(showMainField("minimal", false, true)).toBe(true); // „Zobrazit všechna pole“
    expect(showMainField("standard", false)).toBe(true);
    // „full“ = jako dřív: při úpravě rozbaleno, při zakládání sbaleno
    expect(detailsOpen("full", true, false)).toBe(true);
    expect(detailsOpen("full", false, true)).toBe(false);
    expect(detailsOpen("standard", true, false)).toBe(false);
    expect(detailsOpen("minimal", true, true)).toBe(true);
  });

  it("hlavní tlačítko podle způsobu zadávání", () => {
    expect(primaryAction("photo")).toMatchObject({ to: "/add-photo", icon: "camera" });
    expect(primaryAction("voice")).toMatchObject({ to: "/assistant?mic=1", icon: "mic" });
    expect(primaryAction("text")).toMatchObject({ to: "/assistant", icon: "pen" });
    expect(primaryAction("mixed").to).toBeNull(); // otevře nabídku
  });

  it("dlaždice přehledu: neplatná hodnota = všechny, jinak v pevném pořadí", () => {
    expect(activeWidgets(null)).toHaveLength(9);
    expect(activeWidgets(["recent", "stats", "neznama"])).toEqual(["stats", "recent"]);
    expect(activeWidgets([])).toEqual([]);
  });

  it("jednoduchý režim nastavení ukáže jen základní položky", () => {
    const defs = [def("ui.theme", ["basic"]), def("ui.page_size", []), def("mqtt.host", [])];
    expect(visibleSettings(defs, true).map((d) => d.key)).toEqual(["ui.theme"]);
    expect(visibleSettings(defs, false)).toHaveLength(3);
    // starší API bez tagů: nic neschovávat
    expect(visibleSettings([def("ui.theme"), def("mqtt.host")], true)).toHaveLength(2);
  });
});
