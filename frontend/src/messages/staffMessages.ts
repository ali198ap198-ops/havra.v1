// Meddelanden: the threads and messages between the people in the company
// (backend/app/workshop/staff_messages.py). Pure, tested in
// tests/staffMessages.test.ts.
import { WORKSHOP_ROLES, can, roleLabel, type UserRole } from "../shared/roles.ts";
import { personName } from "../shared/utils.ts";

export const EVERYONE = "alla";
export const MESSAGE_MAX = 2000;

export type StaffMessage = {
  id: string;
  mine: boolean;
  // The sender's address.
  sender: string | null;
  text: string;
  created_at: string;
};

// "alla" or a colleague; email and role are null for "alla".
export type StaffThread = {
  key: string;
  email: string | null;
  role: UserRole | null;
  // false: the account is deactivated and gets no more messages.
  active: boolean;
  unread: number;
  last: StaffMessage | null;
};

export function maySendMessages(role: UserRole): boolean {
  return WORKSHOP_ROLES.includes(role) && can(role, "send_messages");
}

export function unreadCount(threads: StaffThread[]): number {
  return threads.reduce((sum, thread) => sum + thread.unread, 0);
}

export function threadName(thread: Pick<StaffThread, "email">): string {
  return thread.email ? personName(thread.email) : "Alla på verkstaden";
}

/** "Tekniker" under a colleague's name; nothing when the name says it. */
export function threadRole(thread: Pick<StaffThread, "email" | "role">): string {
  if (!thread.email || !thread.role) return "";
  const role = roleLabel(thread.role);
  return role === personName(thread.email) ? "" : role;
}

/** The last message in the list: "Du: Kommer strax" or "Sara: ..." for all. */
export function preview(thread: StaffThread): string {
  const last = thread.last;
  if (!last) return "";
  if (last.mine) return `Du: ${last.text}`;
  return thread.key === EVERYONE && last.sender ? `${personName(last.sender)}: ${last.text}` : last.text;
}

/** "14:05" today, else "27 dec. 14:05". */
export function messageTime(iso: string, now: Date = new Date()): string {
  const at = new Date(iso);
  const time = at.toLocaleTimeString("sv-SE", { hour: "2-digit", minute: "2-digit" });
  return at.toDateString() === now.toDateString() ? time : `${at.toLocaleDateString("sv-SE", { day: "numeric", month: "short" })} ${time}`;
}
