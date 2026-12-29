import { useEffect, useState } from "react";
import type { ApiRequest } from "../shared/types";
import type { BillingWarning } from "../shared/jobTypes";

export type BillingCheck = {
  warnings: BillingWarning[];
  // Whether the answer is for the order as it is now.
  checked: boolean;
};

const NONE: BillingWarning[] = [];

/** What may make the order's invoice wrong, checked by the backend: times
 * that cannot be right, no customer, hours without material, low margin.
 * `version` changes whenever the order may have. */
export function useBillingCheck(apiRequest: ApiRequest, path: string | null, version: unknown): BillingCheck {
  const [answer, setAnswer] = useState<{ path: string; version: unknown; warnings: BillingWarning[] } | null>(null);
  useEffect(() => {
    if (!path) return;
    let cancelled = false;
    (apiRequest(path) as Promise<{ warnings: BillingWarning[] }>).then(
      (result) => {
        if (!cancelled) setAnswer({ path, version, warnings: result.warnings });
      },
      // Not checked here: the backend checks again when it is approved.
      () => {
        if (!cancelled) setAnswer({ path, version, warnings: NONE });
      },
    );
    return () => {
      cancelled = true;
    };
  }, [apiRequest, path, version]);
  return answer && answer.path === path
    ? { warnings: answer.warnings, checked: answer.version === version }
    : { warnings: NONE, checked: false };
}
