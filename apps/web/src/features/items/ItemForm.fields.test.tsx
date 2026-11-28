import { fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { Item } from "../../api/types";
import { mockFetch, renderWithProviders } from "../../test/utils";
import ItemForm from "./ItemForm";

const base: [RegExp, () => object][] = [
  [/^GET \/categories/, () => [{ id: "c1", parent_id: null, name: "Nářadí", full_name: "Nářadí" }]],
  [/^GET \/locations/, () => []],
  [/^GET \/tags/, () => []],
];
const settings = (values: Record<string, unknown>) =>
  [/^GET \/settings/, () => Object.entries(values).map(([key, value]) => ({ key, value }))] as [
    RegExp,
    () => object,
  ];

beforeEach(() => localStorage.clear());
afterEach(() => vi.restoreAllMocks());

describe("ItemForm – pole podle nastavení", () => {
  it("výchozí nastavení ukazuje kategorii, stav i tagy jako dřív", async () => {
    mockFetch(base);
    renderWithProviders(<ItemForm onDone={() => {}} onCancel={() => {}} />);
    expect(await screen.findByLabelText("Kategorie")).toBeInTheDocument();
    expect(screen.getByLabelText("Stav")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Zobrazit všechna pole" })).not.toBeInTheDocument();
  });

  it("„minimal“ schová prázdná pole, ale jdou zobrazit; jednotka se bere z nastavení", async () => {
    const { calls } = mockFetch([
      ...base,
      settings({ "ui.item_fields": "minimal", "items.default_unit": "kus" }),
      [/^POST \/items$/, () => ({ id: "n1", name: "Kladivo" })],
    ]);
    renderWithProviders(<ItemForm onDone={() => {}} onCancel={() => {}} />);
    await waitFor(() => expect(screen.queryByLabelText("Kategorie")).not.toBeInTheDocument());
    expect(screen.queryByLabelText("Stav")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Název")).toBeInTheDocument();
    expect(screen.getByLabelText("Poznámky")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Název"), { target: { value: "Kladivo" } });
    fireEvent.click(screen.getByRole("button", { name: "Vytvořit" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST")).toBe(true));
    expect((calls.find((c) => c.method === "POST")!.body as { unit: string }).unit).toBe("kus");

    fireEvent.click(screen.getByRole("button", { name: "Zobrazit všechna pole" }));
    expect(screen.getByLabelText("Kategorie")).toBeInTheDocument();
    expect(screen.getByLabelText("Značka")).toBeInTheDocument(); // rozbalí i další údaje
  });

  it("vyplněná pole zůstávají vidět i v „minimal“; ceny schová items.show_prices", async () => {
    const item = {
      id: "i1",
      name: "Vrtačka",
      aliases: [],
      description: null,
      notes: null,
      category_id: "c1",
      status: "lent",
      is_consumable: false,
      unit: "ks",
      min_quantity: null,
      home_location_id: null,
      brand: "Bosch",
      model: null,
      serial_no: null,
      ean: null,
      condition: null,
      purchase_date: null,
      purchase_price: null,
      purchase_place: null,
      warranty_until: null,
      expires_at: null,
      est_value: "900.00",
      tags: [],
      placements: [],
      version: 1,
    } as unknown as Item;
    mockFetch([...base, settings({ "ui.item_fields": "minimal", "items.show_prices": false })]);
    renderWithProviders(<ItemForm item={item} onDone={() => {}} onCancel={() => {}} />);
    expect(await screen.findByLabelText("Kategorie")).toBeInTheDocument(); // má hodnotu
    expect(screen.getByLabelText("Stav")).toBeInTheDocument(); // jiný než výchozí
    expect(screen.getByLabelText("Značka")).toBeInTheDocument(); // úprava: další údaje rozbalené
    await waitFor(() => expect(screen.queryByLabelText("Pořizovací cena")).not.toBeInTheDocument());
    expect(screen.getByLabelText("Odhad hodnoty")).toBeInTheDocument(); // vyplněná cena zůstává
    expect(screen.queryByLabelText("Tagy")).not.toBeInTheDocument();
  });
});
