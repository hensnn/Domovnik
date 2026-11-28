import { describe, expect, it } from "vitest";

import {
  type DictationLine,
  applyCommand,
  composeMessage,
  normalizeSpeech,
  parseSegment,
} from "./dictation";

describe("diktování bez rukou – logika", () => {
  it("normalizuje řeč: bez diakritiky, interpunkce a velkých písmen", () => {
    expect(normalizeSpeech("  Smaž   poslední! ")).toBe("smaz posledni");
    expect(normalizeSpeech("To je vše.")).toBe("to je vse");
  });

  it("rozliší povely od obsahu (povel musí být celá věta)", () => {
    expect(parseSegment("Hotovo.")).toEqual({ kind: "finish" });
    expect(parseSegment("to je všechno")).toEqual({ kind: "finish" });
    expect(parseSegment("Smaž poslední")).toEqual({ kind: "undo" });
    expect(parseSegment("   ")).toEqual({ kind: "noop" });
    // „hotovo“ uvnitř věty je obsah, ne povel
    expect(parseSegment("lepidlo Hotovo za pět minut")).toEqual({
      kind: "line",
      text: "lepidlo Hotovo za pět minut",
    });
  });

  it("„další“ jen odděluje položky", () => {
    expect(parseSegment("další")).toEqual({ kind: "noop" });
    expect(parseSegment("Další tři baterie AA")).toEqual({ kind: "line", text: "tři baterie AA" });
    expect(parseSegment("a další lepicí páska")).toEqual({ kind: "line", text: "lepicí páska" });
    expect(parseSegment("dalších pět šroubů")).toEqual({
      kind: "line",
      text: "dalších pět šroubů",
    });
  });

  it("skládá seznam a zprávu pro asistenta", () => {
    let lines: DictationLine[] = [];
    lines = applyCommand(lines, parseSegment("tři baterie"), 1);
    lines = applyCommand(lines, parseSegment("další"), 2);
    lines = applyCommand(lines, parseSegment("kladyvo"), 3);
    lines = applyCommand(lines, parseSegment("smaž poslední"), 4);
    lines = applyCommand(lines, parseSegment("kladivo"), 5);
    expect(lines.map((l) => l.text)).toEqual(["tři baterie", "kladivo"]);
    expect(applyCommand(lines, { kind: "finish" }, 6)).toBe(lines);
    expect(composeMessage([...lines, { id: 9, text: "   " }])).toBe("tři baterie\nkladivo");
    expect(applyCommand([], { kind: "undo" }, 1)).toEqual([]);
  });
});
