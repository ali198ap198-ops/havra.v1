// The article list: which articles a filter shows, how they are sorted,
// what state each is in, and who already has a number or a barcode. Pure,
// tested in tests/partList.test.ts.
import { bestBeforeText, expiryState } from "../shared/lots.ts";
import { formatQuantity } from "../shared/quantities.ts";
import type { Part, PartAvailability } from "../shared/types";
import { available } from "./availability.ts";
import { normalizeArticleNumber } from "./partSearch.ts";

/** The filters, as they stand in the address: /lager/artiklar?visa=... */
export const PART_FILTERS = {
  alla: "Alla",
  "under-min": "Slut eller under minimum",
  utgangna: "Bäst före",
  reserverade: "Reserverade",
  rakna: "Behöver räknas",
} as const;
export type PartFilter = keyof typeof PART_FILTERS;

export function partFilter(value: string | null): PartFilter {
  return value !== null && Object.hasOwn(PART_FILTERS, value) ? (value as PartFilter) : "alla";
}

type Availability = ReadonlyMap<string, PartAvailability>;

/** Whether the filter shows the article. */
export function inFilter(part: Part, filter: PartFilter, availability: Availability, today: string): boolean {
  switch (filter) {
    case "under-min":
      return part.below_minimum || part.stock_quantity <= 0;
    case "utgangna": {
      const state = part.earliest_best_before ? expiryState(part.earliest_best_before, today) : "ok";
      return state === "expired" || state === "soon";
    }
    case "reserverade":
      return (availability.get(part.id)?.reserved ?? 0) > 0;
    case "rakna":
      return part.needs_count;
    default:
      return true;
  }
}

export type PartState = { tone: "danger" | "warn" | "ok"; text: string };

/** What to know about the article's stock, the worst first; "I lager" when
 * there is nothing. */
export function partStates(part: Part, availability: PartAvailability | undefined, today: string): PartState[] {
  const states: PartState[] = [];
  const expiry = part.earliest_best_before ? expiryState(part.earliest_best_before, today) : "ok";
  if (expiry === "expired") states.push({ tone: "danger", text: `Utgången batch (${part.earliest_best_before})` });
  if (part.stock_quantity < 0) states.push({ tone: "danger", text: "Negativt saldo" });
  else if (part.stock_quantity === 0) states.push({ tone: "danger", text: "Slut" });
  else if (part.below_minimum) {
    states.push({ tone: "warn", text: `Under minimum (${formatQuantity(part.min_level ?? 0, part.unit)})` });
  }
  if (part.stock_quantity > 0 && available(part, availability) < 0) {
    states.push({ tone: "warn", text: "Räcker inte till reservationerna" });
  }
  if (expiry === "soon" && part.earliest_best_before) {
    states.push({ tone: "warn", text: `Går snart ut, ${bestBeforeText(part.earliest_best_before, today)}` });
  }
  if (part.needs_count) states.push({ tone: "warn", text: "Behöver räknas" });
  if (part.discontinued) states.push({ tone: "warn", text: "Utgången hos leverantören" });
  return states.length > 0 ? states : [{ tone: "ok", text: "I lager" }];
}

export type SortKey = "number" | "name" | "location" | "stock" | "reserved" | "available" | "on_order" | "price";
export type Sort = { key: SortKey; descending: boolean };

/** The next sort when a heading is pressed: up, down, then as before. */
export function nextSort(sort: Sort | null, key: SortKey): Sort | null {
  if (sort?.key !== key) return { key, descending: false };
  return sort.descending ? null : { key, descending: true };
}

/** Compares two articles; the article number settles a tie. Articles
 * without a place or a price come last either way. */
export function comparePartsBy(sort: Sort, availability: Availability): (a: Part, b: Part) => number {
  const value = (part: Part): string | number | null => {
    switch (sort.key) {
      case "number":
        return part.article_number;
      case "name":
        return part.name;
      case "location":
        return part.location;
      case "stock":
        return part.stock_quantity;
      case "reserved":
        return availability.get(part.id)?.reserved ?? 0;
      case "available":
        return available(part, availability.get(part.id));
      case "on_order":
        return availability.get(part.id)?.on_order ?? 0;
      case "price":
        return part.unit_price === null ? null : Number(part.unit_price);
    }
  };
  const text = (a: string, b: string) => a.localeCompare(b, "sv", { numeric: true });
  return (a, b) => {
    const [left, right] = [value(a), value(b)];
    if (left === null || right === null) {
      if (left !== right) return left === null ? 1 : -1;
    } else {
      const order = typeof left === "string" ? text(left, String(right)) : left - Number(right);
      if (order !== 0) return sort.descending ? -order : order;
    }
    return text(a.article_number, b.article_number);
  };
}

export type Taken = { part: Part; as: "number" | "alias" | "barcode" };

/** Who already has the number or the code, so that no article is entered
 * twice. The backend has the last word. */
export function takenBy(parts: Iterable<Part>, typed: string): Taken | null {
  const key = normalizeArticleNumber(typed);
  if (!key) return null;
  for (const part of parts) {
    if (normalizeArticleNumber(part.article_number) === key) return { part, as: "number" };
    if ((part.aliases ?? []).some((alias) => normalizeArticleNumber(alias) === key)) return { part, as: "alias" };
    if ((part.barcodes ?? []).some((barcode) => normalizeArticleNumber(barcode.code) === key)) {
      return { part, as: "barcode" };
    }
  }
  return null;
}

/** "10-100 finns redan: Oljefilter." */
export function takenText(typed: string, { part, as }: Taken): string {
  const name = `${part.article_number} ${part.name}`;
  if (as === "number") return `Artikelnumret ${typed.trim()} finns redan: ${part.name}.`;
  return `${typed.trim()} är redan ${as === "alias" ? "ett alias" : "en streckkod"} för ${name}.`;
}

/** An article with the very same name, which may be the one looked for. */
export function sameName(parts: Part[], name: string): Part | null {
  const key = normalizeArticleNumber(name);
  return key ? (parts.find((part) => normalizeArticleNumber(part.name) === key) ?? null) : null;
}

/** The parts of the article card, as they stand in the address: &flik=... */
export const CARD_TABS = {
  oversikt: "Översikt",
  saldo: "Saldo och platser",
  nummer: "Nummer och koder",
  sparning: "Batcher och spårning",
  uppgifter: "Uppgifter och priser",
  historik: "Historik",
} as const;
export type CardTab = keyof typeof CARD_TABS;

/** The tab named in the address (&flik=), or the first. */
export function partCardTab(value: string | null): CardTab {
  return value !== null && Object.hasOwn(CARD_TABS, value) ? (value as CardTab) : "oversikt";
}
