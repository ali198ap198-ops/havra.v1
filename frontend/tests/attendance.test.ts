import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  attendanceAction,
  billedText,
  currentDay,
  dayChange,
  dayForm,
  durationText,
  fourWeeks,
  presentSeconds,
  projectDay,
  shareText,
  statusNow,
  type AttendanceAction,
  type DayTimes,
  type WorkDay,
} from "../src/shared/attendance.ts";
import { projectJobList } from "../src/offline/projection.ts";
import { classify, withPressTime, type QueueEntry } from "../src/offline/queue.ts";
import type { Job } from "../src/shared/jobTypes.ts";

const T0 = new Date(2026, 11, 14, 7, 0).getTime();
const HOUR = 3_600_000;
const iso = (hours: number) => new Date(T0 + hours * HOUR).toISOString();
const press = (action: AttendanceAction, hours: number): QueueEntry => ({
  id: `${action}-${hours}`,
  userId: "me",
  kind: "attendance",
  method: "POST",
  path: "/workshop/attendance/clock",
  body: { kind: "json", json: { action, at: iso(hours) } },
  createdAt: T0 + hours * HOUR,
  target: "attendance",
  state: "pending",
  attempts: 0,
});
const DAY: DayTimes = { started_at: iso(0), ended_at: iso(9), breaks: [{ started_at: iso(4), ended_at: iso(4.5) }] };

describe("the clock without a connection", () => {
  it("waits on the phone with the time it was pressed", () => {
    const body = { kind: "json", json: { action: "in" } } as const;
    assert.deepEqual(classify("POST", "/workshop/attendance/clock", body), { kind: "attendance", target: "attendance" });
    assert.deepEqual(withPressTime("attendance", body, T0), { kind: "json", json: { action: "in", at: iso(0) } });
    assert.equal(attendanceAction(press("out", 1)), "out");
  });

  it("shows the day as it will be", () => {
    const open = projectDay(null, [press("in", 0), press("break", 4), press("resume", 4.5)]);
    assert.deepEqual(open, { started_at: iso(0), ended_at: null, breaks: [{ started_at: iso(4), ended_at: iso(4.5) }] });
    assert.equal(projectDay(open, [press("out", 9)]), null);
    assert.equal(projectDay(null, [{ ...press("in", 0), state: "failed" }]), null);
  });

  it("pauses the running job on a break and goes on with it after", () => {
    const job = { id: "a", status: "in_progress", assigned_to: "me", timer_started_at: iso(0), worked_seconds: 0 } as Job;
    const theirs = { ...job, id: "b", assigned_to: "other" };
    const [paused, other] = projectJobList([job, theirs], [press("break", 2)], "me");
    assert.deepEqual([paused!.status, paused!.timer_started_at, paused!.worked_seconds], ["paused", null, 7200]);
    assert.equal(other!.timer_started_at, iso(0));
    const [again] = projectJobList([job], [press("break", 2), press("resume", 3)], "me");
    assert.deepEqual([again!.status, again!.timer_started_at, again!.worked_seconds], ["in_progress", iso(3), 7200]);
    assert.equal(projectJobList([job], [press("out", 2)], "me")[0]!.timer_started_at, null);
  });
});

describe("times", () => {
  it("counts attendance without breaks", () => {
    assert.equal(presentSeconds(DAY, T0), 8.5 * 3600);
    assert.equal(presentSeconds({ ...DAY, ended_at: null, breaks: [{ started_at: iso(4), ended_at: null }] }, T0 + 5 * HOUR), 4 * 3600);
    assert.deepEqual([durationText(27_000), durationText(1500), durationText(3600)], ["7 h 30 min", "25 min", "1 h"]);
  });

  it("says who is in, on a break or gone", () => {
    const open = { ...DAY, ended_at: null };
    assert.equal(statusNow(undefined, T0).state, "out");
    assert.deepEqual(statusNow(open, T0 + 5 * HOUR), { text: "Inne sedan 07:00", state: "in" });
    assert.equal(statusNow({ ...open, breaks: [{ started_at: iso(4), ended_at: null }] }, T0 + 4 * HOUR).text, "Rast sedan 11:00");
    assert.equal(statusNow(open, T0 + 17 * HOUR).text, "Utstämpling saknas");
    assert.equal(statusNow(DAY, T0 + 10 * HOUR).text, "Gick 16:00");
    const night = { ...open, user_id: "me", date: "2026-12-13" } as WorkDay;
    assert.equal(currentDay([night], "me", "2026-12-14"), night);
  });
});

describe("correcting a day", () => {
  const later = T0 + 48 * HOUR;
  it("keeps the seconds of what was not touched", () => {
    const exact = { ...DAY, started_at: new Date(T0 + 12_000).toISOString() };
    const change = dayChange(exact, { ...dayForm(exact, "2026-12-14"), stop: "2026-12-14T17:00" }, later);
    assert.deepEqual(change, { body: { ...exact, ended_at: iso(10) } });
  });

  it("explains what is wrong", () => {
    const form = dayForm(DAY, "2026-12-14");
    const problem = (next: Partial<typeof form>, before: DayTimes | null = DAY) => {
      const change = dayChange(before, { ...form, ...next }, later);
      return "problem" in change ? change.problem : "";
    };
    assert.match(problem({ start: "" }), /började/);
    assert.match(problem({ stop: "" }), /slutade/);
    assert.equal(problem({ stop: "" }, { ...DAY, ended_at: null }), "");
    assert.match(problem({ stop: "2026-12-14T06:00" }), /efter att den började/);
    assert.match(problem({ stop: "2026-12-15T08:00" }), /24 timmar/);
    assert.match(problem({ start: "2027-01-01T06:00" }), /framåt/);
    assert.match(problem({ breaks: [{ start: "2026-12-14T06:00", stop: "2026-12-14T06:30" }] }), /inom dagen/);
    assert.match(problem({ breaks: [{ start: "2026-12-14T12:00", stop: "" }] }), /rasten/);
  });
});

describe("the work report", () => {
  it("shows shares, billed hours and the period", () => {
    assert.deepEqual([shareText(0.634), shareText(null)], ["63 %", "–"]);
    assert.equal(billedText({ billed_hours: "7.5", done_seconds: 29_520, jobs_done: 2 }), "7,5 h av 8,2 h");
    assert.equal(billedText({ billed_hours: "0", done_seconds: 0, jobs_done: 0 }), "–");
    assert.deepEqual(fourWeeks("2026-12-21"), { from: "2026-11-30", to: "2026-12-27" });
  });
});
