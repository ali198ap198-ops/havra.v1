// The texts of Verksamhetsinsikter and Värdet av Havra. Pure, tested in
// tests/insights.test.ts.

import type { KeyFigures, WorkTask } from "../shared/types";

const MONTH_MS = 30.44 * 24 * 3600 * 1000;

/** Whether the stock history is long enough to say that a part has not
 * been used for so many months. */
export function historyReaches(historyFrom: string | null, months: number, now: Date): boolean {
  return historyFrom !== null && now.getTime() - new Date(historyFrom).getTime() >= months * MONTH_MS;
}

/** "3 h", "1,5 dygn": how long a finished job waits for its approval. */
export function waitText(hours: string | null): string {
  if (hours === null) return "–";
  const value = Number(hours);
  if (value < 1) return `${Math.round(value * 60)} min`;
  if (value < 48) return `${value.toLocaleString("sv-SE", { maximumFractionDigits: 1 })} h`;
  return `${(value / 24).toLocaleString("sv-SE", { maximumFractionDigits: 1 })} dygn`;
}

export const TASKS: Record<WorkTask, string> = {
  invoice_bases: "Fakturaunderlag som räknades ihop",
  material_checks: "Färdiga jobb som kontrollerades mot material och text",
  purchase_lines: "Rader på inköpsordrar",
  imported_rows: "Rader inlästa från fil",
};

/** The hours of the tasks, from how many minutes each used to take: the
 * user's own figure. Null until one is given. */
export function estimatedHours(done: { task: WorkTask; count: number }[], minutes: Partial<Record<WorkTask, string>>): number | null {
  let total: number | null = null;
  for (const { task, count } of done) {
    const each = Number((minutes[task] ?? "").trim().replace(",", "."));
    if (Number.isFinite(each) && each > 0) total = (total ?? 0) + (count * each) / 60;
  }
  return total;
}

export function shortageText(figures: Pick<KeyFigures, "short_parts" | "short_jobs">): string {
  if (figures.short_parts === 0) return "det planerade materialet räcker";
  const word = figures.short_parts === 1 ? "artikel" : "artiklar";
  return `${word} räcker inte till ${figures.short_jobs} planerade jobb`;
}
