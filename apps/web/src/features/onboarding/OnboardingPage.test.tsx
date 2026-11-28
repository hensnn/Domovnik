import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { OnboardingInfo, OnboardingPreview, OnboardingResult } from "../../api/types";
import { mockFetch, renderWithProviders } from "../../test/utils";
import OnboardingBanner from "./OnboardingBanner";
import OnboardingPage from "./OnboardingPage";

let admin = true;
vi.mock("../auth/AuthProvider", () => ({
  useAuth: () => ({ can: () => true, isAdmin: admin, me: {}, logout: async () => {} }),
}));

const info = (household_pending = true, user_pending = true): OnboardingInfo => ({
  version: 1,
  questions: [
    {
      id: "housing",
      scope: "household",
      kind: "single",
      options: ["flat", "house"],
      max_choices: null,
      allow_custom: false,
    },
    {
      id: "rooms",
      scope: "household",
      kind: "multi",
      options: ["hall", "kitchen", "living", "bedroom", "bathroom", "garage"],
      max_choices: null,
      allow_custom: true,
    },
    {
      id: "input",
      scope: "user",
      kind: "single",
      options: ["photo", "voice"],
      max_choices: null,
      allow_custom: false,
    },
  ],
  status: { household: null, user: null, household_pending, user_pending },
});

const preview: OnboardingPreview = {
  scope: "household",
  profile: {
    scores: { find: 4, stock: 0, assets: 0, organize: 1 },
    percent: { find: 100, stock: 0, assets: 0, organize: 25 },
    top: ["find"],
  },
  next_steps: ["walkthrough"],
  items: [
    {
      id: "set:items.granularity",
      kind: "setting",
      key: "items.granularity",
      label: "Podrobnost evidence",
      type: "enum",
      value: "container",
      current: "auto",
    },
    { id: "loc:Byt", kind: "location", path: ["Byt"], location_kind: "building" },
    { id: "loc:Byt/Kuchyň", kind: "location", path: ["Byt", "Kuchyň"], location_kind: "room" },
  ],
};

const result: OnboardingResult = {
  response_id: "r1",
  scope: "household",
  profile: preview.profile,
  next_steps: ["walkthrough"],
  change_set: {
    id: "cs1",
    summary: "Kostra domu a kategorií z dotazníku",
    status: "applied",
    auto_applied: false,
    created_at: null,
    risky: false,
    needs_ui_confirmation: false,
    reversible: true,
    operations: [
      {
        id: "o1",
        seq: 0,
        op: "create_location",
        status: "applied",
        error: null,
        description: "Nové umístění „Byt“",
      },
    ],
  },
  settings_changed: 1,
  knowledge_added: 0,
};

afterEach(() => {
  admin = true;
  localStorage.clear();
  vi.restoreAllMocks();
});

