// Run with: npm test  (node --test; Node strips the TypeScript types).
import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  billableHours,
  forgottenClock,
  forgottenClockText,
  elapsedSeconds,
  findParts,
  formatClock,
  formatHours,
  formatMoney,
  jobDay,
  myJobs,
  parseChargeQuantity,
  photoPath,
  plannedDayText,
  plannedText,
  jobStage,
  missingBeforeSubmit,
  officeGroups,
  telHref,
} from "../src/shared/jobLogic.ts";
import type { Job, StockPart } from "../src/shared/jobTypes.ts";

function job(overrides: Partial<Job>): Job {
  return {
    id: "j", order_number: "1001", description: null, status: "open",
    created_at: "2026-12-05T08:00:00Z", machine_id: null, assigned_to: null,
    work_text: null, priority: "normal", planned_date: null,
    timer_started_at: null, worked_seconds: 0, billed_hours: null, hourly_rate: null,
    completed_at: null, completed_by: null, invoiced_at: null, invoiced_by: null,
    ...overrides,
  };
}

describe("time", () => {
  it("adds the running interval to finished ones", () => {
    const now = Date.parse("2026-12-05T10:00:00Z");
    assert.equal(elapsedSeconds({ worked_seconds: 60, timer_started_at: "2026-12-05T09:59:00Z" }, now), 120);
    assert.equal(elapsedSeconds({ worked_seconds: 60, timer_started_at: null }, now), 60);
  });

  it("formats the clock", () => {
    assert.equal(formatClock(0), "00:00:00");
    assert.equal(formatClock(3725), "01:02:05");
  });

  it("bills every started quarter", () => {
    assert.equal(billableHours(0), 0, "nothing worked is nothing billed");
    assert.equal(billableHours(1), 0.25);
    assert.equal(billableHours(900), 0.25);
    assert.equal(billableHours(901), 0.5);
    assert.equal(billableHours(3700), 1.25);
  });
});

describe("formatting", () => {
  it("uses Swedish numbers", () => {
    assert.equal(formatHours("1.25"), "1,25 h");
    assert.equal(formatMoney("1450.00").replace(/\s/g, " "), "1 450 kr");
    assert.equal(formatMoney("99.5"), "99,50 kr");
  });

  it("makes a dialable phone link", () => {
    assert.equal(telHref("070-174 06 11"), "tel:0701740611");
  });
});

describe("findParts", () => {
  const parts: StockPart[] = [
    { id: "a", article_number: "10-4410", name: "Bromsskiva fram", stock_quantity: 4, unit: "st", whole_units: true, location: "14B", aliases: ["7350012440109"] },
    { id: "b", article_number: "10-4415", name: "Bromsbelägg sats fram", stock_quantity: 6, unit: "st", whole_units: true, location: "14B" },
    { id: "c", article_number: "90-0825", name: "Skruv M8x25", stock_quantity: 200, unit: "st", whole_units: true, location: "1A" },
  ];

  it("finds exactly one part by scanned barcode or article number", () => {
    assert.deepEqual(findParts(parts, " 7350012440109 ").map((p) => p.id), ["a"]);
    assert.deepEqual(findParts(parts, "90-0825").map((p) => p.id), ["c"]);
  });

  it("searches names and shelves", () => {
    assert.deepEqual(findParts(parts, "broms").map((p) => p.id), ["a", "b"]);
    assert.deepEqual(findParts(parts, "14b").map((p) => p.id), ["a", "b"]);
    assert.deepEqual(findParts(parts, ""), []);
  });

  it("finds a part by words in any order and part of the number", () => {
    assert.deepEqual(findParts(parts, "fram belägg").map((p) => p.id), ["b"]);
    assert.deepEqual(findParts(parts, "4410").map((p) => p.id), ["a"]);
    assert.deepEqual(findParts(parts, "skruv m8").map((p) => p.id), ["c"]);
  });
});

