import { SlidersHorizontal, X } from "lucide-react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";

import { useStoredState } from "../../lib/storage";
import { useAuth } from "../auth/AuthProvider";
import { useOnboarding } from "./api";
import { defaultPart } from "./logic";

/** Pruh na přehledu: nabídne nevyplněnou část dotazníku (domácí jen adminovi). */
export default function OnboardingBanner() {
  const { t } = useTranslation();
  const { isAdmin } = useAuth();
  const { data } = useOnboarding();
  const [hidden, setHidden] = useStoredState<string[]>("onboarding.hidden", []);
  const part = defaultPart(data?.status, isAdmin);
  if (!part || hidden.includes(part)) return null;
  return (
    <div className="flex flex-wrap items-center gap-3 rounded-xl border border-brand-200 bg-brand-50 p-3 text-sm dark:border-brand-700/40 dark:bg-brand-700/10">
      <SlidersHorizontal className="size-5 shrink-0 text-brand-600" aria-hidden />
      <span className="min-w-0 flex-1 font-medium">{t(`onboarding.banner.${part}`)}</span>
      <Link
        to={`/onboarding?part=${part}`}
        className="rounded-lg bg-brand-600 px-3 py-1.5 font-medium text-white hover:bg-brand-700"
      >
        {t("onboarding.banner.start")}
      </Link>
      <button
        type="button"
        aria-label={t("onboarding.banner.later")}
        title={t("onboarding.banner.later")}
        onClick={() => setHidden([...hidden, part])}
        className="rounded-lg p-1.5 text-slate-500 hover:bg-white dark:hover:bg-slate-800"
      >
        <X className="size-4" />
      </button>
    </div>
  );
}
