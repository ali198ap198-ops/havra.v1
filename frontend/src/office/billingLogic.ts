// Pure helpers for prices and the invoice basis (backend/app/workshop/
// billing.py), tested in tests/billing.test.ts.

import type { Campaign, ChargeKind, Customer, InvoiceBasis, InvoiceBasisLine, InvoiceFacts, Job, JobCharge, JobLine, Prices } from "../shared/jobTypes";
import { formatMoney, parseChargeQuantity } from "../shared/jobLogic.ts";
import { formatQuantity } from "../shared/quantities.ts";

// The backend's limits on a price, a percentage and billed hours.
const MAX_PRICE = 99_999_999;
const MAX_HOURS = 9999;

export const RATE_SOURCE_TEXT: Record<InvoiceBasis["rate_source"], string> = {
  order: "ändrat på ordern",
  customer: "kundens timpris",
  company: "företagets timpris",
  frozen: "som fakturerat",
};

type Parsed = { value: string | null } | { problem: string };

// A number typed the Swedish way or the English way, with at most two
// decimals: "1 450,50", "1450.5", "12,5 %". Returned with two decimals as
// the API takes it, null when the field is empty.
function parseDecimal(text: string, strip: RegExp, max: number, format: string, tooBig: string): Parsed {
  const cleaned = text.replace(strip, "").replace(",", ".");
  if (cleaned === "") return { value: null };
  if (!/^\d+(\.\d{1,2})?$/.test(cleaned)) return { problem: format };
  const value = Number(cleaned);
  if (value > max) return { problem: tooBig };
  return { value: value.toFixed(2) };
}

/** A price in kronor: "1 450,50", "1450.5", "895 kr". */
export function parseMoney(text: string): Parsed {
  return parseDecimal(text, /\s|kr/gi, MAX_PRICE, "Ange ett belopp i kronor, högst två decimaler.", "Beloppet är för stort.");
}

/** A percentage 0–100: "10", "12,5 %". */
export function parsePercent(text: string): Parsed {
  return parseDecimal(text, /\s|%/g, 100, "Ange procent som ett tal, t.ex. 10 eller 12,5.", "Högst 100 %.");
}

/** Billed hours: "2", "1,75 h". */
export function parseHours(text: string): Parsed {
  return parseDecimal(text, /\s|h/gi, MAX_HOURS, "Ange timmar som ett tal, t.ex. 2 eller 1,75.", `Högst ${MAX_HOURS} timmar.`);
}

/** "10.00" -> "10 %", "12.50" -> "12,5 %". */
export function formatPercent(value: string | number): string {
  return `${Number(value).toLocaleString("sv-SE", { maximumFractionDigits: 2 })} %`;
}

/** A stored amount as the user types it: "1450.50" -> "1450,50",
 * "895.00" -> "895"; null -> "". */
export function moneyInput(value: string | null): string {
  if (value === null) return "";
  const number = Number(value);
  return (Number.isInteger(number) ? String(number) : number.toFixed(2)).replace(".", ",");
}

/** Hours or a quantity as the user types it: "1.50" -> "1,5"; null -> "". */
export function decimalInput(value: string | number | null): string {
  if (value === null) return "";
  return String(Number(value)).replace(".", ",");
}

// What the office's edit of a line sends: the body with only what changed
// (null when nothing did), or the problem in Swedish.
export type Change = { body: Record<string, string | number | null> | null } | { problem: string };

const sameAmount = (a: string | null, b: string | null) => (a === null || b === null ? a === b : Number(a) === Number(b));

/** PATCH /work-orders/{id} for the labour line: billed hours, and the
 * order's own hourly rate (empty: the customer's or the company's). */
