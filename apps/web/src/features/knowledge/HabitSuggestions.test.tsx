import { fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { mockFetch, renderWithProviders } from "../../test/utils";
import HabitSuggestions, { type HabitSuggestion } from "./HabitSuggestions";

afterEach(() => vi.restoreAllMocks());

const suggestion: HabitSuggestion = {
  id: "h1",
  kind: "location",
  count: 4,
  from_label: "Elektro",
  to_label: "Dům › Dílna › Krabice Elektro",
  title: "Kam patří: Elektro",
  content: "Věci z kategorie „Elektro“ ukládej do umístění „Dům › Dílna › Krabice Elektro“.",
};

describe("HabitSuggestions", () => {
  it("admin návrh přijme jako pravidlo", async () => {
    let list = [suggestion];
    const { calls } = mockFetch([
      [/^GET \/knowledge\/suggestions/, () => list],
      [
        /^POST \/knowledge\/suggestions\/h1\/accept/,
        () => {
          list = [];
          return { id: "k1" };
        },
      ],
    ]);
    renderWithProviders(<HabitSuggestions canDecide />);
    expect(await screen.findByText(suggestion.content)).toBeInTheDocument();
    expect(screen.getByText("Opraveno 4×")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Uložit jako pravidlo" }));
    await waitFor(() => expect(screen.queryByText(suggestion.content)).not.toBeInTheDocument());
    expect(calls.some((c) => c.path === "/knowledge/suggestions/h1/accept")).toBe(true);
  });

  it("ostatní návrh jen vidí; bez návrhů se sekce neukáže", async () => {
    mockFetch([[/^GET \/knowledge\/suggestions/, () => [suggestion]]]);
    const view = renderWithProviders(<HabitSuggestions canDecide={false} />);
    expect(await screen.findByText(suggestion.content)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Uložit jako pravidlo" })).not.toBeInTheDocument();
    view.unmount();

    vi.restoreAllMocks();
    const { calls } = mockFetch([[/^GET \/knowledge\/suggestions/, () => []]]);
    renderWithProviders(<HabitSuggestions canDecide />);
    await waitFor(() => expect(calls).toHaveLength(1));
    expect(screen.queryByText("Návrhy ze zvyků")).not.toBeInTheDocument();
  });
});
