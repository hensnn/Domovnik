import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { mockFetch, renderWithProviders } from "../../test/utils";
import WalkthroughPage from "./WalkthroughPage";
import { type RoomDetail, type Stop, nextRoom, nextStop, percent } from "./logic";

vi.mock("../auth/AuthProvider", () => ({
  useAuth: () => ({ can: () => true, isAdmin: true, me: {}, logout: async () => {} }),
}));
vi.mock("../assistant/AssistantDrawer", () => ({
  default: ({ open, contextLocationId }: { open: boolean; contextLocationId?: string }) =>
    open ? <div role="dialog">asistent u {contextLocationId}</div> : null,
}));

const stop = (id: string, name: string, state: Stop["state"], depth = 1): Stop => ({
  id,
  name,
  full_name: `Dům › Dílna › ${name}`,
  kind: depth === 0 ? "room" : "shelf",
  parent_id: depth === 0 ? null : "r1",
  depth,
  direct_item_count: 0,
  item_count: 0,
  state,
  marked_at: null,
});

const room = (stops: Stop[]): RoomDetail => ({
  location: { id: "r1", name: "Dílna", full_name: "Dům › Dílna", kind: "room" },
  item_count: 3,
  stops_total: stops.length,
  stops_done: stops.filter((s) => s.state === "done").length,
  stops_skipped: stops.filter((s) => s.state === "skipped").length,
  state: "in_progress",
  stops,
});

const overview = {
  rooms: [
    { ...room([]), stops_total: 3, stops_done: 1, stops_skipped: 0 },
    {
      location: { id: "r2", name: "Kuchyň", full_name: "Dům › Kuchyň", kind: "room" },
      item_count: 0,
      stops_total: 2,
      stops_done: 0,
      stops_skipped: 0,
      state: "todo",
    },
  ],
  stops_total: 5,
  stops_resolved: 1,
};

const renderAt = (path: string) =>
  renderWithProviders(
    <Routes>
      <Route path="walkthrough" element={<WalkthroughPage />} />
      <Route path="walkthrough/:id" element={<WalkthroughPage />} />
    </Routes>,
    path,
  );

beforeEach(() => localStorage.clear());
afterEach(() => vi.restoreAllMocks());

describe("obchůzka – logika", () => {
  const stops = [stop("a", "A", "done"), stop("b", "B", "todo"), stop("c", "C", "todo")];

  it("další zastávka se hledá za tou právě vyřízenou, pak od začátku", () => {
    expect(nextStop(stops)?.id).toBe("b");
    expect(nextStop(stops, "b")?.id).toBe("c");
    expect(nextStop(stops, "c")?.id).toBe("b");
    expect(nextStop([stop("a", "A", "done")])).toBeNull();
  });

  it("další místnost je první nedokončená jiná", () => {
    expect(nextRoom(overview.rooms as never, "r1")?.location.id).toBe("r2");
    expect(nextRoom(overview.rooms as never, "r2")?.location.id).toBe("r1");
    expect(percent(1, 4)).toBe(25);
    expect(percent(3, 0)).toBe(0);
  });
});

describe("WalkthroughPage", () => {
  it("přehled ukazuje místnosti s postupem", async () => {
    mockFetch([[/^GET \/walkthrough$/, () => overview]]);
    renderAt("/walkthrough");
    expect(await screen.findByText("Hotovo 1 z 5 zastávek")).toBeInTheDocument();
    const link = screen.getByRole("link", { name: /Dílna/ });
    expect(link).toHaveAttribute("href", "/walkthrough/r1");
    expect(within(link).getByText("1 z 3")).toBeInTheDocument();
    expect(within(link).getByText("rozpracováno")).toBeInTheDocument();
  });

  it("bez místností nabídne, kde je založit", async () => {
    mockFetch([[/^GET \/walkthrough$/, () => ({ rooms: [], stops_total: 0, stops_resolved: 0 })]]);
    renderAt("/walkthrough");
    expect(await screen.findByText("Zatím nemáš žádné místnosti.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Spustit průvodce" })).toHaveAttribute(
      "href",
      "/onboarding?part=household",
    );
  });

  it("vede po zastávkách: akce, označení hotovo a přechod na další", async () => {
    let stops = [
      stop("r1", "Dílna", "done", 0),
      stop("s1", "Police 1", "todo"),
      stop("s2", "Police 2", "todo"),
    ];
    const { calls } = mockFetch([
      [/^GET \/walkthrough$/, () => overview],
      [/^GET \/walkthrough\/r1$/, () => room(stops)],
      [
        /^PUT \/walkthrough\/s1$/,
        () => {
          stops = stops.map((s) => (s.id === "s1" ? { ...s, state: "done" } : s));
          return { location_id: "s1", state: "done" };
        },
      ],
    ]);
    renderAt("/walkthrough/r1");

    expect(await screen.findByRole("heading", { name: "Police 1" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Vyfotit" })).toHaveAttribute(
      "href",
      "/add-photo?location_id=s1",
    );
    // „Jsem tady“ jde se zastávkou
    await waitFor(() => expect(localStorage.getItem("domovnik.currentLocation")).toContain("s1"));

    fireEvent.click(screen.getByRole("button", { name: "Nadiktovat" }));
    expect(screen.getByRole("dialog")).toHaveTextContent("asistent u s1");

    fireEvent.click(screen.getByRole("button", { name: "Hotovo" }));
    expect(await screen.findByRole("heading", { name: "Police 2" })).toBeInTheDocument();
    expect(calls.find((c) => c.method === "PUT")!.body).toEqual({ state: "done" });

    // ruční výběr už hotové zastávky nabídne vrácení mezi čekající
    fireEvent.click(screen.getByRole("button", { name: /Police 1/ }));
    expect(screen.getByRole("button", { name: "Vrátit mezi čekající" })).toBeInTheDocument();
  });

  it("hotová místnost nabídne další", async () => {
    mockFetch([
      [/^GET \/walkthrough$/, () => overview],
      [/^GET \/walkthrough\/r1$/, () => room([stop("r1", "Dílna", "done", 0)])],
    ]);
    renderAt("/walkthrough/r1");
    expect(await screen.findByText("Tahle místnost je celá hotová.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Další místnost: Kuchyň/ })).toHaveAttribute(
      "href",
      "/walkthrough/r2",
    );
  });
});
