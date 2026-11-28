import { screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { mockFetch, renderWithProviders } from "../../test/utils";
import HealthCard, { type InventoryHealth, scoreTone } from "./HealthCard";

afterEach(() => vi.restoreAllMocks());

const health: InventoryHealth = {
  score: 62,
  items: 40,
  components: [
    { key: "placed", ok: 30, total: 40 },
    { key: "categorized", ok: 20, total: 40 },
    { key: "walkthrough", ok: 0, total: 0 },
  ],
  tasks: [
    { key: "review", count: 3, link: "/items?tag=ke kontrole" },
    { key: "unplaced", count: 10, link: "/items?unplaced=1" },
  ],
};

describe("HealthCard", () => {
  it("ukáže skóre, složky a úkoly s odkazy", async () => {
    mockFetch([[/^GET \/stats\/health/, () => health]]);
    renderWithProviders(<HealthCard />);
    expect(await screen.findByLabelText("Skóre 62 ze 100")).toBeInTheDocument();
    expect(screen.getByText("Věci s umístěním")).toBeInTheDocument();
    expect(screen.getByText("30 / 40")).toBeInTheDocument();
    expect(screen.queryByText("Obchůzka")).not.toBeInTheDocument(); // složka bez dat se neukazuje
    expect(
      screen.getByRole("link", { name: "Projít 3 věci označené „ke kontrole“" }),
    ).toHaveAttribute("href", "/items?tag=ke kontrole");
    expect(screen.getByRole("link", { name: "Zařadit 10 věcí bez umístění" })).toBeInTheDocument();
  });

  it("bez věcí se karta nezobrazí; barva skóre podle výše", async () => {
    const { calls } = mockFetch([
      [/^GET \/stats\/health/, () => ({ ...health, score: null, items: 0, tasks: [] })],
    ]);
    renderWithProviders(<HealthCard />);
    await waitFor(() => expect(calls).toHaveLength(1));
    expect(screen.queryByText("Zdraví inventáře")).not.toBeInTheDocument();
    expect(scoreTone(85)).toContain("emerald");
    expect(scoreTone(60)).toContain("amber");
    expect(scoreTone(20)).toContain("red");
  });
});
