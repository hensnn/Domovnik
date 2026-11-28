import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { mockFetch, renderWithProviders } from "../../test/utils";
import CapturePage from "./CapturePage";
import type { CaptureItem, CaptureList } from "./api";

let canWrite = true;
vi.mock("../auth/AuthProvider", () => ({
  useAuth: () => ({ can: () => canWrite, isAdmin: true, me: {}, logout: async () => {} }),
}));
let online = true;
vi.mock("../../components/useOnline", () => ({ useOnline: () => online }));
const queue: { kind: string; text?: string }[] = [];
vi.mock("../../lib/captureQueue", () => ({
  queuedCaptures: async () => queue,
  enqueueCapture: async (entry: { kind: string; text?: string }) => {
    queue.push(entry);
    return true;
  },
  flushCaptures: async (send: (e: unknown) => Promise<void>) => {
    let sent = 0;
    while (queue.length) {
      await send(queue[0]);
      queue.shift();
      sent += 1;
    }
    return { sent, left: 0 };
  },
}));

const item = (over: Partial<CaptureItem>): CaptureItem => ({
  id: "c1",
  kind: "text",
  status: "new",
  text: "tři baterie",
  file_id: null,
  context_location: null,
  analysis_id: null,
  change_set: null,
  conversation_id: null,
  reply: null,
  questions: [],
  error: null,
  created_at: "2026-11-28T10:00:00Z",
  processed_at: null,
  ...over,
});
const listing = (items: CaptureItem[], running = false): CaptureList => ({
  items,
  counts: {
    new: items.filter((i) => i.status === "new").length,
    processing: items.filter((i) => i.status === "processing").length,
    ready: items.filter((i) => i.status === "ready").length,
    failed: items.filter((i) => i.status === "failed").length,
  },
  running,
});
const base: [RegExp, () => object][] = [[/^GET \/locations/, () => []]];

beforeEach(() => {
  localStorage.clear();
  queue.length = 0;
  online = true;
  canWrite = true;
});
afterEach(() => vi.restoreAllMocks());

describe("CapturePage", () => {
  it("uloží poznámku do příjmu a nabídne zpracování fronty", async () => {
    let items = [item({})];
    const { calls } = mockFetch([
      ...base,
      [/^GET \/captures/, () => listing(items)],
      [
        /^POST \/captures$/,
        () => {
          items = [item({ id: "c2", text: "lepicí páska" }), ...items];
          return items[0];
        },
      ],
      [/^POST \/captures\/process/, () => ({ started: true })],
    ]);
    renderWithProviders(<CapturePage />);
    expect(await screen.findByText("tři baterie")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Poznámka"), { target: { value: " lepicí páska " } });
    fireEvent.click(screen.getByRole("button", { name: "Uložit poznámku" }));
    expect(await screen.findByText("lepicí páska")).toBeInTheDocument();
    const sent = calls.find((c) => c.method === "POST" && c.path === "/captures")!.body;
    expect(sent).toMatchObject({ kind: "text", text: "lepicí páska" });
    expect((screen.getByLabelText("Poznámka") as HTMLTextAreaElement).value).toBe("");

    fireEvent.click(await screen.findByRole("button", { name: "Zpracovat 2 záznamy" }));
    await waitFor(() => expect(calls.some((c) => c.path === "/captures/process")).toBe(true));
  });

  it("ukáže, co s hotovými záznamy: kontrola fotky, otázka, chyba", async () => {
    const { calls } = mockFetch([
      ...base,
      [
        /^GET \/captures/,
        () =>
          listing([
            item({ id: "p1", kind: "photo", status: "ready", file_id: "f1", analysis_id: "a1" }),
            item({
              id: "t1",
              status: "ready",
              reply: "Který šroubovák?",
              conversation_id: "conv1",
              questions: [{ question: "Který šroubovák?", options: ["Křížový", "Plochý"] }],
            }),
            item({ id: "e1", status: "failed", error: "Denní limit je vyčerpán." }),
          ]),
      ],
      [/^POST \/captures\/e1\/status/, () => item({ id: "e1", status: "new" })],
    ]);
    renderWithProviders(<CapturePage />);
    expect(await screen.findByRole("link", { name: "Zkontrolovat nálezy" })).toHaveAttribute(
      "href",
      "/add-photo?analysis=a1",
    );
    const question = screen.getByRole("group", { name: "Který šroubovák?" });
    expect(within(question).getByRole("link", { name: "Křížový" })).toHaveAttribute(
      "href",
      `/assistant?conversation=conv1&prompt=${encodeURIComponent("Křížový")}`,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("Denní limit je vyčerpán.");
    fireEvent.click(screen.getByRole("button", { name: "Zkusit znovu" }));
    await waitFor(() =>
      expect(calls.find((c) => c.path === "/captures/e1/status")?.body).toEqual({ status: "new" }),
    );
  });

  it("bez spojení uloží záznam v telefonu a po připojení ho odešle", async () => {
    online = false;
    const { calls } = mockFetch([
      ...base,
      [/^GET \/captures/, () => listing([])],
      [/^POST \/captures$/, () => item({ id: "c9", text: "kladivo ve sklepě" })],
    ]);
    const view = renderWithProviders(<CapturePage />);
    fireEvent.change(await screen.findByLabelText("Poznámka"), {
      target: { value: "kladivo ve sklepě" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Uložit poznámku" }));
    expect(await screen.findByText("1 záznam čeká v telefonu na připojení.")).toBeInTheDocument();
    expect(calls.some((c) => c.method === "POST")).toBe(false);
    expect(queue).toHaveLength(1);

    online = true; // síť je zpátky → stránka frontu odešle sama
    view.unmount();
    renderWithProviders(<CapturePage />);
    await waitFor(() => expect(calls.filter((c) => c.method === "POST")).toHaveLength(1));
    expect(queue).toHaveLength(0);
    expect(calls.find((c) => c.method === "POST")!.body).toMatchObject({
      kind: "text",
      text: "kladivo ve sklepě",
    });
  });

  it("bez práva zápisu jen vysvětlí proč", () => {
    canWrite = false;
    mockFetch([]);
    renderWithProviders(<CapturePage />);
    expect(screen.getByText(/potřebuješ právo zapisovat/)).toBeInTheDocument();
  });
});
