import { useQuery } from "@tanstack/react-query";

import { get, post } from "../../api/client";
import type {
  OnboardingInfo,
  OnboardingPreview,
  OnboardingResult,
  OnboardingScope,
} from "../../api/types";
import type { Answers } from "./logic";

export const useOnboarding = () =>
  useQuery({ queryKey: ["onboarding"], queryFn: () => get<OnboardingInfo>("/onboarding") });

export const onboardingApi = {
  preview: (scope: OnboardingScope, answers: Answers) =>
    post<OnboardingPreview>("/onboarding/preview", { scope, answers }),
  apply: (scope: OnboardingScope, answers: Answers, skip: string[]) =>
    post<OnboardingResult>("/onboarding/apply", { scope, answers, skip }),
  skip: (scope: OnboardingScope) => post<void>("/onboarding/skip", { scope }),
  revert: (responseId: string) => post<void>(`/onboarding/${responseId}/revert`),
};
