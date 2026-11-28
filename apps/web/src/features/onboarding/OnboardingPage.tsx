import { useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { ArrowLeft, ArrowRight, Check, Plus, Sparkles, Undo2, X } from "lucide-react";
import type { TFunction } from "i18next";
import { type FormEvent, type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useNavigate, useSearchParams } from "react-router-dom";

import { useApiMutation } from "../../api/hooks";
import type {
  OnboardingPlanItem,
  OnboardingPreview,
  OnboardingProfile,
  OnboardingQuestion,
  OnboardingResult,
  OnboardingScope,
} from "../../api/types";
import { Button, Card, Input, Spinner, errorMessage, useToast } from "../../components/ui";
import ChangeSetCard from "../assistant/ChangeSetCard";
import { useAuth } from "../auth/AuthProvider";
import { onboardingApi, useOnboarding } from "./api";
import {
  type Answers,
  STEP_LINKS,
  addCustom,
  canPickMore,
  cleanAnswers,
  closeSkip,
  customName,
  defaultPart,
  formatSettingValue,
  isCustom,
  percentDone,
  questionsFor,
  suggestedRooms,
  toggleAnswer,
} from "./logic";

const PROFILES = ["find", "stock", "assets", "organize"] as const;
const GROUPS = ["setting", "knowledge", "location", "category"] as const;

/** Úvodní dotazník: otázky po jedné → výsledek s plánem → použití. */
export default function OnboardingPage() {
  const { t } = useTranslation();
  const { isAdmin } = useAuth();
  const [params, setParams] = useSearchParams();
  const info = useOnboarding();

  const requested = params.get("part");
  const part: OnboardingScope =
    requested === "household" || requested === "user"
      ? requested
      : (defaultPart(info.data?.status, isAdmin) ?? (isAdmin ? "household" : "user"));
  const title = `${t("onboarding.title")} · ${t(`onboarding.part.${part}`)}`;

  if (info.isPending)
    return (
      <Shell title={t("onboarding.title")}>
        <Spinner />
      </Shell>
    );
  if (info.isError)
    return (
      <Shell title={t("onboarding.title")}>
        <p role="alert" className="text-sm text-red-600">
          {errorMessage(info.error)}
        </p>
      </Shell>
    );
  if (part === "household" && !isAdmin) {
    return (
      <Shell title={t("onboarding.title")}>
        <p className="text-sm text-slate-600 dark:text-slate-300">{t("onboarding.noQuestions")}</p>
        <Link to="/onboarding?part=user" className="text-sm font-medium text-brand-700">
          {t("onboarding.part.user")}
        </Link>
      </Shell>
    );
  }
  // jiná část = čistý start (po domácí části lze pokračovat osobní)
  return (
    <Wizard
      key={part}
      part={part}
      title={title}
      questions={questionsFor(info.data.questions, part)}
      userPending={info.data.status.user_pending}
      onContinue={() => setParams({ part: "user" })}
    />
  );
}

function Wizard({
  part,
  title,
  questions,
  userPending,
  onContinue,
}: {
  part: OnboardingScope;
  title: string;
  questions: OnboardingQuestion[];
  userPending: boolean;
  onContinue: () => void;
}) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const toast = useToast();
  const qc = useQueryClient();

  const [answers, setAnswers] = useState<Answers>({});
  const [step, setStep] = useState(0);
  const [preview, setPreview] = useState<OnboardingPreview | null>(null);
  const [result, setResult] = useState<OnboardingResult | null>(null);
  const [skip, setSkip] = useState<Set<string>>(new Set());
  const [error, setError] = useState<string | null>(null);

  const refresh = () => {
    for (const key of ["onboarding", "settings", "locations", "categories", "knowledge", "stats"])
      void qc.invalidateQueries({ queryKey: [key] });
  };

  const evaluate = useApiMutation((a: Answers) => onboardingApi.preview(part, cleanAnswers(a)), {
    invalidate: false,
    onSuccess: (res) => {
      setPreview(res);
      setSkip(new Set());
      setError(null);
    },
  });
  const apply = useApiMutation(() => onboardingApi.apply(part, cleanAnswers(answers), [...skip]), {
    invalidate: false,
    onSuccess: (res) => {
      setResult(res);
      setError(null);
      refresh();
    },
  });
  const dismiss = useApiMutation(() => onboardingApi.skip(part), {
    invalidate: false,
    onSuccess: () => {
      refresh();
      toast(t("onboarding.dismissed"));
      navigate("/");
    },
  });
  const fail = (e: unknown) => setError(errorMessage(e));

  if (result) {
    return (
      <Shell title={title}>
        <DoneView
          result={result}
          canContinue={part === "household" && userPending}
          onContinue={onContinue}
          onReverted={refresh}
        />
      </Shell>
    );
  }

  if (preview) {
    const effectiveSkip = closeSkip(preview.items, skip);
    return (
      <Shell title={title}>
        <ResultView
          preview={preview}
          skip={effectiveSkip}
          onToggle={(id, on) => {
            const next = new Set(skip);
            if (on) {
              // zapnutí potomka zapne i přeskočené předky (jinak by ho server přeskočil)
              for (const it of preview.items)
                if (id === it.id || id.startsWith(`${it.id}/`)) next.delete(it.id);
            } else next.add(id);
            setSkip(next);
          }}
          busy={apply.isPending}
          error={error}
          onApply={() => apply.mutate(undefined, { onError: fail })}
          onBack={() => setPreview(null)}
        />
      </Shell>
    );
  }

  const q = questions[step];
  if (!q) {
    return (
      <Shell title={title}>
        <Spinner label={t("onboarding.loadingPlan")} />
      </Shell>
    );
  }
  const current = answers[q.id] ?? [];
  const last = step === questions.length - 1;

  const goNext = (next: Answers) => {
    if (last) evaluate.mutate(next, { onError: fail });
    else {
      // místnosti předvyplnit podle typu bydlení, dokud je uživatel sám nevybral
      const upcoming = questions[step + 1];
      if (upcoming?.id === "rooms" && next.rooms === undefined) {
        const rooms = suggestedRooms(next.housing?.[0]);
        if (rooms.length) {
          next = { ...next, rooms };
          setAnswers(next);
        }
      }
      setStep(step + 1);
    }
  };
  const pick = (option: string) => {
    const next = { ...answers, [q.id]: toggleAnswer(q, current, option) };
    setAnswers(next);
    setError(null);
    if (q.kind === "single") goNext(next);
  };

  return (
    <Shell
      title={title}
      onDismiss={step === 0 ? () => dismiss.mutate(undefined, { onError: fail }) : undefined}
    >
      {step === 0 && (
        <p className="text-sm text-slate-600 dark:text-slate-300">
          {t(`onboarding.intro.${part}`)}
        </p>
      )}
      <div>
        <div className="mb-1 flex justify-between text-xs text-slate-500">
          <span>{t("onboarding.progress", { step: step + 1, total: questions.length })}</span>
        </div>
        <div
          role="progressbar"
          aria-valuemin={0}
          aria-valuemax={questions.length}
          aria-valuenow={step}
          className="h-1.5 overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800"
        >
          <div
            className="h-full rounded-full bg-brand-600 transition-all"
            style={{ width: `${percentDone(step, questions.length)}%` }}
          />
        </div>
      </div>

      <QuestionCard
        q={q}
        current={current}
        onPick={pick}
        onChange={(v) => setAnswers({ ...answers, [q.id]: v })}
      />

      {error && (
        <p role="alert" className="text-sm text-red-600">
          {error}
        </p>
      )}

      <div className="flex flex-wrap items-center gap-2">
        <Button disabled={step === 0 || evaluate.isPending} onClick={() => setStep(step - 1)}>
          <ArrowLeft className="size-4" /> {t("onboarding.back")}
        </Button>
        <Button
          variant="ghost"
          disabled={evaluate.isPending}
          onClick={() => {
            const next = { ...answers, [q.id]: [] };
            setAnswers(next);
            goNext(next);
          }}
        >
          {t("onboarding.skipQuestion")}
        </Button>
        {(q.kind === "multi" || last) && (
          <Button
            variant="primary"
            className="ml-auto"
            disabled={evaluate.isPending}
            onClick={() => goNext(answers)}
          >
            {last ? t("onboarding.finish") : t("onboarding.next")}
            {last ? <Sparkles className="size-4" /> : <ArrowRight className="size-4" />}
          </Button>
        )}
      </div>
    </Shell>
  );
}

