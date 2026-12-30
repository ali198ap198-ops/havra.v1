// Purchasing helpers: suggestions per supplier, the order as text for an
// e-mail, and what is still to come. Pure, tested in tests/purchasing.test.ts.

import { formatQuantity } from "../shared/quantities.ts";
import type { Part, PurchaseOrder, PurchaseOrderStatus, PurchaseSuggestion, Supplier } from "../shared/types";

export const ORDER_STATUS_LABELS: Record<PurchaseOrderStatus, string> = {
  draft: "Utkast",
  ordered: "Beställd",
  received: "Mottagen",
  cancelled: "Makulerad",
};

// The status pill's colour class (design/components.css).
export const ORDER_STATUS_PILL: Record<PurchaseOrderStatus, string> = {
  draft: "info",
  ordered: "warning",
  received: "success",
  cancelled: "",
};

export type SuggestionGroup = {
  // null: parts without a supplier.
  supplierId: string | null;
  supplierName: string | null;
  suggestions: PurchaseSuggestion[];
};

/** Suggestions per supplier, by name; parts without a supplier last. */
export function groupSuggestions(suggestions: PurchaseSuggestion[]): SuggestionGroup[] {
  const groups = new Map<string | null, SuggestionGroup>();
  for (const suggestion of suggestions) {
    const key = suggestion.supplier_id;
    let group = groups.get(key);
    if (!group) {
      group = { supplierId: key, supplierName: suggestion.supplier_name, suggestions: [] };
      groups.set(key, group);
    }
    group.suggestions.push(suggestion);
  }
  return [...groups.values()].sort((a, b) => {
    if (a.supplierId === null) return 1;
    if (b.supplierId === null) return -1;
    return (a.supplierName ?? "").localeCompare(b.supplierName ?? "", "sv");
  });
}

const day = (iso: string) =>
  new Date(`${iso.slice(0, 10)}T12:00:00`).toLocaleDateString("sv-SE", { day: "numeric", month: "short" });

/** Why the app proposes to order a part and by when, one sentence each.
 * The pace and the dates are forecasts and say so. */
export function suggestionWhy(item: PurchaseSuggestion): string[] {
  const lines: string[] = [];
  const amount = (quantity: number) => formatQuantity(quantity, item.unit);
  if (item.reasons.includes("orders_wait")) {
    const jobs = item.jobs.map(
      (job) => `${job.order_number} (${amount(job.quantity)}${job.planned_date ? `, planerad ${day(job.planned_date)}` : ""})`,
    );
    lines.push(jobs.length ? `Behövs till order ${jobs.join(", ")}.` : "En arbetsorder väntar på delen.");
  }
  if (item.reasons.includes("reserved")) lines.push("Reservationerna är större än det som finns i lagret.");
  if (item.reasons.includes("below_minimum")) lines.push("Under miniminivån.");
  if (item.per_week !== null && item.out_on) {
    const season = item.season_factor !== null && Number(item.season_factor) !== 1
      ? ` Takten är justerad efter samma veckor förra året (gånger ${String(item.season_factor).replace(".", ",")}).`
      : "";
    const empty = item.stock <= 0 ? "" : ` och räcker till ungefär ${day(item.out_on)}`;
    lines.push(`Går åt cirka ${amount(Number(item.per_week))} i veckan${empty}.${season}`);
  }
  if (item.expected_on) lines.push(`Det som redan är beställt väntas ${day(item.expected_on)}.`);
  if (item.delivery_on) lines.push(`Beställt i dag är det här omkring ${day(item.delivery_on)}.`);
  if (item.min_order_quantity !== null) lines.push(`Leverantören säljer minst ${amount(item.min_order_quantity)}.`);
  // Short months end with a full stop of their own: "31 dec.".
  return lines.map((line) => line.replaceAll("..", "."));
}

/** The registered purchase prices of the chosen lines together; how many
 * lack a price is told beside it. */
export function orderCost(lines: { quantity: number | null; price: string | null }[]): { total: number; missing: number } {
  let total = 0;
  let missing = 0;
  for (const line of lines) {
    if (line.price === null) missing += 1;
    else total += Math.round((line.quantity ?? 0) * Number(line.price) * 100) / 100;
  }
  return { total: Math.round(total * 100) / 100, missing };
}

/** What is still to come on an order line (never below zero). */
export function remaining(line: { quantity: number; received_quantity: number }): number {
  return Math.max(0, Math.round((line.quantity - line.received_quantity) * 1000) / 1000);
}

/** How much of an order has come in, as "1 av 3 rader". A draft only has
 * its number of lines. */
export function receivedText(order: Pick<PurchaseOrder, "status" | "lines">): string {
  const total = order.lines.length;
  const word = total === 1 ? "rad" : "rader";
  if (order.status === "draft" || order.status === "cancelled") return `${total} ${word}`;
  return `${order.lines.filter((line) => remaining(line) === 0).length} av ${total} ${word}`;
}

/** The share of an order that has come in, 0 to 1, each line weighing the same. */
export function receivedShare(order: Pick<PurchaseOrder, "lines">): number {
  if (order.lines.length === 0) return 0;
  const share = order.lines.reduce((sum, line) => sum + (line.quantity > 0 ? 1 - remaining(line) / line.quantity : 1), 0);
  return share / order.lines.length;
}

/** Whether every line has come in. */
export function fullyReceived(order: PurchaseOrder): boolean {
  return order.lines.every((line) => remaining(line) === 0);
}

/** The order as plain text, for an e-mail or to paste into the supplier's
 * web shop. Uses the supplier's article number where there is one. */
export function orderText(order: PurchaseOrder, supplier: Supplier | undefined, partsById: Map<string, Part>): string {
  const rows = order.lines.map((line) => {
    const part = partsById.get(line.part_id);
    const number = part?.supplier_article_number || part?.article_number || "";
    const ours = part && part.supplier_article_number ? ` (vårt nr ${part.article_number})` : "";
    const quantity = formatQuantity(line.quantity, part?.unit ?? "st");
    return `${quantity}  ${number}  ${part?.name ?? ""}${ours}`.trim();
  });
  return [
    `Beställning ${order.number}`,
    supplier?.customer_number ? `Kundnummer: ${supplier.customer_number}` : null,
    order.expected_date ? `Önskat leveransdatum: ${order.expected_date}` : null,
    "",
    ...rows,
    order.note ? `\n${order.note}` : null,
    "",
    "Ange gärna beställningsnumret på följesedeln.",
  ]
    .filter((row) => row !== null)
    .join("\n");
}

/** A mailto: link with the order, or null without an e-mail address. */
export function orderMailto(order: PurchaseOrder, supplier: Supplier | undefined, partsById: Map<string, Part>): string | null {
  if (!supplier?.email) return null;
  const subject = `Beställning ${order.number}`;
  return `mailto:${encodeURIComponent(supplier.email)}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(
    orderText(order, supplier, partsById),
  )}`;
}
