// Run with: npm test
import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { estimatedHours, historyReaches, shortageText, waitText } from "../src/warehouse/insights.ts";

describe("Verksamhetsinsikter", () => {
  it("does not call anything unused before the history is long enough", () => {
    const now = new Date("2026-12-29T12:00:00Z");
    assert.equal(historyReaches(null, 6, now), false);
    assert.equal(historyReaches("2026-08-01T00:00:00Z", 6, now), false);
    assert.equal(historyReaches("2026-06-01T00:00:00Z", 6, now), true);
    assert.equal(historyReaches("2026-06-01T00:00:00Z", 12, now), false);
  });

  it("says how long a job waits in words that are easy to read", () => {
    assert.equal(waitText(null), "–");
    assert.equal(waitText("0.3"), "18 min");
    assert.equal(waitText("5.5"), "5,5 h");
    assert.equal(waitText("60.0"), "2,5 dygn");
  });

  it("says which jobs lack material", () => {
    assert.equal(shortageText({ short_parts: 0, short_jobs: 0 }), "det planerade materialet räcker");
    assert.equal(shortageText({ short_parts: 1, short_jobs: 2 }), "artikel räcker inte till 2 planerade jobb");
  });
});

describe("Värdet av Havra", () => {
  it("estimates time only from what the user has written", () => {
    const done = [
      { task: "invoice_bases" as const, count: 30 },
      { task: "imported_rows" as const, count: 400 },
    ];
    assert.equal(estimatedHours(done, {}), null);
    assert.equal(estimatedHours(done, { invoice_bases: "0" }), null);
    assert.equal(estimatedHours(done, { invoice_bases: "10", imported_rows: "abc" }), 5);
    assert.equal(estimatedHours(done, { invoice_bases: "10", imported_rows: "1,5" }), 15);
  });
});
