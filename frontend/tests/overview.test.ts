// Run with: npm test  (node --test; Node strips the TypeScript types).
import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { attention, lowStockParts, pendingReconciliations, searchTarget, stockEvents, stockValue } from "../src/warehouse/overview.ts";
import { buildPartSearchIndex } from "../src/warehouse/partSearch.ts";
import type { Chemical, Part, PurchaseOrder, Reconciliation, StockCountSummary, StockLocation, StockLot, StockMovement } from "../src/shared/types.ts";

function part(article_number: string, stock_quantity: number, min_level: number | null = null): Part {
  return {
    id: `id-${article_number}`,
    article_number,
    name: article_number,
    description: null,
    stock_quantity,
    min_level,
    below_minimum: min_level !== null && stock_quantity < min_level,
    unit: "st",
    created_at: "2026-11-30T10:00:00+00:00",
  } as Part;
}

function reconciliation(id: string, status: Reconciliation["status"], created_at: string) {
  return {
    id,
    part_id: "p",
    expected_quantity: 2,
    actual_quantity: 1,
    status,
    notes: null,
    reviewed_by: null,
    reviewed_at: null,
    created_at,
  } as Reconciliation;
}

describe("lowStockParts", () => {
  it("lists parts below their minimum level, not those at it", () => {
    const result = lowStockParts([part("A", 4, 5), part("B", 5, 5), part("C", 6, 5)]);
    assert.deepEqual(result.map((p) => p.article_number), ["A"]);
  });

  it("lists parts without a minimum only when they are out of stock", () => {
    const result = lowStockParts([part("A", 1), part("B", 0), part("C", -2)]);
    assert.deepEqual(result.map((p) => p.article_number), ["C", "B"]);
  });

  it("sorts furthest below the minimum first, then by article number", () => {
    const result = lowStockParts([
      part("Z", 2, 4), part("B", 0, 2), part("A", 1, 10), part("Q", 0),
    ]);
    assert.deepEqual(result.map((p) => p.article_number), ["A", "B", "Z", "Q"]);
  });

  it("handles decimal quantities", () => {
    const result = lowStockParts([part("OLJA", 49.5, 50), part("SLANG", 10.25, 10)]);
    assert.deepEqual(result.map((p) => p.article_number), ["OLJA"]);
  });

  it("returns an empty list when no part is low", () => {
    assert.deepEqual(lowStockParts([part("A", 10, 2)]), []);
    assert.deepEqual(lowStockParts([]), []);
  });
});

describe("pendingReconciliations", () => {
  it("keeps pending reconciliations only, newest first", () => {
    const result = pendingReconciliations([
      reconciliation("old", "pending", "2026-11-28T10:00:00Z"),
      reconciliation("done", "approved", "2026-11-30T10:00:00Z"),
      reconciliation("new", "pending", "2026-11-30T09:00:00Z"),
    ]);
    assert.deepEqual(result.map((r) => r.id), ["new", "old"]);
  });
});

const location = (id: string, code: string) => ({ id, code, name: code, kind: "shelf", archived_at: null, parent_id: null }) as StockLocation;
const held = (number: string, balances: [string, number, boolean?][], price: string | null = null): Part => ({
  ...part(number, balances.reduce((sum, [, quantity]) => sum + quantity, 0)),
  purchase_price: price,
  stock_balances: balances.map(([location_id, quantity, needs_count = false]) => ({ location_id, location_code: location_id, quantity, needs_count })),
}) as Part;

describe("stockValue", () => {
  it("rounds each balance like the report, and counts what has no price", () => {
    const parts = [held("A", [["1", 3], ["2", 1.5]], "10.33"), held("B", [["1", 4]]), held("C", [["1", 0]]), held("D", [["1", -1]], "5")];
    // 30.99 + 15.50 (15.495) - 5
    assert.deepEqual(stockValue(parts), { value: 41.49, withoutPrice: 1 });
  });
});

describe("attention", () => {
  const nothing = { parts: [], locationsById: new Map(), expiringLots: [], reconciliations: [], stockCounts: [], purchaseOrders: [], today: "2026-12-29" };

  it("is empty when nothing needs doing", () => {
    assert.deepEqual(attention({ ...nothing, parts: [held("A", [["1", 5]])] }), []);
  });

  it("puts the greatest risk first, one row per kind", () => {
    const lot = (id: string, best_before: string) => ({ id, part_id: "id-A", article_number: "A", part_name: "A", number: id, best_before, quantity: 2, balances: [] }) as unknown as StockLot;
    const rows = attention({
      ...nothing,
      parts: [held("A", [["1", -2, true]]), held("B", [["1", 3, true]]), part2("C")],
      locationsById: new Map([["1", location("1", "14B")]]),
      expiringLots: [lot("old", "2026-12-28"), lot("soon", "2027-01-05")],
      reconciliations: [reconciliation("r", "pending", "2026-12-01T10:00:00Z")],
      stockCounts: [{ id: "c", name: "Årsinventering", status: "review", counted_count: 4, line_count: 5 } as StockCountSummary],
      purchaseOrders: [
        { id: "late", number: 7, status: "ordered", expected_date: "2026-12-28" },
        { id: "today", number: 8, status: "ordered", expected_date: "2026-12-29" },
        { id: "open", number: 9, status: "ordered", expected_date: null },
      ] as PurchaseOrder[],
    });
    assert.deepEqual(rows.map((row) => row.key), ["expired", "negative", "review", "recount", "low", "late", "expiring"]);
    assert.equal(rows[0]?.title, "1 utgången batch i lager");
    assert.match(rows[1]?.items[0]?.note ?? "", /^14B: .2 st$/);
    assert.equal(rows[2]?.title, "2 avvikelser väntar på granskning");
    assert.equal(rows[5]?.items.length, 1);
  });
});