describe("myJobs", () => {
  const today = "2026-12-07";

  it("puts the running job first, then today, upcoming, undated, free and done", () => {
    const jobs = [
      job({ id: "today", assigned_to: "me", planned_date: today, order_number: "1001" }),
      job({ id: "running", assigned_to: "me", status: "in_progress", timer_started_at: "2026-12-07T07:00:00Z" }),
      job({ id: "late", assigned_to: "me", status: "paused", planned_date: "2026-12-04", order_number: "1003" }),
      job({ id: "later", assigned_to: "me", planned_date: "2026-12-09" }),
      job({ id: "sooner", assigned_to: "me", planned_date: "2026-12-08", priority: "low" }),
      job({ id: "undated", assigned_to: "me" }),
      job({ id: "free", assigned_to: null }),
      job({ id: "theirs", assigned_to: "other", planned_date: today }),
      job({ id: "done", assigned_to: "me", status: "completed", completed_at: "2026-12-05T09:00:00Z" }),
    ];
    const groups = myJobs(jobs, "me", today);
    assert.deepEqual(groups.running.map((j) => j.id), ["running"]);
    assert.deepEqual(groups.today.map((j) => j.id), ["late", "today"]);
    assert.deepEqual(groups.upcoming.map((j) => j.id), ["sooner", "later"]);
    assert.deepEqual(groups.unplanned.map((j) => j.id), ["undated"]);
    assert.deepEqual(groups.free.map((j) => j.id), ["free"]);
    assert.deepEqual(groups.done.map((j) => j.id), ["done"]);
  });

  it("puts the most urgent of a day first", () => {
    const jobs = [
      job({ id: "normal", assigned_to: "me", planned_date: today, order_number: "1001" }),
      job({ id: "urgent", assigned_to: "me", planned_date: today, priority: "urgent", order_number: "1009" }),
      job({ id: "high", assigned_to: "me", planned_date: today, priority: "high", order_number: "1005" }),
    ];
    assert.deepEqual(myJobs(jobs, "me", today).today.map((j) => j.id), ["urgent", "high", "normal"]);
  });

  it("tells the day of a job", () => {
    assert.equal(jobDay({ planned_date: null }, today), "unplanned");
    assert.equal(jobDay({ planned_date: "2026-12-06" }, today), "overdue");
    assert.equal(jobDay({ planned_date: today }, today), "today");
    assert.equal(jobDay({ planned_date: "2026-12-08" }, today), "upcoming");
    assert.equal(plannedDayText(today, today), "Idag");
    assert.equal(plannedDayText("2026-12-08", today), "Imorgon");
    assert.match(plannedDayText("2026-12-10", today), /10 dec/);
  });
});

describe("travel rows", () => {
  it("accepts quantities as the backend does", () => {
    assert.deepEqual(parseChargeQuantity("travel_time", "1,25"), { quantity: 1.25 });
    assert.deepEqual(parseChargeQuantity("callout", "1"), { quantity: 1 });
    assert.deepEqual(parseChargeQuantity("mileage", "84.5"), { quantity: 84.5 });
  });

  it("refuses what the backend refuses", () => {
    for (const [kind, text] of [
      ["travel_time", "0,3"], ["travel_time", "25"], ["callout", "1,5"], ["callout", "11"],
      ["mileage", "12,25"], ["mileage", "5001"], ["mileage", "0"], ["mileage", ""], ["mileage", "abc"],
    ] as const) {
      assert.ok("problem" in parseChargeQuantity(kind, text), `${kind} ${text}`);
    }
  });
});

describe("plannedText", () => {
  it("says the day in words, and that an open job is late", () => {
    assert.equal(plannedText(job({ planned_date: null }), "2026-12-05"), null);
    assert.deepEqual(plannedText(job({ planned_date: "2026-12-05" }), "2026-12-05"), { text: "Planerad idag", late: false });
    assert.deepEqual(plannedText(job({ planned_date: "2026-12-06" }), "2026-12-05"), { text: "Planerad imorgon", late: false });
    const late = plannedText(job({ planned_date: "2026-12-03", status: "paused" }), "2026-12-05");
    assert.equal(late?.late, true);
    assert.match(late?.text ?? "", /^Försenad, planerad tors? 3 dec/);
    assert.equal(plannedText(job({ planned_date: "2026-12-03", status: "completed" }), "2026-12-05")?.late, false);
  });
});

describe("photos", () => {
  it("are served under their work order", () => {
    assert.equal(photoPath({ work_order_id: "w1", id: "p1" }), "/workshop/work-orders/w1/photos/p1");
  });
});

