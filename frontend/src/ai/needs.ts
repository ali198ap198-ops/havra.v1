// What the coming jobs need (backend/app/services/assistant/foresee.py),
// and the assistant's suggestions. Pure, so tests/needs.test.ts can check it.

import { formatQuantity, roundQuantity } from "../shared/quantities.ts";
import { plannedDayText } from "../shared/jobLogic.ts";

export type NeedLine = {
  work_order_id: string;
  order_number: string;
  planned_date: string | null;
  person: string | null;
  quantity: number;
  // planned: reserved by the office. expected: earlier jobs used it.
  kind: "planned" | "expected";
  reason: string | null;
};

export type PartNeed = { part_id: string; reserved: number; expected: number; missing: number; lines: NeedLine[] };

// The page a suggestion belongs on.
export type SuggestionArea = "field" | "office" | "warehouse";

export type Suggestion = {
  area: SuggestionArea;
  key: string;
  title: string;
  detail: string;
  label: string;
  route: string | null;
};

/** What other jobs than `exceptJobId` need of the part. */
export function neededByOthers(need: PartNeed | undefined, exceptJobId?: string): NeedLine[] {
  return (need?.lines ?? []).filter((line) => line.work_order_id !== exceptJobId);
}

/** "3 st till order 1002 (Patrik, imorgon)". */
export function needLineText(line: NeedLine, unit: string, today: string): string {
  const day = line.planned_date ? plannedDayText(line.planned_date, today).toLowerCase() : null;
  const who = [line.person, day].filter(Boolean).join(", ");
  return `${formatQuantity(line.quantity, unit)} till order ${line.order_number}${who ? ` (${who})` : ""}`;
}

/** "Behövs: 3 m till order 1002 (Patrik, imorgon)"; "" when no other job
 * needs the part. */
export function neededText(part: { unit: string }, need: PartNeed | undefined, today: string, exceptJobId?: string): string {
  const others = neededByOthers(need, exceptJobId);
  const first = others[0];
  if (!first) return "";
  const more = others.length > 1 ? ` och ${others.length - 1} jobb till` : "";
  return `${first.kind === "planned" ? "Reserverat" : "Behövs troligen"}: ${needLineText(first, part.unit, today)}${more}`;
}

/** Said when taking `taking` leaves less than the other jobs need; "" when
 * there is enough for everyone. */
export function takingWarning(
  part: { stock_quantity: number; unit: string },
  need: PartNeed | undefined,
  taking: number,
  today: string,
  exceptJobId?: string,
): string {
  const others = neededByOthers(need, exceptJobId);
  const wanted = others.reduce((sum, line) => sum + line.quantity, 0);
  if (others.length === 0 || roundQuantity(part.stock_quantity - taking - wanted) >= 0) return "";
  const listed = others.slice(0, 2).map((line) => needLineText(line, part.unit, today)).join(" och ");
  const more = others.length > 2 ? ` och ${others.length - 2} jobb till` : "";
  const sure = others.some((line) => line.kind === "planned");
  return `Tänk på: ${sure ? "det behövs" : "det behövs troligen"} ${listed}${more}.`;
}

/** The suggestions for a page, without those put away today. */
export function suggestionsFor(all: Suggestion[] | undefined, area: SuggestionArea | null, hidden: ReadonlySet<string>): Suggestion[] {
  return (all ?? []).filter((each) => (area === null || each.area === area) && !hidden.has(each.key));
}

const HIDDEN_KEY = "faltkoll.suggestions.hidden";
type Store = Pick<Storage, "getItem" | "setItem"> | undefined;

/** The suggestions put away on this device today. */
export function readHidden(store: Store, today: string): Set<string> {
  try {
    const saved = JSON.parse(store?.getItem(HIDDEN_KEY) ?? "null") as { day?: string; keys?: string[] } | null;
    return new Set(saved?.day === today && Array.isArray(saved.keys) ? saved.keys : []);
  } catch {
    return new Set();
  }
}

/** Puts one away until tomorrow: it comes back if it still holds then. */
export function hideSuggestion(store: Store, today: string, key: string): Set<string> {
  const keys = readHidden(store, today).add(key);
  try {
    store?.setItem(HIDDEN_KEY, JSON.stringify({ day: today, keys: [...keys] }));
  } catch {
    // A full or blocked storage: put away until the page is left.
  }
  return keys;
}
