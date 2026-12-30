// What the overview of the warehouse says: the key figures, what needs
// doing first, the latest events, and where a scanned code leads. Pure, so
// tests/overview.test.ts can check it.
import { locationPath, partPath, partSearchPath, warehousePath } from "../app/navigation.ts";
import { parseGs1, partForGs1 } from "../shared/gs1.ts";
import { isActive, locationLabel } from "../shared/locations.ts";
import { expiryState } from "../shared/lots.ts";
import { formatQuantity, roundQuantity } from "../shared/quantities.ts";
import type {
  Chemical,
  ChemicalAttention,
  Part,
  PurchaseOrder,
  Reconciliation,
  StockCountSummary,
  StockLocation,
  StockLot,
  StockMovement,
  StockReceipt,
  WorkOrder,
} from "../shared/types";
import { ATTENTION } from "./chemicals.ts";
import { partForEnter, searchParts, type PartSearchIndex } from "./partSearch.ts";
import { scanKey } from "./stockCounts.ts";

function newestFirst<T extends { created_at: string }>(items: T[]): T[] {
  // Compare as times: the API's ISO strings may differ in precision.
  return [...items].sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at));
}

/**
 * Parts that need ordering: below their minimum level, or out of stock
 * (zero or less) when they have no minimum. Furthest below the minimum
 * first, then by article number.
 */
export function lowStockParts(parts: Part[]): Part[] {
  const shortage = (part: Part) => part.stock_quantity - (part.min_level ?? 0);
  return parts
    .filter((part) => part.below_minimum || part.stock_quantity <= 0)
    .sort(
      (a, b) =>
        shortage(a) - shortage(b) ||
        a.article_number.localeCompare(b.article_number, "sv"),
    );
}

export function pendingReconciliations(reconciliations: Reconciliation[]): Reconciliation[] {
  return newestFirst(reconciliations.filter((item) => item.status === "pending"));
}

/** The stock at purchase price, as the stock value report adds it up
 * (backend/app/workshop/reports.py): each balance is rounded to öre. Parts
 * in stock without a purchase price are counted, not guessed. */
export function stockValue(parts: Part[]): { value: number; withoutPrice: number } {
  let ore = 0;
  let withoutPrice = 0;
  for (const part of parts) {
    const held = part.stock_balances.filter((balance) => balance.quantity !== 0);
    if (held.length === 0) continue;
    if (part.purchase_price === null) {
      withoutPrice += 1;
      continue;
    }
    for (const balance of held) ore += Math.round(roundQuantity(balance.quantity * Number(part.purchase_price)) * 100);
  }
  return { value: ore / 100, withoutPrice };
}

// ----- What needs doing -----

export type AttentionItem = { id: string; name: string; note: string; path: string };
export type Attention = {
  key: "expired" | "negative" | "review" | "recount" | "chemicals" | "low" | "late" | "expiring";
  // danger: wrong or unusable stock. warning: someone waits, or it runs out.
  tone: "danger" | "warning" | "info";
  title: string;
  // What to do about it.
  detail: string;
  action: string;
  path: string;
  items: AttentionItem[];
};

type AttentionInput = {
  parts: Part[];
  locationsById: Map<string, StockLocation>;
  expiringLots: StockLot[];
  reconciliations: Reconciliation[];
  stockCounts: StockCountSummary[];
  purchaseOrders: PurchaseOrder[];
  chemicals?: Chemical[];
  today: string;
};

const many = (count: number, one: string, more: string) => `${count} ${count === 1 ? one : more}`;

/** What needs doing in the warehouse, the greatest risk first: stock that
 * must not be used, balances that cannot be right, differences someone
 * must decide on, then what runs out or is late. One row per kind. */
// Batches that go out have a row of their own.
const SHEET_REMINDERS: ChemicalAttention[] = ["no_sheet", "not_read", "review_due", "review_soon"];

