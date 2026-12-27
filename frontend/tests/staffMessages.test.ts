import assert from "node:assert/strict";
import { test } from "node:test";
import { maySendMessages, messageTime, preview, threadName, threadRole, unreadCount, type StaffThread } from "../src/messages/staffMessages.ts";

const thread = (fields: Partial<StaffThread>): StaffThread => ({ key: "x", email: "sara@demo.se", role: "technician", active: true, unread: 0, last: null, ...fields });
const last = { id: "m", mine: false, sender: "sara@demo.se", text: "Klart!", created_at: "2026-12-27T13:05:00" };

test("every workshop role but the viewer has messages", () => {
  assert.equal(maySendMessages("technician"), true);
  assert.equal(maySendMessages("viewer"), false);
  assert.equal(maySendMessages("platform_admin"), false);
});

test("a thread says who, what and how much is unread", () => {
  assert.equal(threadName(thread({})), "Sara");
  assert.equal(threadRole(thread({})), "Tekniker");
  assert.equal(threadRole(thread({ email: "kontor@demo.se", role: "office" })), "");
  assert.equal(threadName(thread({ key: "alla", email: null, role: null })), "Alla på verkstaden");
  assert.equal(preview(thread({ last })), "Klart!");
  assert.equal(preview(thread({ key: "alla", email: null, last })), "Sara: Klart!");
  assert.equal(preview(thread({ last: { ...last, mine: true } })), "Du: Klart!");
  assert.equal(unreadCount([thread({ unread: 2 }), thread({ unread: 1 })]), 3);
});

test("a message from today shows the time only", () => {
  assert.equal(messageTime(last.created_at, new Date("2026-12-27T20:00:00")), "13:05");
  assert.match(messageTime(last.created_at, new Date("2026-12-28T20:00:00")), /^27 dec\.? 13:05$/);
});
