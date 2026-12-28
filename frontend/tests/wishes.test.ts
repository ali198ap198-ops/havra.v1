import assert from "node:assert/strict";
import test from "node:test";
import { basisGroups, discountText, rulesForm, rulesPayload, withMarkup } from "../src/office/billingLogic.ts";
import { projectJob } from "../src/offline/projection.ts";
import { campaignText, campaignsFor, isClosed, officeGroups, startsWhenOpened, waitsFor } from "../src/shared/jobLogic.ts";
import { customersByPhone, phoneNumbers } from "../src/shared/phone.ts";
import { kitLeft } from "../src/shared/serviceKit.ts";
import type { Campaign, Customer, InvoiceBasisLine, Job, JobDetail, Prices, ServiceKit } from "../src/shared/jobTypes.ts";
import type { QueueEntry } from "../src/offline/queue.ts";

const TODAY = "2026-12-28";

function job(fields: Partial<Job>): Job {
  return {
    id: "a", order_number: "1000", description: null, status: "open", created_at: "2026-12-20T08:00:00Z", machine_id: null,
    assigned_to: "me", work_text: null, priority: "normal", planned_date: null, timer_started_at: null, worked_seconds: 0,
    billed_hours: null, hourly_rate: null, completed_at: null, completed_by: null, invoiced_at: null, invoiced_by: null, ...fields,
  };
}

test("a phone number is the same however it is written", () => {
  for (const text of ["070-174 06 05", "+46 70 174 06 05", "+46 (0)70-174 06 05", "0046701740605"]) {
    assert.deepEqual(phoneNumbers(text), ["0701740605"], text);
  }
  assert.deepEqual(phoneNumbers("0171-12 34 56 / 070-174 06 05"), ["0171123456", "0701740605"]);
  assert.deepEqual(phoneNumbers("Ekholm"), []);
  assert.deepEqual(phoneNumbers(null), []);
});

test("the customer who calls is found by any of their numbers, archived ones not", () => {
  const customers = [
    { id: "1", phone: "0171-12 34 56, 070-174 06 05", archived_at: null },
    { id: "2", phone: "070-174 06 05", archived_at: "2026-01-01T00:00:00Z" },
    { id: "3", phone: null, archived_at: null },
  ] as Customer[];
  assert.deepEqual(customersByPhone(customers, "+46701740605").map((c) => c.id), ["1"]);
  assert.deepEqual(customersByPhone(customers, ""), []);
});

test("the clock starts on an own new job for today, and only then", () => {
  const starts = (fields: Partial<Job>, others: Job[] = []) => startsWhenOpened(job(fields), others, "me", TODAY);
  assert.equal(starts({}), true);
  assert.equal(starts({ planned_date: TODAY }), true);
  assert.equal(starts({ planned_date: "2026-12-20" }), true);
  assert.equal(starts({ planned_date: "2026-12-29" }), false);
  assert.equal(starts({ assigned_to: null }), false);
  assert.equal(starts({ assigned_to: "sara" }), false);
  assert.equal(starts({ status: "paused" }), false);
  assert.equal(starts({}, [job({ id: "b", timer_started_at: "2026-12-28T07:00:00Z" })]), false);
  assert.equal(starts({}, [job({ id: "b", assigned_to: "sara", timer_started_at: "2026-12-28T07:00:00Z" })]), true);
});

test("a finished order that waits is not among those to invoice", () => {
  const groups = officeGroups([
    job({ id: "ready", status: "completed", approved_at: "2026-12-27T10:00:00Z" }),
    job({ id: "lego", status: "completed", approved_at: "2026-12-27T10:00:00Z", open_holds: 1 }),
    job({ id: "part", status: "completed", approved_at: "2026-12-27T10:00:00Z", open_backorders: 2 }),
    job({ id: "call", status: "no_charge" }),
  ]);
  assert.deepEqual(groups.toInvoice.map((j) => j.id), ["ready"]);
  assert.deepEqual(groups.onHold.map((j) => j.id).sort(), ["lego", "part"]);
  assert.equal(groups.active.length + groups.waiting.length, 0);
  assert.equal(isClosed("no_charge"), true);
  assert.equal(waitsFor(job({ open_holds: 1, open_backorders: 1 })), "leverantörsfaktura och delar");
  assert.equal(waitsFor(job({})), null);
});