export function laborChange(job: Pick<Job, "billed_hours" | "hourly_rate">, hoursText: string, rateText: string): Change {
  const hours = parseHours(hoursText);
  if ("problem" in hours) return { problem: hours.problem };
  if (hours.value === null) return { problem: "Ange timmarna, 0 om inget ska debiteras." };
  const rate = parseMoney(rateText);
  if ("problem" in rate) return { problem: `Timpris: ${rate.problem}` };
  const body: Record<string, string | null> = {};
  if (!sameAmount(hours.value, job.billed_hours)) body.billed_hours = hours.value;
  if (!sameAmount(rate.value, job.hourly_rate)) body.hourly_rate = rate.value;
  return { body: Object.keys(body).length ? body : null };
}

/** PATCH /work-orders/{id}/charges/{charge_id}: the quantity, and the
 * row's own price (empty: the company's price for the kind). */
export function chargeChange(
  charge: Pick<JobCharge, "kind" | "quantity" | "unit_price" | "price_adjusted">,
  quantityText: string,
  priceText: string,
): Change {
  const quantity = parseChargeQuantity(charge.kind as ChargeKind, quantityText);
  if ("problem" in quantity) return { problem: quantity.problem };
  const price = parseMoney(priceText);
  if ("problem" in price) return { problem: `Pris: ${price.problem}` };
  const own = charge.price_adjusted ? charge.unit_price : null;
  const body: Record<string, string | number | null> = {};
  if (quantity.quantity !== Number(charge.quantity)) body.quantity = quantity.quantity;
  if (!sameAmount(price.value, own)) body.unit_price = price.value;
  return { body: Object.keys(body).length ? body : null };
}

/** PUT /work-orders/{id}/parts/{part_id}/price: the part's price on this
 * order (empty: the part's list price). */
export function partPriceChange(line: Pick<JobLine, "unit_price" | "price_adjusted">, priceText: string): Change {
  const price = parseMoney(priceText);
  if ("problem" in price) return { problem: `Pris: ${price.problem}` };
  const own = line.price_adjusted ? line.unit_price : null;
  return { body: sameAmount(price.value, own) ? null : { unit_price: price.value } };
}

/** One row of the basis: "Arbete 1,25 h à 895 kr = 1 118,75 kr". */
export function lineText(line: InvoiceBasisLine): string {
  const name = line.article_number ? `${line.description} (${line.article_number})` : line.description;
  const quantity = formatQuantity(line.quantity, line.unit);
  if (line.unit_price === null || line.amount === null) return `${name} ${quantity} – pris saknas`;
  const off = Number(line.discount_amount ?? 0);
  const discount =
    Number(line.discount_percent) > 0
      ? `, rabatt ${formatPercent(line.discount_percent)}${off ? ` (${formatMoney(-off)})` : ""}`
      : "";
  return `${name} ${quantity} à ${formatMoney(line.unit_price)}${discount} = ${formatMoney(line.amount)}`;
}

// The categories of the basis, in the order they are shown: the work,
// work bought from a supplier,
// travel (restid, framkörning, mil) and material (the parts used).
export type BasisCategory = "labor" | "external" | "travel" | "material";

export const BASIS_CATEGORY_TEXT: Record<BasisCategory, string> = {
  labor: "Arbete",
  external: "Legoarbete",
  travel: "Resor",
  material: "Material",
};

const CATEGORY_ORDER: BasisCategory[] = ["labor", "external", "travel", "material"];

/** The category a row of the basis belongs to. */
export function basisCategory(line: Pick<InvoiceBasisLine, "kind">): BasisCategory {
  if (line.kind === "labor") return "labor";
  if (line.kind === "part") return "material";
  if (line.kind === "external") return "external";
  return "travel";
}

export type BasisGroup = {
  category: BasisCategory;
  title: string;
  lines: InvoiceBasisLine[];
  // The priced rows' amounts, rounded to öre; rows without a price are
  // left out, as in the total.
  subtotal: string;
  unpriced: number;
};

/** The rows grouped by category, in a fixed order; empty categories are
 * left out. The rows keep their order within a category. */
