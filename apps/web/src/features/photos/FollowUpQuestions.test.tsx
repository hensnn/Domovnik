import { fireEvent, screen, within } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";

import type { FollowUpQuestion, PhotoAnalysis } from "../../api/types";
import i18n from "../../i18n";
import { mockFetch, renderWithProviders } from "../../test/utils";
import ReviewScreen from "./ReviewScreen";
import { type Answered, firstOpen, isLastAnswered, questionTitle } from "./followup";

beforeAll(() => {
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  );
  window.HTMLElement.prototype.scrollIntoView = vi.fn();
});
afterEach(() => vi.restoreAllMocks());

const det = (id: string, name: string, confidence = 0.9) => ({
  id,
  label: name,
  bbox: null,
  confidence,
  status: "pending" as const,
  suggested: { name, category_path: [], tags: [], quantity: 1, unit: "ks" },
  suggested_location: null,
  matched_item: null,
});

const questions: FollowUpQuestion[] = [
  {
    id: "q1",
    kind: "ai",
    text: "Kam zařadit kladivo?",
    detection_ids: ["d1"],
    indexes: [1],
    options: [
      {
        id: "o1",
        label: "Nářadí › Ruční",
        label_key: null,
        edits: [{ detection_id: "d1", index: 1, changes: { category_path: ["Nářadí", "Ruční"] } }],
      },
      { id: "o2", label: "Nechat", label_key: null, edits: [] },
    ],
  },
  {
    id: "q2",
    kind: "uncertain",
    text: null,
    detection_ids: ["d2", "d3"],
    indexes: [2, 3],
    options: [
      {
        id: "o1",
        label: null,
        label_key: "accept",
        edits: [
          { detection_id: "d2", index: 2, choice: "accept", changes: {} },
          { detection_id: "d3", index: 3, choice: "accept", changes: {} },
        ],
      },
      {
        id: "o2",
        label: null,
        label_key: "reject",
        edits: [
          { detection_id: "d2", index: 2, choice: "reject", changes: {} },
          { detection_id: "d3", index: 3, choice: "reject", changes: {} },
        ],
      },
    ],
  },
];

const analysis: PhotoAnalysis = {
  id: "an1",
  status: "done",
  file_id: "file1",
  scene: "Police",
  detections: [det("d1", "Kladivo"), det("d2", "Cosi", 0.3), det("d3", "Něco", 0.2)],
  questions,
};

const renderReview = (a: PhotoAnalysis = analysis) => {
  mockFetch([]);
  return renderWithProviders(
    <ReviewScreen
      analysis={a}
      committing={false}
      error={null}
      onCommit={() => {}}
      onCancel={() => {}}
    />,
  );
};

describe("doplňující otázky – logika", () => {
  const answered = (id: string): Answered => ({ questionId: id, optionId: "o1", undo: [] });

  it("najde první nevyřízenou otázku", () => {
    expect(firstOpen(questions, [], [])).toBe(0);
    expect(firstOpen(questions, [answered("q1")], [])).toBe(1);
    expect(firstOpen(questions, [answered("q2")], ["q1"])).toBe(-1);
  });

  it("vrátit jde jen poslední odpověď", () => {
    const list = [answered("q1"), answered("q2")];
    expect(isLastAnswered(list, "q2")).toBe(true);
    expect(isLastAnswered(list, "q1")).toBe(false);
    expect(isLastAnswered([], "q1")).toBe(false);
  });

  it("otázky z pravidel mají přeložený text podle počtu věcí", () => {
    const t = i18n.t.bind(i18n);
    expect(questionTitle(questions[0], t)).toBe("Kam zařadit kladivo?");
    expect(questionTitle(questions[1], t)).toBe("Tyhle 2 věci jsem poznal jen nejistě. Zapsat je?");
  });
});

describe("doplňující otázky – v kontrole nálezů", () => {
  it("odpověď upraví koncept, přejde na další otázku a poslední jde vrátit", () => {
    renderReview();
    const box = screen.getByRole("region", { name: "Doplňující otázky" });
    expect(within(box).getByText("Otázka 1 z 2")).toBeInTheDocument();
    expect(within(box).getByText("Kam zařadit kladivo?")).toBeInTheDocument();
    expect(within(box).getByText("Týká se položky č. 1.")).toBeInTheDocument();

    fireEvent.click(within(box).getByRole("button", { name: "Nářadí › Ruční" }));
    // kategorie se propsala do karty nálezu
    expect(screen.getByRole("article", { name: /Kladivo/ })).toHaveTextContent("Nářadí");

    // druhá otázka je z pravidel: text i možnosti z překladů
    expect(within(box).getByText("Otázka 2 z 2")).toBeInTheDocument();
    expect(within(box).getByText(/poznal jen nejistě/)).toBeInTheDocument();
    fireEvent.click(within(box).getByRole("button", { name: "Nezapisovat" }));
    const rejected = screen.getByRole("article", { name: /Cosi/ });
    expect(within(rejected).getByRole("button", { name: "Zamítnout" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );

    // vše vyřízeno → souhrn; po znovuotevření jde vrátit jen poslední odpověď
    expect(screen.getByText("Doplňující otázky: zodpovězeno 2 z 2")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Zobrazit otázky" }));
    const again = screen.getByRole("region", { name: "Doplňující otázky" });
    expect(within(again).getByText("Vrátit jde jen poslední odpověď.")).toBeInTheDocument();
    fireEvent.click(within(again).getByRole("button", { name: "Další otázka" }));
    fireEvent.click(within(again).getByRole("button", { name: "Vrátit odpověď" }));
    expect(
      within(screen.getByRole("article", { name: /Cosi/ })).getByRole("button", {
        name: "Zamítnout",
      }),
    ).toHaveAttribute("aria-pressed", "false");
  });

  it("přeskočení nic nemění a „Jiné…“ předá otázku asistentovi", () => {
    renderReview();
    const box = screen.getByRole("region", { name: "Doplňující otázky" });
    fireEvent.click(within(box).getByRole("button", { name: "Jiné…" }));
    const input = screen.getByPlaceholderText(/co upravit/) as HTMLTextAreaElement;
    expect(input.value).toContain("Kam zařadit kladivo?");

    fireEvent.click(within(box).getByRole("button", { name: "Přeskočit" }));
    expect(within(box).getByText("Otázka 2 z 2")).toBeInTheDocument();
    expect(screen.getByRole("article", { name: /Kladivo/ })).not.toHaveTextContent("Nářadí");
  });

  it("bez otázek se nic nezobrazuje", () => {
    renderReview({ ...analysis, questions: [] });
    expect(screen.queryByRole("region", { name: "Doplňující otázky" })).not.toBeInTheDocument();
  });
});
