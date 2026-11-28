// Čistá logika doplňujících otázek při kontrole nálezů z fotky.

import type { TFunction } from "i18next";

import type { FollowUpQuestion } from "../../api/types";
import type { UndoEntry } from "../../lib/photos";

/** Zodpovězená otázka: která možnost a co je potřeba k jejímu vrácení. */
export interface Answered {
  questionId: string;
  optionId: string;
  undo: UndoEntry[];
}

/** Index první otázky, která není zodpovězená ani přeskočená (−1 = všechny vyřízené). */
export function firstOpen(
  questions: FollowUpQuestion[],
  answers: Answered[],
  skipped: string[],
): number {
  return questions.findIndex(
    (q) => !answers.some((a) => a.questionId === q.id) && !skipped.includes(q.id),
  );
}

/**
 * Vrátit (nebo změnit) jde jen poslední odpověď: starší odpovědi mohou sahat na stejné
 * nálezy a jejich vrácení by přepsalo to, co udělaly ty novější.
 */
export const isLastAnswered = (answers: Answered[], questionId: string) =>
  answers.length > 0 && answers[answers.length - 1].questionId === questionId;

/** Text otázky: od AI je hotový, otázky z pravidel se skládají z překladů. */
export function questionTitle(q: FollowUpQuestion, t: TFunction): string {
  if (q.text) return q.text;
  return t(`photos.questions.kind.${q.kind}`, { count: q.indexes.length });
}