test("an order can have the campaigns that ran when it was booked", () => {
  const campaign = (id: string, fields: Partial<Campaign>): Campaign => ({
    id, name: id, percent: "10.00", starts_on: "2026-12-01", ends_on: "2027-02-28", on_labor: true, on_parts: true, archived_at: null, ...fields,
  });
  const all = [
    campaign("vinter", {}),
    campaign("bast", { percent: "15.00" }),
    campaign("slut", { ends_on: "2026-12-10" }),
    campaign("avslutad", { archived_at: "2026-12-15T00:00:00Z" }),
  ];
  assert.deepEqual(campaignsFor(all, "2026-12-20").map((c) => c.id), ["bast", "vinter"]);
  assert.deepEqual(campaignsFor(all, "2027-02-28").map((c) => c.id), ["bast", "vinter"]);
  assert.deepEqual(campaignsFor(all, "2027-03-01"), []);
  assert.equal(campaignText(all[0]!), "10 % på timmar och artiklar");
  assert.equal(campaignText(campaign("x", { on_labor: false, percent: "12.50" })), "12,5 % på artiklar");
});

test("the company's rules are read, checked and sent", () => {
  const prices = { hourly_rate: "895.00", callout_radius_km: "50.0", parts_markup_percent: "25.00", free_support_minutes: 10, auto_start_clock: true } as Prices;
  const form = rulesForm(prices);
  assert.deepEqual(form, { callout_radius_km: "50", parts_markup_percent: "25", free_support_minutes: "10", auto_start_clock: true });
  assert.deepEqual(rulesPayload(form), {
    body: { callout_radius_km: "50", parts_markup_percent: "25.00", free_support_minutes: 10, auto_start_clock: true },
  });
  assert.deepEqual(rulesPayload({ ...form, parts_markup_percent: "" }), {
    body: { callout_radius_km: "50", parts_markup_percent: null, free_support_minutes: 10, auto_start_clock: true },
  });
  assert.ok("problem" in rulesPayload({ ...form, callout_radius_km: "" }));
  assert.ok("problem" in rulesPayload({ ...form, free_support_minutes: "5,5" }));
  assert.ok("problem" in rulesPayload({ ...form, free_support_minutes: "500" }));
});

test("a supplier's work gets the markup and its own group", () => {
  assert.equal(withMarkup("2000.00", "25.00"), "2500.00");
  assert.equal(withMarkup("99.99", null), "99.99");
  const line = (kind: InvoiceBasisLine["kind"], amount: string) => ({ kind, amount }) as InvoiceBasisLine;
  assert.deepEqual(
    basisGroups([line("part", "10.00"), line("external", "2500.00"), line("labor", "895.00")]).map((g) => [g.title, g.subtotal]),
    [["Arbete", "895.00"], ["Legoarbete", "2500.00"], ["Material", "10.00"]],
  );
});

test("the discounts are said once when they are the same", () => {
  assert.equal(discountText({ parts_discount_percent: "10.00", labor_discount_percent: "10.00" }), "10 % rabatt på arbete och artiklar");
  assert.equal(discountText({ parts_discount_percent: "15.00", labor_discount_percent: "10.00" }), "10 % rabatt på arbete · 15 % rabatt på artiklar");
  assert.equal(discountText({ parts_discount_percent: "0.00" }), "");
});

test("a service kit counts down what is already on the order", () => {
  const kit = {
    parts: [
      { part_id: "filter", quantity: 1 },
      { part_id: "olja", quantity: 12.5 },
    ],
  } as ServiceKit;
  assert.deepEqual(
    kitLeft(kit, [{ part_id: "filter", quantity: 1 }, { part_id: "olja", quantity: 4 }]).map((p) => [p.part_id, p.quantity]),
    [["olja", 8.5]],
  );
});

test("a service van trip shows on the phone before it is sent", () => {
  const detail = { work_order: job({}), sessions: [], lines: [], charges: [] } as unknown as JobDetail;
  const entry: QueueEntry = {
    id: "e", userId: "me", kind: "charge", method: "POST", path: "", target: "a", state: "pending", attempts: 0, createdAt: 1,
    body: { kind: "json", json: { kind: "service_trip", quantity: 35, trip_date: TODAY } },
  };
  const charge = projectJob(detail, [entry], [], "me").detail.charges[0]!;
  assert.deepEqual([charge.kind, charge.quantity, charge.note], ["callout", "1", "Servicebil"]);
});
