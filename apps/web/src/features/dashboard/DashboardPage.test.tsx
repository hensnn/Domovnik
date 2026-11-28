import { fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { mockFetch, renderWithProviders } from "../../test/utils";
import DashboardPage from "./DashboardPage";

vi.mock("../auth/AuthProvider", () => ({
  useAuth: () => ({
    can: () => true,
    isAdmin: true,
    me: { user: { display_name: "Tester" } },
    logout: async () => {},
  }),
}));

const stats = {
  counts: {
    items: 12,
    locations: 4,
    categories: 3,
    unplaced: 2,
    uncategorized: 0,
    low_stock: 0,
    warranty_soon: 0,
    expiring_soon: 0,
    trash: 0,
  },
  low_stock: [],
  warranty_soon: [],
  expiring_soon: [],
  recent_movements: [],
};
const onboarding = {
  version: 1,
  questions: [],
  status: { household: null, user: null, household_pending: false, user_pending: false },
};
const base: [RegExp, () => object][] = [
  [/^GET \/stats$/, () => stats],
  [/^GET \/locations/, () => []],
  [/^GET \/onboarding/, () => onboarding],
];
const settings = (values: Record<string, unknown>) =>
  [/^GET \/settings/, () => Object.entries(values).map(([key, value]) => ({ key, value }))] as [
    RegExp,
    () => object,
  ];

afterEach(() => {
  localStorage.clear();
  vi.restoreAllMocks();
});

describe("DashboardPage – dlaždice podle nastavení", () => {
  it("bez nastavení ukazuje vše jako dřív", async () => {
    mockFetch(base);
    renderWithProviders(<DashboardPage />);
    expect(await screen.findByText("Ahoj, Tester")).toBeInTheDocument();
    expect(screen.getByText("Dochází zásoba")).toBeInTheDocument();
    expect(screen.getByText("Poslední pohyby")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Inventura/ })).toBeInTheDocument();
    expect(screen.getByText(/2 věcí nemá umístění/)).toBeInTheDocument();
  });

  it("ukáže jen zvolené dlaždice a respektuje vypnuté moduly", async () => {
    mockFetch([
      ...base,
      settings({
        "ui.dashboard_widgets": ["quick", "stats", "recent"],
        "modules.inventory": false,
      }),
    ]);
    renderWithProviders(<DashboardPage />);
    expect(await screen.findByText("Poslední pohyby")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByText("Dochází zásoba")).not.toBeInTheDocument());
    expect(screen.queryByText(/nemá umístění/)).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Inventura/ })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Skenovat/ })).toBeInTheDocument();
  });

  it("„Upravit přehled“ uloží výběr jako osobní nastavení", async () => {
    const { calls } = mockFetch([
      ...base,
      [/^PUT \/settings\/ui\.dashboard_widgets/, () => new Response(null, { status: 204 })],
    ]);
    renderWithProviders(<DashboardPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Upravit přehled" }));
    fireEvent.click(screen.getByLabelText("Končí záruka"));
    fireEvent.click(screen.getByRole("button", { name: "Uložit" }));
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    const body = calls.find((c) => c.method === "PUT")!.body as { value: string[]; scope: string };
    expect(body.scope).toBe("user");
    expect(body.value).not.toContain("warranty");
    expect(body.value).toContain("low_stock");
  });
});
