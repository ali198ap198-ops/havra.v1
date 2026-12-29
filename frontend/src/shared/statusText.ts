// The Swedish words for every status and kind the backend stores, in one
// place. The tables stay next to what they describe; a value is looked up
// here, so an unknown one is never shown as the database wrote it.
// tests/statusText.test.ts reads the backend's own lists and checks that
// each of them has a word.

import { MOVEMENT_LABELS } from "./locations.ts";
import { BACKORDER_LABELS, REVIEW_LABELS, STAGE_LABELS, STATUS_LABELS } from "./jobLogic.ts";
import { RECONCILIATION_STATUS_LABELS } from "./utils.ts";
import { DECISION_LABELS, DEVIATION_STATUS_LABELS, EVENT_LABELS, SEVERITY_LABELS } from "../deviations/deviations.ts";
import { ORDER_STATUS_LABELS } from "../warehouse/purchasing.ts";
import { COUNT_REASON_LABELS, COUNT_STATUS_LABELS } from "../warehouse/stockCounts.ts";

export const STATUS_TEXTS = {
  work_order: STATUS_LABELS,
  job_stage: STAGE_LABELS,
  review: REVIEW_LABELS,
  backorder: BACKORDER_LABELS,
  purchase_order: ORDER_STATUS_LABELS,
  stock_count: COUNT_STATUS_LABELS,
  count_reason: COUNT_REASON_LABELS,
  reconciliation: RECONCILIATION_STATUS_LABELS,
  movement: MOVEMENT_LABELS,
  deviation: DEVIATION_STATUS_LABELS,
  deviation_severity: SEVERITY_LABELS,
  deviation_event: EVENT_LABELS,
  material_decision: DECISION_LABELS,
  invoice: { invoice: "Faktura", void: "Makulering", credit: "Kredit" },
} as const satisfies Record<string, Record<string, string>>;

export type StatusDomain = keyof typeof STATUS_TEXTS;

/** The word for a stored value; "Okänd status" for one the app does not
 * know, for example from a newer server. */
export function statusText(domain: StatusDomain, value: string | null | undefined): string {
  if (!value) return "–";
  return (STATUS_TEXTS[domain] as Record<string, string>)[value] ?? "Okänd status";
}
