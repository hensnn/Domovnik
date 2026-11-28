import { fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { mockFetch, renderWithProviders } from "../test/utils";
import Layout from "./Layout";

vi.mock("../features/auth/AuthProvider", () => ({
  useAuth: () => ({
    can: () => true,
    isAdmin: true,
    me: { user: { display_name: "Tester", role: "admin" } },
    logout: async () => {},
  }),
}));
vi.mock("./useLiveUpdates", () => ({ useLiveUpdates: () => {} }));
vi.mock("./useTheme", () => ({ useThemeSetting: () => {} })); // jsdom nemá matchMedia

const settings = (values: Record<string, unknown>) =>
  [/^GET \/settings/, () => Object.entries(values).map(([key, value]) => ({ key, value }))] as [
    RegExp,
    () => object,
  ];

afterEach(() => vi.restoreAllMocks());

describe("Layout – hlavní tlačítko a moduly", () => {
  it("výchozí: přidat z fotky, skenování i inventura v nabídce", async () => {
    mockFetch([]);
    renderWithProviders(<Layout />);
    const links = await screen.findAllByRole("link", { name: "Přidat z fotky" });
    expect(links[0]).toHaveAttribute("href", "/add-photo");
    expect(screen.getByRole("link", { name: "Inventura" })).toBeInTheDocument();
  });

  it("diktování jako hlavní způsob a vypnuté moduly", async () => {
    mockFetch([
      settings({
        "ui.primary_input": "voice",
        "modules.labels": false,
        "modules.inventory": false,
      }),
    ]);
    renderWithProviders(<Layout />);
    const links = await screen.findAllByRole("link", { name: "Nadiktovat" });
    expect(links[0]).toHaveAttribute("href", "/assistant?mic=1");
    await waitFor(() =>
      expect(screen.queryByRole("link", { name: "Inventura" })).not.toBeInTheDocument(),
    );
    expect(screen.queryByRole("link", { name: "Skenovat" })).not.toBeInTheDocument();
  });

  it("„jak kdy“ otevře nabídku způsobů přidání", async () => {
    mockFetch([settings({ "ui.primary_input": "mixed" })]);
    renderWithProviders(<Layout />);
    const buttons = await screen.findAllByRole("button", { name: "Přidat" });
    fireEvent.click(buttons[0]);
    expect(await screen.findByText("Jak chceš přidat věci?")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Zapsat ručně" })).toHaveAttribute(
      "href",
      "/items?new=1",
    );
  });
});