describe("attention for chemicals", () => {
  it("lists the ones whose sheet needs somebody, not a batch that goes out", () => {
    const chemical = (id: string, codes: string[]) => ({ id, article_number: id, name: "Olja", attention: codes }) as unknown as Chemical;
    const rows = attention({
      parts: [], locationsById: new Map(), expiringLots: [], reconciliations: [], stockCounts: [], purchaseOrders: [], today: "2026-12-29",
      chemicals: [chemical("K-1", ["no_sheet", "expiring"]), chemical("K-2", ["expired"]), chemical("K-3", [])],
    });
    assert.deepEqual(rows.map((row) => [row.key, row.items.length]), [["chemicals", 1]]);
    assert.match(rows[0]!.items[0]!.path, /kemikalie=K-1$/);
  });
});

function part2(number: string): Part {
  return { ...held(number, []), min_level: 5, below_minimum: true };
}

describe("stockEvents", () => {
  const row = (id: string, kind: StockMovement["kind"], quantity: number, extra: Partial<StockMovement> = {}): StockMovement => ({
    id, sequence: 1, part_id: "id-A", location_id: "1", kind, quantity, balance_after: 0, user_id: "u",
    receipt_id: null, withdrawal_id: null, return_id: null, transfer_id: null, reconciliation_id: null,
    created_at: "2026-12-29T10:00:00Z", ...extra,
  }) as StockMovement;
  const input = (movements: StockMovement[]) => ({
    movements,
    partsById: new Map([["id-A", held("A", [])], ["id-B", held("B", [])]]),
    locationsById: new Map([["1", location("1", "14B")], ["2", location("2", "BIL-1")]]),
    workOrders: [{ id: "wo", order_number: "1002" }],
    receipts: [{ id: "r", reference: "Följesedel 55" }],
    stockCounts: [{ id: "c", name: "Årsinventering" }],
  });

  it("makes one event of a transfer's two rows", () => {
    const [event, ...rest] = stockEvents(input([
      row("in", "transfer_in", 3, { transfer_id: "t", location_id: "2" }),
      row("out", "transfer_out", -3, { transfer_id: "t" }),
    ]), 10);
    assert.equal(rest.length, 0);
    assert.equal(event?.place, "från 14B till BIL-1");
    assert.equal(event?.quantity, "3 st");
  });

  it("adds up the batches of a withdrawal and names the order", () => {
    const events = stockEvents(input([
      row("1", "withdrawal", -2, { withdrawal_id: "w", work_order_id: "wo" }),
      row("2", "withdrawal", -1, { withdrawal_id: "w", work_order_id: "wo" }),
      row("3", "receipt", 5, { receipt_id: "r" }),
    ]), 10);
    assert.deepEqual(events.map((e) => [e.label, e.quantity, e.reference]), [["Uttag", "−3 st", "Order 1002"], ["Inleverans", "+5 st", "Följesedel 55"]]);
  });

  it("shows a count's many lines as one event, and keeps to the limit", () => {
    const events = stockEvents(input([
      row("1", "stock_count", 1, { stock_count_id: "c" }),
      row("2", "stock_count", -1, { stock_count_id: "c", part_id: "id-B" }),
      row("3", "receipt", 5, { receipt_id: "r" }),
    ]), 1);
    assert.deepEqual(events.map((e) => [e.what, e.reference]), [["2 artiklar", "Årsinventering"]]);
  });
});

describe("searchTarget", () => {
  const parts = [{ ...held("50-1212", []), name: "Hydraulslang", barcodes: [{ id: "b", code: "7310000000017", factor: 1 }] } as unknown as Part, held("50-9999", [])];
  const go = (text: string) => searchTarget(text, buildPartSearchIndex(parts), [location("1", "14B")]);

  it("opens a place, an article or the list", () => {
    assert.equal(go(" 14b "), "/lager/platser?plats=1");
    assert.equal(go("50-1212"), "/lager/artiklar?artikel=id-50-1212");
    assert.equal(go("7310000000017"), "/lager/artiklar?artikel=id-50-1212");
    assert.equal(go("50-"), "/lager/artiklar?sok=50-");
    assert.equal(go("  "), null);
  });
});
