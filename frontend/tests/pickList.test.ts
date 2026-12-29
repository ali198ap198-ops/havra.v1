// Run with: npm test  (node --test; Node strips the TypeScript types).
import assert from "node:assert/strict";
import { describe, it } from "node:test";

import type { PickLine, PickListJob } from "../src/shared/types.ts";
import { jobsShort, nextWorkday, pickTotals } from "../src/warehouse/pickList.ts";

const line = (article: string, to_pick: number, missing = 0): PickLine => ({
  part_id: article, article_number: article, name: article, unit: "l", planned: to_pick, on_job: 0, to_pick, van_stock: 0,
  source_location_id: "A1", source_stock: 5, available: 5, missing, elsewhere: [],
});
const job = (number: string, ...lines: PickLine[]): PickListJob => ({
  planned_date: "2026-12-14", work_order_id: number, order_number: number, description: null, customer_name: null,
  assigned_to: null, van_location_id: null, lines,
});

describe("Plocklistan", () => {
  it("starts on the next working day", () => {
    assert.equal(nextWorkday("2026-12-29"), "2026-12-30");
    assert.equal(nextWorkday("2027-01-01"), "2027-01-04");
    assert.equal(nextWorkday("2026-12-31"), "2027-01-01");
  });

  it("adds up what the jobs need, the short articles first", () => {
    const jobs = [job("1", line("A", 0.1), line("B", 2, 1)), job("2", line("A", 0.2), line("C", 0))];
    assert.deepEqual(pickTotals(jobs).map((each) => [each.article_number, each.to_pick, each.missing, each.jobs]), [
      ["B", 2, 1, 1],
      ["A", 0.3, 0, 2],
    ]);
    assert.deepEqual(jobsShort(jobs).map((each) => each.order_number), ["1"]);
  });
});
