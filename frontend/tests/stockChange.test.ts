// Run with: npm test  (node --test; Node strips the TypeScript types).
import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { placeChange } from "../src/warehouse/stockChange.ts";

describe("placeChange", () => {
  it("shows a place before and after what comes in and what is taken", () => {
    assert.deepEqual(placeChange("2B", 3, 5), { place: "2B", before: 3, after: 8 });
    assert.deepEqual(placeChange("2B", 3, -5), { place: "2B", before: 3, after: -2 });
  });

  it("adds decimals exactly", () => {
    assert.equal(placeChange("2B", 0.1, 0.2).after, 0.3);
  });
});
