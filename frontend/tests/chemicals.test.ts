// Run with: npm test
import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { chemicalPlaces, filterChemicals, readFromCurrent } from "../src/warehouse/chemicals.ts";
import type { Chemical } from "../src/shared/types.ts";

const chemical = (extra: Partial<Chemical>): Chemical => ({
  id: "c1", part_id: "p1", article_number: "20-1001", name: "Bromsvätska", unit: "st", quantity: 2, places: [], lots: [],
  manufacturer: null, notes: null, review_due: null, pictograms: [], storage_info: null, protective_equipment: null,
  verified_sheet_id: null, verified_by: null, verified_at: null, sheets: [], current_sheet_id: null, archived_at: null,
  attention: [], ...extra,
});

const all = [
  chemical({ attention: ["no_sheet"], places: [{ location_id: "l1", location: "Hylla 3A", quantity: 2 }] }),
  chemical({ id: "c2", name: "Motorolja", manufacturer: "Kemi AB", pictograms: ["GHS09"], attention: ["expiring"] }),
  chemical({ id: "c3", name: "Avfettning", pictograms: ["GHS02", "GHS07"],
    lots: [{ lot_id: "x", number: "AV-77", best_before: null, location: "Hylla 1", quantity: 1 }] }),
];
const ids = (query: string, filter = "all", place = "") => filterChemicals(all, { query, filter, place }).map((each) => each.id);

describe("Kemikalier", () => {
  it("searches name, maker, batch and pictogram", () => {
    assert.deepEqual(ids("motorolja"), ["c2"]);
    assert.deepEqual(ids("kemi ab"), ["c2"]);
    assert.deepEqual(ids("av-77"), ["c3"]);
    assert.deepEqual(ids("brandfarlig"), ["c3"]);
  });

  it("filters on what needs doing, the pictogram and the place", () => {
    assert.deepEqual(ids("", "todo"), ["c1", "c2"]);
    assert.deepEqual(ids("", "no_sheet"), ["c1"]);
    assert.deepEqual(ids("", "expiry"), ["c2"]);
    assert.deepEqual(ids("", "GHS07"), ["c3"]);
    assert.deepEqual(ids("", "all", "l1"), ["c1"]);
    assert.deepEqual(chemicalPlaces(all), [{ id: "l1", name: "Hylla 3A" }]);
  });

  it("knows when a newer sheet has not been read", () => {
    assert.equal(readFromCurrent({ current_sheet_id: null, verified_sheet_id: null }), false);
    assert.equal(readFromCurrent({ current_sheet_id: "s2", verified_sheet_id: "s1" }), false);
    assert.equal(readFromCurrent({ current_sheet_id: "s2", verified_sheet_id: "s2" }), true);
  });
});
