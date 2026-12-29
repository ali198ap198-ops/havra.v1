// The pick list for the vans: which days it covers and what the jobs need
// together. Pure, so tests/pickList.test.ts can check it. The backend
// (refill_service.pick_list) has already shared the goods between the jobs.
import type { PickListJob } from "../shared/types";

export const PICK_RANGES: { days: number; label: string }[] = [
  { days: 1, label: "En dag" },
  { days: 3, label: "Tre dagar" },
  { days: 7, label: "En vecka" },
];

/** The working day after `day` (ISO): a Friday's is the Monday. */
export function nextWorkday(day: string): string {
  const date = new Date(`${day}T12:00:00Z`);
  do date.setUTCDate(date.getUTCDate() + 1);
  while (date.getUTCDay() === 0 || date.getUTCDay() === 6);
  return date.toISOString().slice(0, 10);
}

export type PickTotal = {
  part_id: string;
  article_number: string;
  name: string;
  unit: string;
  source_location_id: string;
  to_pick: number;
  missing: number;
  jobs: number;
};

/** What all the jobs need together, per article, the short ones first. */
export function pickTotals(jobs: PickListJob[]): PickTotal[] {
  const totals = new Map<string, PickTotal>();
  for (const line of jobs.flatMap((job) => job.lines)) {
    if (line.to_pick <= 0) continue;
    const { part_id, article_number, name, unit, source_location_id } = line;
    const total = totals.get(part_id) ?? { part_id, article_number, name, unit, source_location_id, to_pick: 0, missing: 0, jobs: 0 };
    // Quantities have three decimals: 0.1 + 0.2 stays 0.3.
    total.to_pick = Math.round((total.to_pick + line.to_pick) * 1000) / 1000;
    total.missing = Math.round((total.missing + line.missing) * 1000) / 1000;
    total.jobs += 1;
    totals.set(part_id, total);
  }
  return [...totals.values()].sort(
    (a, b) => Number(b.missing > 0) - Number(a.missing > 0) || a.article_number.localeCompare(b.article_number, "sv"),
  );
}

/** The jobs that cannot leave with everything they need. */
export function jobsShort(jobs: PickListJob[]): PickListJob[] {
  return jobs.filter((job) => job.lines.some((line) => line.missing > 0));
}