describe("OnboardingPage", () => {
  it("projde otázky, ukáže plán a použije ho bez odškrtnutých položek", async () => {
    const { calls } = mockFetch([
      [/^GET \/onboarding/, () => info()],
      [/^POST \/onboarding\/preview/, () => preview],
      [/^POST \/onboarding\/apply/, () => result],
    ]);
    renderWithProviders(<OnboardingPage />, "/onboarding?part=household");

    expect(await screen.findByText("Kde věci máte?")).toBeInTheDocument();
    expect(screen.getByText("Otázka 1 z 2")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Byt" })); // jedna volba = rovnou dál

    // místnosti jsou předvyplněné podle bydlení a jde přidat vlastní
    expect(await screen.findByText("Které prostory chcete založit?")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Kuchyň" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "Garáž" })).toHaveAttribute("aria-pressed", "false");
    fireEvent.change(screen.getByLabelText("Vlastní místnost"), { target: { value: "Kotelna" } });
    fireEvent.click(screen.getByRole("button", { name: "Přidat" }));
    expect(screen.getByRole("button", { name: "Kotelna" })).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(screen.getByRole("button", { name: "Vyhodnotit" }));

    expect(await screen.findByText("Tohle nastavím")).toBeInTheDocument();
    const sent = calls.find((c) => c.path === "/onboarding/preview")!.body as {
      answers: Record<string, string[]>;
    };
    expect(sent.answers.housing).toEqual(["flat"]);
    expect(sent.answers.rooms).toEqual(expect.arrayContaining(["kitchen", "custom:Kotelna"]));
    expect(screen.getByText("Hledač")).toBeInTheDocument();
    expect(screen.getByText("Podrobnost evidence: krabice a police")).toBeInTheDocument();
    expect(screen.getByText("teď: nechat na AI")).toBeInTheDocument();

    // odškrtnutí budovy odškrtne i místnost pod ní
    fireEvent.click(screen.getByLabelText("Byt"));
    expect(screen.getByLabelText("Byt › Kuchyň")).not.toBeChecked();
    fireEvent.click(screen.getByRole("button", { name: "Použít" }));

    expect(await screen.findByText("Změnil jsem 1 nastavení.")).toBeInTheDocument();
    const applied = calls.find((c) => c.path === "/onboarding/apply")!.body as { skip: string[] };
    expect(applied.skip).toEqual(["loc:Byt"]);
    expect(screen.getByText("Nové umístění „Byt“")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Obchůzka/ })).toHaveAttribute("href", "/walkthrough");
    expect(screen.getByRole("button", { name: /Pokračovat mými 4 otázkami/ })).toBeInTheDocument();
  });

  it("přeskočení otázky pošle jen zodpovězené a jde se vrátit zpět", async () => {
    const { calls } = mockFetch([
      [/^GET \/onboarding/, () => info()],
      [/^POST \/onboarding\/preview/, () => ({ ...preview, items: [] })],
    ]);
    renderWithProviders(<OnboardingPage />, "/onboarding?part=household");
    fireEvent.click(await screen.findByRole("button", { name: "Přeskočit" }));
    expect(await screen.findByText("Otázka 2 z 2")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Zpět" }));
    expect(screen.getByText("Otázka 1 z 2")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Přeskočit" }));
    fireEvent.click(await screen.findByRole("button", { name: "Vyhodnotit" }));
    expect(await screen.findByText(/není co měnit/)).toBeInTheDocument();
    const sent = calls.find((c) => c.path === "/onboarding/preview")!.body as { answers: object };
    expect(sent.answers).toEqual({});
  });

  it("člen domácí část nevyplňuje, dostane jen osobní otázky", async () => {
    admin = false;
    mockFetch([[/^GET \/onboarding/, () => info()]]);
    const view = renderWithProviders(<OnboardingPage />, "/onboarding?part=household");
    expect(await screen.findByText(/jen administrátor/)).toBeInTheDocument();
    view.unmount();
    renderWithProviders(<OnboardingPage />, "/onboarding");
    expect(await screen.findByText("Jak budeš věci nejčastěji zadávat?")).toBeInTheDocument();
  });

  it("„Nechci vyplňovat“ dotazník odloží natrvalo", async () => {
    const { calls } = mockFetch([
      [/^GET \/onboarding/, () => info()],
      [/^POST \/onboarding\/skip/, () => new Response(null, { status: 204 })],
    ]);
    renderWithProviders(<OnboardingPage />, "/onboarding?part=household");
    fireEvent.click(await screen.findByRole("button", { name: "Nechci vyplňovat" }));
    await waitFor(() =>
      expect(calls.find((c) => c.path === "/onboarding/skip")?.body).toEqual({
        scope: "household",
      }),
    );
  });
});

describe("OnboardingBanner", () => {
  it("nabízí nevyplněnou část a jde schovat", async () => {
    mockFetch([[/^GET \/onboarding/, () => info(false, true)]]);
    renderWithProviders(<OnboardingBanner />);
    const link = await screen.findByRole("link", { name: "Začít" });
    expect(link).toHaveAttribute("href", "/onboarding?part=user");
    expect(screen.getByText(/4 krátké otázky/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Teď ne" }));
    expect(screen.queryByRole("link", { name: "Začít" })).not.toBeInTheDocument();
  });

  it("nic nenabízí, když je vše vyplněno", async () => {
    const { calls } = mockFetch([[/^GET \/onboarding/, () => info(false, false)]]);
    const { container } = renderWithProviders(<OnboardingBanner />);
    await waitFor(() => expect(calls.length).toBe(1));
    expect(within(container).queryByRole("link")).not.toBeInTheDocument();
  });
});