export function attention(input: AttentionInput): Attention[] {
  const { parts, locationsById, expiringLots, reconciliations, stockCounts, purchaseOrders, chemicals, today } = input;
  const partsById = new Map(parts.map((part) => [part.id, part]));
  const rows: Attention[] = [];
  const add = (row: Attention) => {
    if (row.items.length > 0) rows.push(row);
  };
  const place = (id: string) => {
    const location = locationsById.get(id);
    return location ? locationLabel(location) : "okänd plats";
  };
  const lots = (state: "expired" | "soon") =>
    expiringLots
      .filter((lot) => expiryState(lot.best_before, today) === state)
      .map((lot) => ({
        id: lot.id,
        name: `${lot.article_number} ${lot.part_name}`,
        note: `${lot.number}, ${state === "expired" ? "utgången" : "bäst före"} ${lot.best_before}, ${formatQuantity(lot.quantity, partsById.get(lot.part_id)?.unit)}`,
        path: partPath(lot.part_id),
      }));

  const expired = lots("expired");
  add({
    key: "expired",
    tone: "danger",
    title: many(expired.length, "utgången batch i lager", "utgångna batcher i lager"),
    detail: "Ta bort från hyllan och kassera. Uttag väljer dem inte automatiskt.",
    action: "Visa artiklar",
    path: `${warehousePath("parts")}?visa=utgangna`,
    items: expired,
  });

  const negative: AttentionItem[] = [];
  const recount: AttentionItem[] = [];
  for (const part of parts) {
    for (const balance of part.stock_balances) {
      const item = {
        id: `${part.id}-${balance.location_id}`,
        name: `${part.article_number} ${part.name}`,
        note: `${place(balance.location_id)}: ${formatQuantity(balance.quantity, part.unit)}`,
        path: partPath(part.id),
      };
      if (balance.quantity < 0) negative.push(item);
      else if (balance.needs_count) recount.push(item);
    }
  }
  add({
    key: "negative",
    tone: "danger",
    title: many(negative.length, "negativt saldo", "negativa saldon"),
    detail: "Mer har tagits ut än vad som fanns enligt systemet. Räkna på plats.",
    action: "Räkna flaggade",
    path: `${warehousePath("stock-counts")}?starta=flagged`,
    items: negative,
  });

  const review: AttentionItem[] = [
    ...stockCounts
      .filter((count) => count.status === "review")
      .map((count) => ({
        id: count.id,
        name: count.name,
        note: `inventering, ${count.counted_count} av ${count.line_count} rader räknade`,
        path: countPath(count.id),
      })),
    ...pendingReconciliations(reconciliations).map((item) => {
      const part = partsById.get(item.part_id);
      return {
        id: item.id,
        name: part ? `${part.article_number} ${part.name}` : "Okänd artikel",
        note: `avstämning, ${formatQuantity(item.expected_quantity, part?.unit)} enligt systemet, ${formatQuantity(item.actual_quantity, part?.unit)} räknat`,
        path: warehousePath("reconciliations"),
      };
    }),
  ];
  add({
    key: "review",
    tone: "warning",
    title: many(review.length, "avvikelse väntar på granskning", "avvikelser väntar på granskning"),
    detail: "Saldot ändras först när en administratör eller verkmästare har godkänt.",
    action: "Granska",
    path: review.length === 1 ? review[0]!.path : warehousePath(review.some((item) => item.path.startsWith(warehousePath("stock-counts"))) ? "stock-counts" : "reconciliations"),
    items: review,
  });

  add({
    key: "recount",
    tone: "warning",
    title: many(recount.length, "saldo behöver räknas om", "saldon behöver räknas om"),
    detail: "Ett uttag gjordes när saldot inte räckte, så siffran är osäker.",
    action: "Räkna flaggade",
    path: `${warehousePath("stock-counts")}?starta=flagged`,
    items: recount,
  });

  const sheets = (chemicals ?? []).filter((each) => each.attention.some((code) => SHEET_REMINDERS.includes(code)));
  add({
    key: "chemicals",
    tone: "warning",
    title: many(sheets.length, "kemikalie behöver sitt säkerhetsdatablad", "kemikalier behöver sina säkerhetsdatablad"),
    detail: "Bladet saknas, är inte läst eller ska granskas.",
    action: "Till kemikalier",
    path: warehousePath("chemicals"),
    items: sheets.map((each) => ({
      id: each.id,
      name: `${each.article_number} ${each.name}`,
      note: each.attention
        .filter((code) => SHEET_REMINDERS.includes(code))
        .map((code) => ATTENTION[code].text.toLowerCase())
        .join(", "),
      path: `${warehousePath("chemicals")}?kemikalie=${each.id}`,
    })),
  });

  const low = lowStockParts(parts);
  add({
    key: "low",
    tone: "warning",
    title: many(low.length, "artikel är slut eller under miniminivå", "artiklar är slut eller under miniminivå"),
    detail: "Beställ innan ett jobb blir stående.",
    action: "Till inköp",
    path: warehousePath("purchasing"),
    items: low.map((part) => ({
      id: part.id,
      name: `${part.article_number} ${part.name}`,
      note: `${formatQuantity(part.stock_quantity, part.unit)} i lager${part.min_level === null ? "" : `, minst ${formatQuantity(part.min_level, part.unit)}`}`,
      path: partPath(part.id),
    })),
  });

  const late = purchaseOrders.filter(
    (order) => order.status === "ordered" && order.expected_date !== null && order.expected_date < today,
  );
  add({
    key: "late",
    tone: "warning",
    title: many(late.length, "leverans är försenad", "leveranser är försenade"),
    detail: "Kontakta leverantören, eller ändra det väntade datumet.",
    action: "Till inköp",
    path: warehousePath("purchasing"),
    items: late.map((order) => ({
      id: order.id,
      name: `Beställning ${order.number}`,
      note: `väntades ${order.expected_date}`,
      path: warehousePath("purchasing"),
    })),
  });

  const expiring = lots("soon");
  add({
    key: "expiring",
    tone: "info",
    title: many(expiring.length, "batch går snart ut", "batcher går snart ut"),
    detail: "Använd de här först. Uttag väljer den batch som går ut först.",
    action: "Visa artiklar",
    path: `${warehousePath("parts")}?visa=utgangna`,
    items: expiring,
  });
  return rows;
}

