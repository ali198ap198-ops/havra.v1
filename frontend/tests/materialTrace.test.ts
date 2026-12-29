// Run with: npm test  (node --test; Node strips the TypeScript types).
import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { eventPlace, takenFromText } from "../src/shared/materialTrace.ts";
import type { MaterialEvent } from "../src/shared/jobTypes";

function event(overrides: Partial<MaterialEvent>): MaterialEvent {
  return {
    id: "e", kind: "withdrawal", part_id: "p1", quantity: 1, location_id: "l1", location_code: "BIL-SARA",
    location_name: "Servicebil Sara", is_vehicle: true, user_id: "u", created_at: "2026-12-29T08:00:00Z", lots: [], shortfall: 0,
    ...overrides,
  };
}

const shelf = { location_id: "l2", location_code: "14B", location_name: "Hylla 14B", is_vehicle: false };

describe("where material was taken", () => {
  it("names the van and the shelf's code", () => {
    assert.equal(eventPlace(event({})), "Servicebil Sara");
    assert.equal(eventPlace(event(shelf)), "14B");
    assert.equal(eventPlace(event({ location_id: null, location_code: null, location_name: null, is_vehicle: false })), "okänd plats");
  });

  it("lists each place of a part once, and not where it was put back", () => {
    const events = [event({}), event({}), event(shelf), event({ ...shelf, location_code: "15A", kind: "return" }), event({ part_id: "p2" })];
    assert.equal(takenFromText(events, "p1"), "Servicebil Sara och 14B");
    assert.equal(takenFromText(events, "p2"), "Servicebil Sara");
    assert.equal(takenFromText(events, "p3"), null);
  });
});
