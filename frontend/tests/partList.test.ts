import assert from "node:assert/strict";
import { describe, it } from "node:test";
import type { Part, PartAvailability } from "../src/shared/types";
import {
  comparePartsBy,
  inFilter,
  nextSort,
  partCardTab,
  partFilter,
  partStates,
  sameName,
  takenBy,
  takenText,
} from "../src/warehouse/partList.ts";

const TODAY = "2026-12-29";

function part(id: string, fields: Partial<Part> = {}): Part {
  return {
    id,
    article_number: id,
    name: `Artikel ${id}`,
    description: null,
    stock_quantity: 5,
    created_at: "2026-01-01T00:00:00Z",
    unit: "st",
    whole_units: true,
    unit_price: "10.00",
    purchase_price: null,
    min_level: null,
    below_minimum: false,
    default_location_id: null,
    location: "1A",
    needs_count: false,
    stock_balances: [],
    has_image: false,
    image_file: null,
    barcodes: [],
    ...fields,
  };
}

const spoken = (reserved: number, onOrder = 0): PartAvailability =>
  ({ part_id: "x", reserved, on_order: onOrder, for_orders: 0, reserved_for: [] }) as unknown as PartAvailability;

const texts = (item: Part, availability?: PartAvailability) =>
  partStates(item, availability, TODAY).map((state) => state.text);

describe("the article list", () => {
  it("reads the filter from the address, and falls back to all", () => {
    assert.equal(partFilter("under-min"), "under-min");
    assert.equal(partFilter("toString"), "alla");
    assert.equal(partFilter(null), "alla");
    assert.equal(partCardTab("nummer"), "nummer");
    assert.equal(partCardTab("annat"), "oversikt");
  });

  it("filters on what needs doing", () => {
    const availability = new Map([["b", spoken(2)]]);
    const shown = (filter: Parameters<typeof inFilter>[1], item: Part) => inFilter(item, filter, availability, TODAY);
    assert.equal(shown("under-min", part("a", { stock_quantity: 0 })), true);
    assert.equal(shown("under-min", part("a", { below_minimum: true })), true);
    assert.equal(shown("under-min", part("a")), false);
    assert.equal(shown("utgangna", part("a", { earliest_best_before: "2026-12-01" })), true);
    assert.equal(shown("utgangna", part("a", { earliest_best_before: "2029-12-01" })), false);
    assert.equal(shown("reserverade", part("b")), true);
    assert.equal(shown("reserverade", part("a")), false);
    assert.equal(shown("rakna", part("a", { needs_count: true })), true);
  });

  it("says in words what state the stock is in, the worst first", () => {
    assert.deepEqual(texts(part("a")), ["I lager"]);
    assert.deepEqual(texts(part("a", { stock_quantity: 0 })), ["Slut"]);
    assert.deepEqual(texts(part("a", { stock_quantity: -2 })), ["Negativt saldo"]);
    assert.deepEqual(texts(part("a", { stock_quantity: 1, min_level: 4, below_minimum: true })), ["Under minimum (4 st)"]);
    assert.deepEqual(texts(part("a"), spoken(6)), ["Räcker inte till reservationerna"]);
    assert.deepEqual(texts(part("a", { earliest_best_before: "2026-12-01", needs_count: true })), [
      "Utgången batch (2026-12-01)",
      "Behöver räknas",
    ]);
  });

  it("sorts numbers as numbers, with what is missing last either way", () => {
    const list = [part("9"), part("10", { stock_quantity: 50 }), part("2", { location: null, stock_quantity: 7 })];
    const order = (key: Parameters<typeof comparePartsBy>[0]["key"], descending = false) =>
      [...list].sort(comparePartsBy({ key, descending }, new Map())).map((item) => item.id);
    assert.deepEqual(order("number"), ["2", "9", "10"]);
    assert.deepEqual(order("stock", true), ["10", "2", "9"]);
    assert.equal(order("location").at(-1), "2");
    assert.equal(order("location", true).at(-1), "2");
  });

  it("goes up, down and back when a heading is pressed", () => {
    const up = nextSort(null, "stock");
    assert.deepEqual(up, { key: "stock", descending: false });
    const down = nextSort(up, "stock");
    assert.deepEqual(down, { key: "stock", descending: true });
    assert.equal(nextSort(down, "stock"), null);
    assert.deepEqual(nextSort(down, "name"), { key: "name", descending: false });
  });

  it("finds a number, alias, barcode or name that is taken", () => {
    const parts = [
      part("AB-1", {
        name: "Oljefilter",
        aliases: ["GAMMAL-1"],
        barcodes: [{ id: "k", part_id: "AB-1", created_by: null, created_at: "2026-01-01T00:00:00Z", code: "7350012405991", symbology: "ean13", package: null, factor: 1 }],
      }),
    ];
    assert.equal(takenText("ab-1", takenBy(parts, " ab-1 ")!), "Artikelnumret ab-1 finns redan: Oljefilter.");
    assert.equal(takenText("gammal-1", takenBy(parts, "gammal-1")!), "gammal-1 är redan ett alias för AB-1 Oljefilter.");
    assert.equal(takenBy(parts, "7350012405991")?.as, "barcode");
    assert.equal(takenBy(parts, ""), null);
    assert.equal(takenBy(parts, "AB-10"), null);
    assert.equal(sameName(parts, "oljefilter ")?.id, "AB-1");
    assert.equal(sameName(parts, ""), null);
  });
});
