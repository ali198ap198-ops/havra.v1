// Correcting when a work session started and stopped.
import type { WorkSession } from "./jobTypes.ts";

const two = (value: number) => String(value).padStart(2, "0");

/** An ISO time as a datetime-local field has it: local time, to the minute. */
export function timeInput(iso: string | null): string {
  if (!iso) return "";
  const at = new Date(iso);
  return `${at.getFullYear()}-${two(at.getMonth() + 1)}-${two(at.getDate())}T${two(at.getHours())}:${two(at.getMinutes())}`;
}

// A field that was not touched keeps its seconds.
export function typed(value: string, before: string | null): string | null {
  if (value === timeInput(before)) return before;
  const at = new Date(value);
  return value === "" || Number.isNaN(at.getTime()) ? null : at.toISOString();
}

/** Why a time is corrected, one press each; anything else is typed. */
export const TIME_REASONS = ["Glömde starta klockan", "Glömde stoppa klockan", "Fel jobb", "Telefonsamtal", "Rast"];

export type SessionTimes = { started_at: string; ended_at: string | null };
export type SessionChange = { problem: string } | { body: SessionTimes | null; seconds: number };

const DAY_MS = 24 * 60 * 60 * 1000;

/** What to send for the typed start and stop; body null when nothing is
 * changed. A running session has no stop. */
export function sessionChange(session: WorkSession, start: string, stop: string, now: number): SessionChange {
  const running = session.ended_at === null;
  const started = typed(start, session.started_at);
  const ended = running ? null : typed(stop, session.ended_at);
  if (!started) return { problem: "Ange när passet började." };
  if (!running && !ended) return { problem: "Ange när passet slutade." };
  const from = Date.parse(started);
  const to = ended ? Date.parse(ended) : now;
  if (from > now || to > now) return { problem: "Tiden kan inte ligga framåt i tiden." };
  const same = started === session.started_at && ended === session.ended_at;
  if (!same && to <= from) return { problem: "Passet måste sluta efter att det började." };
  if (!same && to - from > DAY_MS) return { problem: "Ett arbetspass kan vara högst 24 timmar. Kontrollera datumet." };
  return { body: same ? null : { started_at: started, ended_at: ended }, seconds: Math.floor((to - from) / 1000) };
}

/** Whether the backend refused the times because they run into another
 * session, which can be moved along with this one. */
export function runsIntoAnother(detail: unknown): boolean {
  return typeof detail === "string" && detail.startsWith("The time runs into the work on order ");
}

/** The sessions somebody has corrected. */
export function correctedSessions(sessions: WorkSession[]): WorkSession[] {
  return sessions.filter((session) => Boolean(session.adjusted_at));
}
