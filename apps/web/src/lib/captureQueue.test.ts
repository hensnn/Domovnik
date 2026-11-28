import { beforeEach, describe, expect, it, vi } from "vitest";

const store = new Map<string, unknown>();
let broken = false;
vi.mock("idb-keyval", () => ({
  get: async (key: string) => {
    if (broken) throw new Error("IndexedDB není k dispozici");
    return store.get(key);
  },
  set: async (key: string, value: unknown) => {
    if (broken) throw new Error("IndexedDB není k dispozici");
    store.set(key, value);
  },
}));

import { enqueueCapture, flushCaptures, queuedCaptures } from "./captureQueue";

beforeEach(() => {
  store.clear();
  broken = false;
});

describe("offline fronta rychlého příjmu", () => {
  it("ukládá záznamy a odešle je popořadě", async () => {
    expect(await enqueueCapture({ kind: "text", text: "první" })).toBe(true);
    expect(await enqueueCapture({ kind: "text", text: "druhá", context_location_id: "l1" })).toBe(
      true,
    );
    const queued = await queuedCaptures();
    expect(queued.map((q) => q.text)).toEqual(["první", "druhá"]);
    expect(queued[0].id).not.toBe(queued[1].id);

    const sent: string[] = [];
    const res = await flushCaptures(async (e) => {
      sent.push(e.text ?? "");
    });
    expect(res).toEqual({ sent: 2, left: 0 });
    expect(sent).toEqual(["první", "druhá"]);
    expect(await queuedCaptures()).toEqual([]);
  });

  it("první neúspěch odesílání zastaví a zbytek nechá ve frontě", async () => {
    for (const text of ["a", "b", "c"]) await enqueueCapture({ kind: "text", text });
    const res = await flushCaptures(async (e) => {
      if (e.text === "b") throw new Error("bez sítě");
    });
    expect(res).toEqual({ sent: 1, left: 2 });
    expect((await queuedCaptures()).map((q) => q.text)).toEqual(["b", "c"]);
  });

  it("bez IndexedDB nespadne: nic neuloží a fronta je prázdná", async () => {
    broken = true;
    expect(await enqueueCapture({ kind: "text", text: "x" })).toBe(false);
    expect(await queuedCaptures()).toEqual([]);
    expect(await flushCaptures(async () => {})).toEqual({ sent: 0, left: 0 });
  });
});
