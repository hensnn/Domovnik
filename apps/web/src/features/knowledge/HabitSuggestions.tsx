import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Lightbulb, X } from "lucide-react";
import { useTranslation } from "react-i18next";

import { get, post } from "../../api/client";
import { useApiMutation } from "../../api/hooks";
import { Button, errorMessage, useToast } from "../../components/ui";

export interface HabitSuggestion {
  id: string;
  kind: "category" | "location";
  count: number;
  from_label: string;
  to_label: string;
  title: string;
  content: string;
}

/**
 * Návrhy pravidel ze zvyků: stejnou opravu návrhu AI uživatel udělal několikrát, tak ji
 * aplikace nabídne jako trvalé pravidlo. Rozhoduje admin – pravidlo se pak dostává do promptu.
 */
export default function HabitSuggestions({ canDecide }: { canDecide: boolean }) {
  const { t } = useTranslation();
  const toast = useToast();
  const qc = useQueryClient();
  const { data } = useQuery({
    queryKey: ["knowledge", "suggestions"],
    queryFn: () => get<HabitSuggestion[]>("/knowledge/suggestions"),
  });
  const refresh = () => void qc.invalidateQueries({ queryKey: ["knowledge"] });
  const decide = useApiMutation(
    (v: { id: string; action: "accept" | "dismiss" }) =>
      post<unknown>(`/knowledge/suggestions/${v.id}/${v.action}`),
    {
      invalidate: false,
      onSuccess: (_r, v) => {
        toast(
          t(v.action === "accept" ? "knowledge.habits.accepted" : "knowledge.habits.dismissed"),
        );
        refresh();
      },
    },
  );
  if (!data?.length) return null;
  const run = (id: string, action: "accept" | "dismiss") =>
    decide.mutate({ id, action }, { onError: (e) => toast(errorMessage(e), "error") });

  return (
    <section
      aria-label={t("knowledge.habits.title")}
      className="space-y-2 rounded-xl border border-amber-200 bg-amber-50/70 p-3 dark:border-amber-900/50 dark:bg-amber-950/20"
    >
      <h2 className="flex items-center gap-2 text-sm font-semibold">
        <Lightbulb className="size-4 text-amber-600" aria-hidden /> {t("knowledge.habits.title")}
      </h2>
      <p className="text-xs text-slate-600 dark:text-slate-300">{t("knowledge.habits.hint")}</p>
      <ul className="space-y-2">
        {data.map((s) => (
          <li key={s.id} className="space-y-2 rounded-lg bg-white p-3 text-sm dark:bg-slate-900">
            <p>{s.content}</p>
            <p className="text-xs text-slate-500">
              {t("knowledge.habits.seen", { count: s.count })}
            </p>
            {canDecide && (
              <div className="flex flex-wrap gap-2">
                <Button
                  size="sm"
                  variant="primary"
                  disabled={decide.isPending}
                  onClick={() => run(s.id, "accept")}
                >
                  <Check className="size-4" /> {t("knowledge.habits.accept")}
                </Button>
                <Button size="sm" disabled={decide.isPending} onClick={() => run(s.id, "dismiss")}>
                  <X className="size-4" /> {t("knowledge.habits.dismiss")}
                </Button>
              </div>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