/** The address of one count. */
export function countPath(countId: string): string {
  return `${warehousePath("stock-counts")}?inventering=${encodeURIComponent(countId)}`;
}

// ----- The latest events -----

export type StockEvent = {
  id: string;
  at: string;
  userId: string | null;
  // in: more on the shelf. out: less. move: between places. count: set by
  // a count, up or down.
  tone: "in" | "out" | "move" | "count";
  label: string;
  // The part, when the event is about one.
  partId: string | null;
  what: string;
  quantity: string;
  place: string;
  reference: string;
};

type EventInput = {
  movements: StockMovement[];
  partsById: Map<string, Part>;
  locationsById: Map<string, StockLocation>;
  workOrders: Pick<WorkOrder, "id" | "order_number">[];
  receipts: Pick<StockReceipt, "id" | "reference">[];
  stockCounts: Pick<StockCountSummary, "id" | "name">[];
};

const EVENT_LABELS: Record<StockMovement["kind"], { label: string; tone: StockEvent["tone"] }> = {
  opening_balance: { label: "Ingående saldo", tone: "in" },
  opening_reversal: { label: "Ingående saldo ångrat", tone: "out" },
  receipt: { label: "Inleverans", tone: "in" },
  withdrawal: { label: "Uttag", tone: "out" },
  return: { label: "Retur", tone: "in" },
  transfer_in: { label: "Flytt", tone: "move" },
  transfer_out: { label: "Flytt", tone: "move" },
  count_adjustment: { label: "Avstämning", tone: "count" },
  tracking_change: { label: "Spårning ändrad", tone: "count" },
  stock_count: { label: "Inventering", tone: "count" },
};