function Shell({
  title,
  onDismiss,
  children,
}: {
  title: string;
  onDismiss?: () => void;
  children: ReactNode;
}) {
  const { t } = useTranslation();
  return (
    <div className="min-h-dvh bg-slate-50 dark:bg-slate-950">
      <div className="mx-auto flex max-w-xl flex-col gap-4 p-4 md:py-8">
        <header className="flex items-center gap-2">
          <h1 className="mr-auto text-lg font-bold">{title}</h1>
          {onDismiss && (
            <Button variant="ghost" size="sm" onClick={onDismiss}>
              {t("onboarding.dismiss")}
            </Button>
          )}
          <Link
            to="/"
            aria-label={t("onboarding.close")}
            title={t("onboarding.close")}
            className="rounded-lg p-2 text-slate-500 hover:bg-slate-200 dark:hover:bg-slate-800"
          >
            <X className="size-5" />
          </Link>
        </header>
        {children}
      </div>
    </div>
  );
}

function QuestionCard({
  q,
  current,
  onPick,
  onChange,
}: {
  q: OnboardingQuestion;
  current: string[];
  onPick: (option: string) => void;
  onChange: (values: string[]) => void;
}) {
  const { t } = useTranslation();
  const [custom, setCustom] = useState("");
  const hint = t(`onboarding.q.${q.id}.hint`, "");
  const full = q.kind === "multi" && !canPickMore(q, current);

  const submitCustom = (e: FormEvent) => {
    e.preventDefault();
    onChange(addCustom(current, custom));
    setCustom("");
  };

  return (
    <Card className="space-y-3">
      <div>
        <h2 className="text-base font-semibold">{t(`onboarding.q.${q.id}.title`)}</h2>
        {hint && <p className="mt-0.5 text-sm text-slate-500">{hint}</p>}
        {q.kind === "multi" && (
          <p className="mt-0.5 text-xs text-slate-500">
            {q.max_choices
              ? t("onboarding.pickUpTo", { count: q.max_choices })
              : t("onboarding.pickMany")}
          </p>
        )}
      </div>
      <div className={clsx("grid gap-2", q.options.length > 6 && "sm:grid-cols-2")}>
        {q.options.map((option) => {
          const on = current.includes(option);
          return (
            <button
              key={option}
              type="button"
              aria-pressed={on}
              disabled={!on && full}
              onClick={() => onPick(option)}
              className={clsx(
                "flex min-h-12 items-center gap-2 rounded-xl border px-3 py-2 text-left text-sm font-medium transition-colors disabled:opacity-50",
                on
                  ? "border-brand-600 bg-brand-50 text-brand-900 dark:bg-brand-700/20 dark:text-brand-100"
                  : "border-slate-300 bg-white hover:border-brand-500 dark:border-slate-700 dark:bg-slate-900",
              )}
            >
              <span
                className={clsx(
                  "flex size-5 shrink-0 items-center justify-center border",
                  q.kind === "single" ? "rounded-full" : "rounded",
                  on ? "border-brand-600 bg-brand-600 text-white" : "border-slate-400",
                )}
                aria-hidden
              >
                {on && <Check className="size-3.5" />}
              </span>
              {t(`onboarding.q.${q.id}.o.${option}`)}
            </button>
          );
        })}
        {current.filter(isCustom).map((value) => (
          <button
            key={value}
            type="button"
            aria-pressed
            onClick={() => onChange(current.filter((c) => c !== value))}
            className="flex min-h-12 items-center gap-2 rounded-xl border border-brand-600 bg-brand-50 px-3 py-2 text-left text-sm font-medium text-brand-900 dark:bg-brand-700/20 dark:text-brand-100"
          >
            <span
              className="flex size-5 shrink-0 items-center justify-center rounded border border-brand-600 bg-brand-600 text-white"
              aria-hidden
            >
              <Check className="size-3.5" />
            </span>
            {customName(value)}
          </button>
        ))}
      </div>
      {q.allow_custom && (
        <form onSubmit={submitCustom} className="flex gap-2">
          <Input
            value={custom}
            maxLength={60}
            onChange={(e) => setCustom(e.target.value)}
            placeholder={t("onboarding.customRoom")}
            aria-label={t("onboarding.customRoom")}
          />
          <Button type="submit" disabled={!custom.trim()}>
            <Plus className="size-4" /> {t("onboarding.addCustom")}
          </Button>
        </form>
      )}
    </Card>
  );
}