export function basisGroups(lines: InvoiceBasisLine[]): BasisGroup[] {
  return CATEGORY_ORDER.flatMap((category) => {
    const rows = lines.filter((line) => basisCategory(line) === category);
    if (rows.length === 0) return [];
    // Summed in öre so that 0.1 + 0.2 stays 0.30.
    const ore = rows.reduce((sum, line) => (line.amount === null ? sum : sum + Math.round(Number(line.amount) * 100)), 0);
    return [{
      category,
      title: BASIS_CATEGORY_TEXT[category],
      lines: rows,
      subtotal: (ore / 100).toFixed(2),
      unpriced: rows.filter((line) => line.amount === null).length,
    }];
  });
}

/** The customer, machine and text the basis is for: as invoiced once it
 * is frozen, else as they are now. */
export function billingParty(
  basis: Pick<InvoiceBasis, "billed_to">,
  customer: Pick<Customer, "name" | "org_number" | "terms"> | null,
  machine: { machine_number: string; model: string; registration_number: string | null } | null,
  workText: string | null,
): { customer: Pick<Customer, "name" | "org_number" | "terms"> | null; machine: string; workText: string | null } {
  const billed = basis.billed_to;
  if (billed) {
    return {
      customer: billed.customer_name
        ? { name: billed.customer_name, org_number: billed.customer_org_number, terms: billed.customer_terms }
        : null,
      machine: billed.machine ?? "–",
      workText: billed.work_text,
    };
  }
  const described = machine
    ? `${machine.machine_number} ${machine.model}${machine.registration_number ? `, ${machine.registration_number}` : ""}`
    : "–";
  return { customer, machine: described, workText };
}

/** When and by whom: "2026-12-14 av Patrik", "2026-12-12 – 2026-12-14
 * av Patrik och Sara"; null when nothing is known. */
export function workDoneText(facts: Pick<InvoiceFacts, "work_from" | "work_to" | "technicians">): string | null {
  const days = facts.work_from
    ? facts.work_to && facts.work_to !== facts.work_from ? `${facts.work_from} – ${facts.work_to}` : facts.work_from
    : null;
  const names = facts.technicians;
  const who = names.length > 1 ? `${names.slice(0, -1).join(", ")} och ${names[names.length - 1]}` : names[0];
  if (days && who) return `${days} av ${who}`;
  return days ?? (who ? `av ${who}` : null);
}

/** The invoice basis as text, to paste into the invoicing system. */
export function basisText(input: {
  orderNumber: string;
  customer: Pick<Customer, "name" | "org_number" | "terms"> | null;
  machine: string;
  workText: string | null;
  basis: InvoiceBasis;
  facts?: InvoiceFacts | null;
}): string {
  const { basis, customer, facts } = input;
  const done = facts ? workDoneText(facts) : null;
  return [
    `Arbetsorder ${input.orderNumber}`,
    `Kund: ${customer?.name ?? "–"}${customer?.org_number ? ` (${customer.org_number})` : ""}`
      + (facts?.customer_number ? `, kundnr ${facts.customer_number}` : ""),
    ...(facts?.customer_reference?.trim() ? [`Er referens: ${facts.customer_reference.trim()}`] : []),
    ...(customer?.terms ? [`Villkor: ${customer.terms}`] : []),
    `Maskin: ${input.machine}`,
    ...(facts?.order_text?.trim() ? [`Beställning: ${facts.order_text.trim()}`] : []),
    ...(done ? [`Utfört: ${done}`] : []),
    `Utfört arbete: ${input.workText?.trim() || "–"}`,
    // The work is one row and needs no heading; travel and material get
    // theirs with the subtotal, their rows indented under it.
    ...basisGroups(basis.lines).flatMap((group) =>
      group.category === "labor"
        ? group.lines.map(lineText)
        : [`${group.title}: ${formatMoney(group.subtotal)}`, ...group.lines.map((line) => `  ${lineText(line)}`)],
    ),
    ...(Number(basis.discount_amount ?? 0) !== 0
      ? [`Summa till ordinarie pris: ${formatMoney(basis.gross_amount)}`, `Rabatt: ${formatMoney(-Number(basis.discount_amount))}`]
      : []),
    `Summa exkl. moms: ${formatMoney(basis.net_amount)}`,
    `Moms ${formatPercent(basis.vat_percent)}: ${formatMoney(basis.vat_amount)}`,
    `Att betala: ${formatMoney(basis.total_amount)}`,
  ].join("\n");
}