// The rows of the ledger that were one thing to the person who did it: a
// transfer is two rows, a withdrawal one per batch, a count one per line.
function eventKey(row: StockMovement): string {
  if (row.kind === "opening_balance" || row.kind === "opening_reversal") return `${row.kind}|${row.user_id ?? ""}|${row.created_at.slice(0, 13)}`;
  const source =
    row.transfer_id ?? row.receipt_id ?? row.withdrawal_id ?? row.return_id ?? row.stock_count_id ??
    row.reconciliation_id ?? row.tracking_change_id ?? row.id;
  // Goods received straight onto a job are a receipt and a withdrawal.
  return `${EVENT_LABELS[row.kind].label}|${source}`;
}

/** The latest ledger rows (newest first) as the events people know. */
export function stockEvents(input: EventInput, limit: number): StockEvent[] {
  const groups = new Map<string, StockMovement[]>();
  for (const row of input.movements) {
    const key = eventKey(row);
    const rows = groups.get(key);
    if (rows) rows.push(row);
    else groups.set(key, [row]);
  }
  const orderNumbers = new Map(input.workOrders.map((order) => [order.id, order.order_number]));
  const receiptNotes = new Map(input.receipts.map((receipt) => [receipt.id, receipt.reference]));
  const countNames = new Map(input.stockCounts.map((count) => [count.id, count.name]));
  const place = (id: string | undefined) => {
    const location = id ? input.locationsById.get(id) : undefined;
    return location ? location.code : "okänd plats";
  };

  return [...groups].slice(0, limit).map(([key, rows]) => {
    const first = rows[0]!;
    const { label, tone } = EVENT_LABELS[first.kind];
    const partIds = [...new Set(rows.map((row) => row.part_id))];
    const part = partIds.length === 1 ? input.partsById.get(partIds[0]!) : undefined;
    const places = [...new Set(rows.map((row) => row.location_id))];
    const from = rows.find((row) => row.kind === "transfer_out")?.location_id;
    const to = rows.find((row) => row.kind === "transfer_in")?.location_id;
    const total = roundQuantity(
      rows.filter((row) => tone !== "move" || row.kind === "transfer_in").reduce((sum, row) => sum + row.quantity, 0),
    );
    const amount = formatQuantity(Math.abs(total), part?.unit);
    const order = first.work_order_id ? orderNumbers.get(first.work_order_id) : undefined;
    return {
      id: key,
      at: first.created_at,
      userId: first.user_id,
      tone,
      label,
      partId: partIds.length === 1 ? partIds[0]! : null,
      what: partIds.length > 1 ? `${partIds.length} artiklar` : part ? `${part.article_number} ${part.name}` : "Okänd artikel",
      quantity: partIds.length > 1 ? "" : tone === "move" ? amount : total === 0 ? amount : `${total > 0 ? "+" : "−"}${amount}`,
      place: from && to ? `från ${place(from)} till ${place(to)}` : places.length > 1 ? `${places.length} platser` : place(places[0]),
      reference: order
        ? `Order ${order}`
        : first.stock_count_id
          ? (countNames.get(first.stock_count_id) ?? "")
          : first.receipt_id
            ? (receiptNotes.get(first.receipt_id) ?? "")
            : "",
    };
  });
}

// ----- Search and scan -----

/** Where a typed or scanned text leads: a place by its code, an article by
 * its number, alias or barcode, else the article list searched for it. */
export function searchTarget(
  text: string,
  index: PartSearchIndex,
  locations: StockLocation[],
): string | null {
  const wanted = text.trim();
  if (!wanted) return null;
  const code = scanKey(wanted);
  const location = locations.find((item) => isActive(item) && scanKey(item.code) === code);
  if (location) return locationPath(location.id);
  const gs1 = parseGs1(wanted);
  const scanned = gs1 ? partForGs1(index.map((entry) => entry.part), gs1) : null;
  if (scanned) return partPath(scanned.part.id);
  const match = partForEnter(searchParts(index, wanted, 2));
  return match ? partPath(match.part.id) : partSearchPath(wanted);
}
