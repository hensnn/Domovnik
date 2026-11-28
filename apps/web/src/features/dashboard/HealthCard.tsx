import { useQuery } from "@tanstack/react-query";
import clsx from "clsx";
import { ArrowRight, HeartPulse } from "lucide-react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";

import { get } from "../../api/client";
import { Card } from "../../components/ui";

export interface InventoryHealth {
  score: number | null;
  items: number;
  components: { key: string; ok: number; total: number }[];
  tasks: { key: string; count: number; link: string }[];
}

export const scoreTone = (score: number) =>
  score >= 80 ? "text-emerald-600" : score >= 50 ? "text-amber-600" : "text-red-600";

/** Zdraví inventáře: jedno číslo, z čeho se skládá a nejvýš tři úkoly na teď. */
export default function HealthCard() {
  const { t } = useTranslation();
  const { data } = useQuery({
    queryKey: ["stats", "health"],
    queryFn: () => get<InventoryHealth>("/stats/health"),
  });
  if (!data || typeof data.score !== "number") return null; // bez věcí není co hodnotit
  const parts = data.components.filter((c) => c.total > 0);
  return (
    <Card className="space-y-3">
      <div className="flex items-center gap-3">
        <HeartPulse className="size-5 text-brand-600" aria-hidden />
        <h2 className="mr-auto font-semibold">{t("dashboard.health.title")}</h2>
        <span
          className={clsx("text-2xl font-bold leading-none", scoreTone(data.score))}
          aria-label={t("dashboard.health.score", { score: data.score })}
        >
          {data.score}
          <span className="text-sm font-medium text-slate-500"> / 100</span>
        </span>
      </div>
      <ul className="grid gap-x-4 gap-y-1.5 text-xs sm:grid-cols-2">
        {parts.map((c) => (
          <li key={c.key}>
            <div className="mb-0.5 flex justify-between">
              <span>{t(`dashboard.health.part.${c.key}`)}</span>
              <span className="text-slate-500">
                {c.ok} / {c.total}
              </span>
            </div>
            <div className="h-1.5 overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800">
              <div
                className="h-full rounded-full bg-brand-600"
                style={{ width: `${Math.round((c.ok / c.total) * 100)}%` }}
              />
            </div>
          </li>
        ))}
      </ul>
      {data.tasks.length > 0 ? (
        <ul className="space-y-1 border-t border-slate-200 pt-2 dark:border-slate-800">
          {data.tasks.map((task) => (
            <li key={task.key}>
              <Link
                to={task.link}
                className="flex items-center gap-2 rounded-lg px-2 py-1.5 text-sm hover:bg-slate-100 dark:hover:bg-slate-800"
              >
                <ArrowRight className="size-4 shrink-0 text-brand-600" aria-hidden />
                {t(`dashboard.health.task.${task.key}`, { count: task.count })}
              </Link>
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-sm text-emerald-700 dark:text-emerald-400">
          {t("dashboard.health.allGood")}
        </p>
      )}
    </Card>
  );
}