function ProfileBars({ profile }: { profile: OnboardingProfile }) {
  const { t } = useTranslation();
  if (!profile.top.length) return null;
  return (
    <Card className="space-y-3">
      <h2 className="font-semibold">{t("onboarding.result.profileTitle")}</h2>
      <ul className="space-y-2">
        {PROFILES.map((p) => (
          <li key={p}>
            <div className="mb-0.5 flex justify-between text-sm">
              <span className={clsx(profile.top.includes(p) && "font-semibold")}>
                {t(`onboarding.profile.${p}`)}
              </span>
              <span className="text-xs text-slate-500">{profile.percent[p] ?? 0} %</span>
            </div>
            <div className="h-2 overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800">
              <div
                className={clsx(
                  "h-full rounded-full",
                  profile.top.includes(p) ? "bg-brand-600" : "bg-slate-400",
                )}
                style={{ width: `${profile.percent[p] ?? 0}%` }}
              />
            </div>
          </li>
        ))}
      </ul>
      <p className="text-sm text-slate-600 dark:text-slate-300">
        {t(`onboarding.profileText.${profile.top[0]}`)}
      </p>
    </Card>
  );
}

function itemText(item: OnboardingPlanItem, t: TFunction) {
  if (item.kind === "setting") {
    return {
      main: `${item.label}: ${formatSettingValue(item.key, item.value, t)}`,
      sub: t("onboarding.result.from", {
        value: formatSettingValue(item.key, item.current, t),
      }),
    };
  }
  if (item.kind === "knowledge") {
    return {
      main: item.title,
      sub: item.enabled ? item.content : `${item.content} (${t("onboarding.result.disabledRule")})`,
    };
  }
  return { main: item.path.join(" › "), sub: "" };
}