export type PricesForm = Record<"hourly_rate" | "travel_rate" | "callout_fee" | "mileage_rate" | "vat_percent", string>;

export function pricesForm(prices: Prices): PricesForm {
  return {
    hourly_rate: moneyInput(prices.hourly_rate),
    travel_rate: moneyInput(prices.travel_rate),
    callout_fee: moneyInput(prices.callout_fee),
    mileage_rate: moneyInput(prices.mileage_rate),
    vat_percent: moneyInput(prices.vat_percent),
  };
}

const PRICE_LABELS: Record<keyof PricesForm, string> = {
  hourly_rate: "Timpris",
  travel_rate: "Restid",
  callout_fee: "Framkörning",
  mileage_rate: "Milersättning",
  vat_percent: "Moms",
};

/** The body for PUT /workshop/prices, or the problem. The hourly rate and
 * VAT are required; the others may be empty. */
export function pricesPayload(form: PricesForm): { body: Record<string, string | null> } | { problem: string } {
  const body: Record<string, string | null> = {};
  for (const field of Object.keys(PRICE_LABELS) as (keyof PricesForm)[]) {
    const parsed = field === "vat_percent" ? parsePercent(form[field]) : parseMoney(form[field]);
    if ("problem" in parsed) return { problem: `${PRICE_LABELS[field]}: ${parsed.problem}` };
    if (parsed.value === null && (field === "hourly_rate" || field === "vat_percent")) {
      return { problem: `${PRICE_LABELS[field]} måste anges.` };
    }
    body[field] = parsed.value;
  }
  return { body };
}

// How the company charges, besides the prices: the service van's radius,
// the markup, free support calls and the clock.
export type RulesForm = { callout_radius_km: string; parts_markup_percent: string; free_support_minutes: string; auto_start_clock: boolean };

export function rulesForm(prices: Prices): RulesForm {
  return {
    callout_radius_km: decimalInput(prices.callout_radius_km ?? "50"),
    parts_markup_percent: moneyInput(prices.parts_markup_percent ?? null),
    free_support_minutes: String(prices.free_support_minutes ?? 10),
    auto_start_clock: prices.auto_start_clock ?? true,
  };
}

const MAX_RADIUS_KM = 2500;
const MAX_FREE_MINUTES = 240;

/** Kilometres one way: "42" or "42,5"; null when empty. */
export function parseKm(text: string): { value: string | null } | { problem: string } {
  const cleaned = text.replace(/\s|km/gi, "").replace(",", ".");
  if (cleaned === "") return { value: null };
  if (!/^\d+(\.\d)?$/.test(cleaned)) return { problem: "Ange kilometer med högst en decimal." };
  if (Number(cleaned) > MAX_RADIUS_KM) return { problem: `Högst ${MAX_RADIUS_KM} km.` };
  return { value: cleaned };
}

