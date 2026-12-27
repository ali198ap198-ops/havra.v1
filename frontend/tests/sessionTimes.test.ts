import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { describeEntry } from "../src/admin/auditLog.ts";
import { translateBackendMessage } from "../src/shared/messages.ts";
import { runsIntoAnother, sessionChange, timeInput } from "../src/shared/sessionTimes.ts";

const iso = (local: string) => new Date(local).toISOString();
const NOW = Date.parse(iso("2026-12-27T15:00:00"));
const session = {
  id: "s1", user_id: "u1", seconds: 1800,
  started_at: iso("2026-12-27T10:00:20"), ended_at: iso("2026-12-27T10:30:45"),
};

describe("corrected work sessions", () => {
  it("sends only what was changed, and keeps the other time's seconds", () => {
    const same = sessionChange(session, timeInput(session.started_at), timeInput(session.ended_at), NOW);
    assert.equal("body" in same && same.body, null);
    const longer = sessionChange(session, timeInput(session.started_at), "2026-12-27T11:00", NOW);
    assert.deepEqual("body" in longer && longer.body, {
      started_at: session.started_at, ended_at: iso("2026-12-27T11:00:00"),
    });
  });

  it("explains impossible times", () => {
    const problem = (start: string, stop: string) => {
      const change = sessionChange(session, start, stop, NOW);
      return "problem" in change ? change.problem : "";
    };
    assert.match(problem("", "2026-12-27T11:00"), /började/);
    assert.match(problem("2026-12-27T10:00", ""), /slutade/);
    assert.match(problem("2026-12-27T11:00", "2026-12-27T10:00"), /efter att/);
    assert.match(problem("2026-12-27T10:00", "2026-12-27T16:00"), /framåt/);
    assert.match(problem("2026-12-25T10:00", "2026-12-27T10:30"), /24 timmar/);
  });

  it("changes only the start of a running clock", () => {
    const running = { ...session, ended_at: null };
    const change = sessionChange(running, "2026-12-27T09:30", "", NOW);
    assert.deepEqual("body" in change && change.body, { started_at: iso("2026-12-27T09:30:00"), ended_at: null });
  });

  it("says which order the times run into", () => {
    const detail = "The time runs into the work on order 1008, 2026-12-27 10:30 to 2026-12-27 11:00";
    assert.ok(runsIntoAnother(detail));
    assert.equal(translateBackendMessage(detail), "Tiden krockar med passet på order 1008, 2026-12-27 10:30–11:00.");
    const covered = "The time runs over all of the work on order 1008, 2026-12-27 10:30 to now";
    assert.ok(!runsIntoAnother(covered));
    assert.match(translateBackendMessage(covered), /10:30–pågår\. Ändra det passet först\./);
  });

  it("is described in the audit log", () => {
    const text = describeEntry({
      id: "1", action: "work_order.session_adjusted", actor_id: "u1", created_at: session.started_at,
      details: { order_number: "1008", from: session, to: { ...session, ended_at: iso("2026-12-27T11:00:00") } },
    } as unknown as Parameters<typeof describeEntry>[0]);
    assert.match(text, /order 1008 från 27 dec\.? 10:00–10:30 till 27 dec\.? 10:00–11:00/);
  });
});