function ResultView({
  preview,
  skip,
  onToggle,
  busy,
  error,
  onApply,
  onBack,
}: {
  preview: OnboardingPreview;
  skip: Set<string>;
  onToggle: (id: string, on: boolean) => void;
  busy: boolean;
  error: string | null;
  onApply: () => void;
  onBack: () => void;
}) {
  const { t } = useTranslation();
  return (
    <>
      <ProfileBars profile={preview.profile} />
      <Card className="space-y-3">
        <div>
          <h2 className="font-semibold">{t("onboarding.result.planTitle")}</h2>
          <p className="text-sm text-slate-500">
            {preview.items.length ? t("onboarding.result.planHint") : t("onboarding.result.empty")}
          </p>
        </div>
        {GROUPS.map((group) => {
          const items = preview.items.filter((i) => i.kind === group);
          if (!items.length) return null;
          return (
            <section key={group} aria-label={t(`onboarding.result.group.${group}`)}>
              <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-500">
                {t(`onboarding.result.group.${group}`)}
              </h3>
              <ul className="space-y-1.5">
                {items.map((item) => {
                  const text = itemText(item, t);
                  const on = !skip.has(item.id);
                  return (
                    <li key={item.id} className="flex items-start gap-2 text-sm">
                      <input
                        type="checkbox"
                        id={`plan-${item.id}`}
                        checked={on}
                        onChange={(e) => onToggle(item.id, e.target.checked)}
                        className="mt-0.5 size-4 shrink-0 accent-brand-600"
                      />
                      <label
                        htmlFor={`plan-${item.id}`}
                        className={clsx("min-w-0 flex-1", !on && "text-slate-400 line-through")}
                      >
                        {text.main}
                        {text.sub && (
                          <span className="block text-xs text-slate-500">{text.sub}</span>
                        )}
                      </label>
                    </li>
                  );
                })}
              </ul>
            </section>
          );
        })}
      </Card>
      {error && (
        <p role="alert" className="text-sm text-red-600">
          {error}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        <Button disabled={busy} onClick={onBack}>
          <ArrowLeft className="size-4" /> {t("onboarding.result.editAnswers")}
        </Button>
        <Button variant="primary" className="ml-auto" disabled={busy} onClick={onApply}>
          <Check className="size-4" /> {t("onboarding.result.apply")}
        </Button>
      </div>
    </>
  );
}

function DoneView({
  result,
  canContinue,
  onContinue,
  onReverted,
}: {
  result: OnboardingResult;
  canContinue: boolean;
  onContinue: () => void;
  onReverted: () => void;
}) {
  const { t } = useTranslation();
  const toast = useToast();
  const { can } = useAuth();
  const [reverted, setReverted] = useState(false);
  const revert = useApiMutation(() => onboardingApi.revert(result.response_id), {
    invalidate: false,
    onSuccess: () => {
      setReverted(true);
      onReverted();
      toast(t("onboarding.done.reverted"));
    },
  });
  const changed = result.settings_changed + result.knowledge_added > 0;

  return (
    <>
      <Card className="space-y-2">
        <h2 className="font-semibold">{t("onboarding.done.title")}</h2>
        <p className="text-sm">
          {result.settings_changed
            ? t("onboarding.done.summary", { count: result.settings_changed })
            : t("onboarding.done.nothing")}
          {result.knowledge_added > 0 &&
            ` ${t("onboarding.done.knowledge", { count: result.knowledge_added })}`}
        </p>
        {changed && !reverted && (
          <Button
            size="sm"
            disabled={revert.isPending}
            onClick={() =>
              revert.mutate(undefined, { onError: (e) => toast(errorMessage(e), "error") })
            }
          >
            <Undo2 className="size-4" /> {t("onboarding.done.revert")}
          </Button>
        )}
        {reverted && <p className="text-sm text-slate-500">{t("onboarding.done.reverted")}</p>}
      </Card>

      {result.change_set && (
        <div className="space-y-1">
          <p className="text-sm text-slate-600 dark:text-slate-300">
            {t("onboarding.done.structure")}
          </p>
          <ChangeSetCard changeSet={result.change_set} canWrite={can("items:write")} />
        </div>
      )}

      {result.next_steps.length > 0 && (
        <Card className="space-y-2">
          <h2 className="font-semibold">{t("onboarding.done.nextTitle")}</h2>
          <ul className="space-y-1">
            {result.next_steps.map((s) => (
              <li key={s}>
                <Link
                  to={STEP_LINKS[s] ?? "/"}
                  className="flex items-center gap-2 rounded-lg px-2 py-1.5 text-sm font-medium text-brand-700 hover:bg-slate-100 dark:text-brand-100 dark:hover:bg-slate-800"
                >
                  <ArrowRight className="size-4" /> {t(`onboarding.step.${s}`)}
                </Link>
              </li>
            ))}
          </ul>
        </Card>
      )}

      <div className="flex flex-wrap gap-2">
        {canContinue && (
          <Button variant="primary" onClick={onContinue}>
            {t("onboarding.done.continueUser")} <ArrowRight className="size-4" />
          </Button>
        )}
        <Link
          to="/"
          className="inline-flex items-center rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-sm font-medium hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-900 dark:hover:bg-slate-800"
        >
          {t("onboarding.done.home")}
        </Link>
      </div>
    </>
  );
}