/** The rules' part of PUT /workshop/company's prices, or the problem. */
export function rulesPayload(form: RulesForm): { body: Record<string, string | number | boolean | null> } | { problem: string } {
  const radius = parseKm(form.callout_radius_km);
  if ("problem" in radius) return { problem: `Fast avgift inom: ${radius.problem}` };
  if (radius.value === null) return { problem: "Fast avgift inom: ange antal km, 0 om det alltid är milersättning." };
  const markup = parseDecimal(form.parts_markup_percent, /\s|%/g, 1000, "Ange procent som ett tal, t.ex. 25.", "Högst 1000 %.");
  if ("problem" in markup) return { problem: `Påslag: ${markup.problem}` };
  const minutes = form.free_support_minutes.trim();
  if (!/^\d{1,3}$/.test(minutes) || Number(minutes) > MAX_FREE_MINUTES) {
    return { problem: `Gratis samtal: ange hela minuter, högst ${MAX_FREE_MINUTES}.` };
  }
  return {
    body: {
      callout_radius_km: radius.value,
      parts_markup_percent: markup.value,
      free_support_minutes: Number(minutes),
      auto_start_clock: form.auto_start_clock,
    },
  };
}

/** What the customer pays for a supplier's work: the cost with the markup. */
export function withMarkup(cost: string, percent: string | null | undefined): string {
  return (Math.round(Number(cost) * (100 + Number(percent ?? 0))) / 100).toFixed(2);
}

/** "10 % rabatt på arbete och artiklar"; empty without a discount. */
export function discountText(basis: Pick<InvoiceBasis, "parts_discount_percent" | "labor_discount_percent">): string {
  const parts = Number(basis.parts_discount_percent);
  const labor = Number(basis.labor_discount_percent ?? 0);
  if (parts > 0 && parts === labor) return `${formatPercent(parts)} rabatt på arbete och artiklar`;
  return [labor > 0 && `${formatPercent(labor)} rabatt på arbete`, parts > 0 && `${formatPercent(parts)} rabatt på artiklar`]
    .filter(Boolean)
    .join(" · ");
}

/** Whose discount a row has: the campaign's name, or the customer's own. */
export function discountTitle(line: Pick<InvoiceBasisLine, "discount_source">, campaign: Pick<Campaign, "name"> | null): string {
  if (line.discount_source === "campaign") return campaign?.name ?? "Kampanj";
  return line.discount_source === "customer" ? "Kundens rabatt" : "Rabatt";
}

/** "ordinarie 3 580 kr, rabatt 10 % (−358 kr)"; the amount after it is in
 * the row's own column. */
export function rowDiscountText(
  line: Pick<InvoiceBasisLine, "gross_amount" | "discount_percent" | "discount_amount" | "amount">,
): string {
  if (line.gross_amount == null || line.discount_amount == null) return `rabatt ${formatPercent(line.discount_percent)}`;
  return `ordinarie ${formatMoney(line.gross_amount)}, rabatt ${formatPercent(line.discount_percent)} (${formatMoney(-Number(line.discount_amount))})`;
}

/** What the campaign on an order does: which rows it is on, what they cost
 * without it, and what it takes off. Rows where the customer's own discount
 * is larger keep that one, and are named apart. */
export function campaignEffect(basis: Pick<InvoiceBasis, "lines">): {
  on: string;
  gross: number;
  off: number;
  net: number;
  kept: string | null;
} {
  const rows = basis.lines.filter((line) => line.discount_source === "campaign");
  const sum = (field: "gross_amount" | "discount_amount" | "amount") =>
    rows.reduce((total, line) => total + Math.round(Number(line[field] ?? 0) * 100), 0) / 100;
  const parts = rows.filter((line) => line.kind === "part").length;
  const on = [
    rows.some((line) => line.kind === "labor") && "arbetet",
    parts > 0 && (parts === 1 ? "1 artikelrad" : `${parts} artikelrader`),
  ].filter(Boolean).join(" och ");
  const own = basis.lines.filter((line) => line.discount_source === "customer");
  return {
    on,
    gross: sum("gross_amount"),
    off: sum("discount_amount"),
    net: sum("amount"),
    kept: own.length > 0
      ? `Artiklarna behåller kundens egen rabatt ${formatPercent(own[0]!.discount_percent)}, som är större. Rabatterna läggs aldrig ihop.`
      : null,
  };
}
