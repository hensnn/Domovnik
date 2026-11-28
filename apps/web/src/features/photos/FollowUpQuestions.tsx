import clsx from "clsx";
import { ChevronLeft, ChevronRight, HelpCircle, Undo2 } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import type { FollowUpQuestion, RefineEdit } from "../../api/types";
import { Button, IconButton } from "../../components/ui";
import type { UndoEntry } from "../../lib/photos";
import { type Answered, firstOpen, isLastAnswered, questionTitle } from "./followup";

/**
 * Doplňující otázky k zatřídění nálezů: jedna karta s možnostmi na klepnutí. Odpověď jen
 * upraví koncept kontroly (stejně jako asistent) a poslední odpověď jde vrátit; věci se
 * zapíšou až závěrečným potvrzením.
 */
export default function FollowUpQuestions({
  questions,
  apply,
  undo,
  onOther,
}: {
  questions: FollowUpQuestion[];
  apply: (edits: RefineEdit[]) => { undo: UndoEntry[]; touched: string[]; indexes: number[] };
  undo: (entries: UndoEntry[]) => void;
  /** „Jiné…“ – předá otázku asistentovi při kontrole, kde jde odpovědět vlastními slovy */
  onOther: (question: string) => void;
}) {
  const { t } = useTranslation();
  const [answers, setAnswers] = useState<Answered[]>([]);
  const [skipped, setSkipped] = useState<string[]>([]);
  const [at, setAt] = useState(0);
  const [open, setOpen] = useState(true);

  if (questions.length === 0) return null;
  const done = firstOpen(questions, answers, skipped) === -1;

  if (!open || (done && at >= questions.length)) {
    return (
      <div className="flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm dark:border-slate-800 dark:bg-slate-900">
        <HelpCircle className="size-4 text-brand-600" aria-hidden />
        <span className="mr-auto">
          {t("photos.questions.summary", { answered: answers.length, total: questions.length })}
        </span>
        <Button
          size="sm"
          onClick={() => {
            setAt(0);
            setOpen(true);
          }}
        >
          {t("photos.questions.show")}
        </Button>
      </div>
    );
  }

  const q = questions[Math.min(at, questions.length - 1)];
  const answer = answers.find((a) => a.questionId === q.id);
  const canChange = !answer || isLastAnswered(answers, q.id);
  const title = questionTitle(q, t);

  const advance = (nextAnswers: Answered[], nextSkipped: string[]) => {
    const next = firstOpen(questions, nextAnswers, nextSkipped);
    if (next === -1) setAt(questions.length);
    else setAt(next);
  };

  const pick = (optionId: string) => {
    const option = q.options.find((o) => o.id === optionId);
    if (!option || !canChange) return;
    let rest = answers;
    if (answer) {
      undo(answer.undo); // změna poslední odpovědi = vrátit a použít jinou
      rest = answers.filter((a) => a.questionId !== q.id);
    }
    const applied = option.edits.length ? apply(option.edits) : null;
    const nextAnswers = [...rest, { questionId: q.id, optionId, undo: applied?.undo ?? [] }];
    setAnswers(nextAnswers);
    advance(nextAnswers, skipped);
  };

  const revert = () => {
    if (!answer) return;
    undo(answer.undo);
    setAnswers(answers.filter((a) => a.questionId !== q.id));
  };

  const skip = () => {
    const nextSkipped = skipped.includes(q.id) ? skipped : [...skipped, q.id];
    setSkipped(nextSkipped);
    advance(answers, nextSkipped);
  };

  return (
    <section
      aria-label={t("photos.questions.title")}
      className="space-y-2 rounded-xl border border-brand-200 bg-brand-50/60 p-3 dark:border-brand-700/40 dark:bg-brand-700/10"
    >
      <div className="flex items-center gap-1">
        <HelpCircle className="size-4 shrink-0 text-brand-600" aria-hidden />
        <span className="mr-auto text-xs font-medium text-slate-600 dark:text-slate-300">
          {t("photos.questions.progress", { step: at + 1, total: questions.length })}
        </span>
        <IconButton
          label={t("photos.questions.prev")}
          disabled={at === 0}
          onClick={() => setAt(at - 1)}
        >
          <ChevronLeft className="size-4" />
        </IconButton>
        <IconButton
          label={t("photos.questions.next")}
          disabled={at >= questions.length - 1}
          onClick={() => setAt(at + 1)}
        >
          <ChevronRight className="size-4" />
        </IconButton>
      </div>

      <div>
        <h3 className="text-sm font-semibold">{title}</h3>
        <p className="text-xs text-slate-500">
          {t("photos.questions.about", {
            count: q.indexes.length,
            items: [...q.indexes].sort((a, b) => a - b).join(", "),
          })}
        </p>
      </div>

      <div className="flex flex-wrap gap-2">
        {q.options.map((o) => {
          const chosen = answer?.optionId === o.id;
          return (
            <button
              key={o.id}
              type="button"
              aria-pressed={chosen}
              disabled={!canChange}
              onClick={() => pick(o.id)}
              className={clsx(
                "min-h-10 rounded-lg border px-3 py-1.5 text-left text-sm font-medium disabled:opacity-50",
                chosen
                  ? "border-brand-600 bg-brand-600 text-white"
                  : "border-slate-300 bg-white hover:border-brand-500 dark:border-slate-700 dark:bg-slate-900",
              )}
            >
              {o.label ?? t(`photos.questions.option.${o.label_key}`)}
            </button>
          );
        })}
      </div>

      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs">
        {answer ? (
          canChange ? (
            <button
              type="button"
              onClick={revert}
              className="inline-flex items-center gap-1 font-medium text-brand-700 dark:text-brand-100"
            >
              <Undo2 className="size-3" /> {t("photos.questions.undo")}
            </button>
          ) : (
            <span className="text-slate-500">{t("photos.questions.locked")}</span>
          )
        ) : (
          <>
            <button
              type="button"
              onClick={() => onOther(title)}
              className="font-medium text-brand-700 dark:text-brand-100"
            >
              {t("photos.questions.other")}
            </button>
            <button type="button" onClick={skip} className="text-slate-500">
              {t("photos.questions.skip")}
            </button>
          </>
        )}
        <button type="button" onClick={() => setOpen(false)} className="ml-auto text-slate-500">
          {t("photos.questions.hide")}
        </button>
      </div>
    </section>
  );
}