describe("jobStage", () => {
  it("follows the job from new to invoiced", () => {
    const at = "2026-12-05T12:00:00Z";
    const stages: [Partial<Job>, string][] = [
      [{}, "new"],
      [{ assigned_to: "me" }, "planned"],
      [{ planned_date: "2026-12-07" }, "planned"],
      [{ status: "in_progress" }, "in_progress"],
      [{ status: "completed" }, "review"],
      [{ status: "paused", returned_at: at }, "returned"],
      // Sent in again after the correction.
      [{ status: "completed", returned_at: null }, "review"],
      [{ status: "completed", approved_at: at }, "approved"],
      [{ status: "invoiced", approved_at: at }, "invoiced"],
      [{ status: "no_charge" }, "no_charge"],
    ];
    for (const [fields, stage] of stages) assert.equal(jobStage(job(fields)), stage);
  });

  it("shows a returned job by itself on Mina jobb", () => {
    const groups = myJobs([job({ id: "r", status: "paused", assigned_to: "me", planned_date: "2026-12-05", returned_at: "2026-12-05T12:00:00Z" })], "me", "2026-12-05");
    assert.deepEqual([groups.returned.map((j) => j.id), groups.today], [["r"], []]);
  });
});

describe("missingBeforeSubmit", () => {
  const detail = { work_order: job({}), lines: [], charges: [], photos: [], backorders: [] };
  it("lists what a job lacks, and nothing when it is complete", () => {
    assert.equal(missingBeforeSubmit(detail, 0, " ").length, 4);
    const line = { part_id: "p", article_number: "1", name: "Filter", location: null, unit: "st", quantity: 1, unit_price: null, amount: null };
    assert.deepEqual(missingBeforeSubmit({ ...detail, lines: [line] }, 3600, "Bytt filter", 1), []);
  });
});

describe("officeGroups", () => {
  it("keeps finished jobs apart by the office's review, oldest first, and sorts order numbers numerically", () => {
    const groups = officeGroups([
      job({ id: "a", order_number: "1010", status: "open" }),
      job({ id: "b", order_number: "999", status: "open" }),
      job({ id: "c", status: "completed", completed_at: "2026-12-05T12:00:00Z", approved_at: "2026-12-06T12:00:00Z" }),
      job({ id: "d", status: "completed", completed_at: "2026-12-04T12:00:00Z", approved_at: "2026-12-06T12:00:00Z" }),
      job({ id: "g", status: "completed", completed_at: "2026-12-04T12:00:00Z" }),
      job({ id: "h", status: "paused", returned_at: "2026-12-05T13:00:00Z" }),
      job({ id: "e", status: "paused" }),
      job({ id: "f", status: "invoiced", invoiced_at: "2026-12-05T09:00:00Z" }),
    ]);
    assert.deepEqual(groups.toReview.map((j) => j.id), ["g"]);
    assert.deepEqual(groups.returned.map((j) => j.id), ["h"]);
    assert.deepEqual(groups.toInvoice.map((j) => j.id), ["d", "c"]);
    assert.deepEqual(groups.waiting.map((j) => j.id), ["b", "a"]);
    assert.deepEqual(groups.active.map((j) => j.id), ["e"]);
    assert.deepEqual(groups.invoiced.map((j) => j.id), ["f"]);
  });
});

describe("a clock that was forgotten", () => {
  const pass = (hours: number) => ({ seconds: hours * 3600, started_at: "2026-12-28T07:00:00Z", ended_at: "2026-12-28T15:00:00Z" });

  it("is told about after twelve hours without a pause, also while it runs", () => {
    assert.equal(forgottenClock([pass(8), pass(9)], 0), null, "two ordinary days");
    assert.equal(forgottenClock([pass(8), pass(26.4)], 0), 26.4 * 3600);
    assert.equal(forgottenClock([pass(8)], 13 * 3600), 13 * 3600);
    // The running session has no end: its seconds are the caller's.
    assert.equal(forgottenClock([{ ...pass(50), ended_at: null }], 60), null);
    assert.equal(forgottenClockText(26.4 * 3600), "Klockan har gått 26,4 h i sträck.");
  });
});
