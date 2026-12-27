// Attendance: clocking in and out and breaks (GET /workshop/attendance/...,
// backend/app/workshop/attendance_service.py). Apart from the clock on the
// jobs. Pure and tested (tests/attendance.test.ts).
import type { QueueEntry } from "../offline/queue.ts";
import { addDays } from "./lots.ts";
import { typed, timeInput } from "./sessionTimes.ts";

export type AttendanceAction = "in" | "break" | "resume" | "out";
export type BreakTimes = { started_at: string; ended_at: string | null };
export type DayTimes = { started_at: string; ended_at: string | null; breaks: BreakTimes[] };
export type DayFlag = "forgotten" | "long" | "no_break";

export type WorkDay = DayTimes & {
  id: string;
  user_id: string;
  date: string;
  break_seconds: number;
  present_seconds: number;
  job_seconds: number;
  flags: DayFlag[];
  // What the clock said, once somebody has corrected the day.
  clocked: DayTimes | null;
  adjusted_at: string | null;
  adjusted_by: string | null;
  added_by: string | null;
  adjust_reason?: string | null;
};

export type MyAttendance = { day: WorkDay | null; report_enabled: boolean };
export type AttendanceList = { people: { id: string; email: string }[]; days: WorkDay[] };

export type ReportRow = {
  user_id: string;
  email: string;
  present_seconds: number;
  job_seconds: number;
  other_seconds: number;
  unclocked_job_seconds: number;
  unfinished_days: number;
  job_share: number | null;
  jobs_done: number;
  billed_hours: string;
  done_seconds: number;
  follow_up: boolean;
};
export type StaffReport = { enabled: boolean; people: ReportRow[] };

export const FLAG_LABELS: Record<DayFlag, string> = {
  forgotten: "Utstämpling saknas",
  long: "Över 12 timmar",
  no_break: "Ingen rast stämplad",
};

export const CLOCK_PATH = "/workshop/attendance/clock";
// As the backend: a day open longer than this was never clocked out.
const FORGOTTEN_MS = 16 * 60 * 60 * 1000;

export function daysPath(from: string, to: string, own = false): string {
  return `/workshop/attendance/days?from=${from}&to=${to}${own ? "&own=true" : ""}`;
}

export function reportPath(from: string, to: string, own = false): string {
  return `/workshop/attendance/report?from=${from}&to=${to}${own ? "&own=true" : ""}`;
}

export function clockText(iso: string): string {
  return new Date(iso).toLocaleTimeString("sv-SE", { hour: "2-digit", minute: "2-digit" });
}

/** 27000 -> "7 h 30 min", 1500 -> "25 min". */
export function durationText(seconds: number): string {
  const minutes = Math.round(Math.max(0, seconds) / 60);
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  if (hours === 0) return `${rest} min`;
  return rest === 0 ? `${hours} h` : `${hours} h ${rest} min`;
}

export function openBreak(day: DayTimes | null | undefined): BreakTimes | null {
  return day?.breaks.find((each) => each.ended_at === null) ?? null;
}

/** Seconds at work up to now, without breaks. */
export function presentSeconds(day: DayTimes, now: number): number {
  const end = day.ended_at ? Date.parse(day.ended_at) : now;
  const breaks = day.breaks.reduce(
    (sum, each) => sum + Math.max(0, (each.ended_at ? Date.parse(each.ended_at) : end) - Date.parse(each.started_at)),
    0,
  );
  return Math.max(0, Math.floor((end - Date.parse(day.started_at) - breaks) / 1000));
}

export function isForgotten(day: DayTimes, now: number): boolean {
  return day.ended_at === null && now - Date.parse(day.started_at) > FORGOTTEN_MS;
}

/** What a queued press of the clock does; null for other changes. */
export function attendanceAction(entry: QueueEntry): AttendanceAction | null {
  if (entry.kind !== "attendance" || entry.body.kind !== "json") return null;
  return ((entry.body.json as { action?: AttendanceAction } | null)?.action ?? null);
}

function pressedAt(entry: QueueEntry): string {
  const at = entry.body.kind === "json" ? (entry.body.json as { at?: string } | null)?.at : undefined;
  return at ?? new Date(entry.createdAt).toISOString();
}

/** The open day with the phone's waiting presses on top. */
export function projectDay(day: DayTimes | null, entries: QueueEntry[]): DayTimes | null {
  let current: DayTimes | null = day;
  for (const entry of entries) {
    const action = attendanceAction(entry);
    if (!action || entry.state !== "pending") continue;
    const at = pressedAt(entry);
    if (action === "in") current ??= { started_at: at, ended_at: null, breaks: [] };
    else if (current && action === "out") current = null;
    else if (current && action === "break" && !openBreak(current)) {
      current = { ...current, breaks: [...current.breaks, { started_at: at, ended_at: null }] };
    } else if (current && action === "resume") {
      current = { ...current, breaks: current.breaks.map((each) => (each.ended_at ? each : { ...each, ended_at: at })) };
    }
  }
  return current;
}

/** A person's state now, for the schedule: "Inne sedan 07:02". */
export function statusNow(day: DayTimes | undefined, now: number): { text: string; state: "in" | "break" | "out" } {
  if (!day || day.ended_at) return { text: day?.ended_at ? `Gick ${clockText(day.ended_at)}` : "Inte inne", state: "out" };
  if (isForgotten(day, now)) return { text: "Utstämpling saknas", state: "out" };
  const rest = openBreak(day);
  return rest
    ? { text: `Rast sedan ${clockText(rest.started_at)}`, state: "break" }
    : { text: `Inne sedan ${clockText(day.started_at)}`, state: "in" };
}

/** "07:02–16:05", or "07:02–" for a day still open. */
export function daySpan(day: DayTimes): string {
  return `${clockText(day.started_at)}–${day.ended_at ? clockText(day.ended_at) : ""}`;
}

/** "rast 11:30–12:00, 14:00–14:10"; empty without breaks. */
export function breaksText(day: DayTimes): string {
  if (day.breaks.length === 0) return "";
  return `rast ${day.breaks.map((each) => `${clockText(each.started_at)}–${each.ended_at ? clockText(each.ended_at) : ""}`).join(", ")}`;
}

/** The person's open day, and else their latest one that day. */
export function dayOf(days: WorkDay[], userId: string, date: string): WorkDay | undefined {
  const mine = days.filter((day) => day.user_id === userId && day.date === date);
  return mine.find((day) => day.ended_at === null) ?? mine[mine.length - 1];
}

/** Now, for the schedule: an open day also when it began yesterday. */
export function currentDay(days: WorkDay[], userId: string, today: string): WorkDay | undefined {
  return days.find((day) => day.user_id === userId && day.ended_at === null) ?? dayOf(days, userId, today);
}

export function sumDays(days: WorkDay[]): { present: number; job: number; other: number } {
  const present = days.reduce((sum, day) => sum + day.present_seconds, 0);
  const job = days.reduce((sum, day) => sum + day.job_seconds, 0);
  return { present, job, other: present - job };
}

export type DayForm = { start: string; stop: string; breaks: { start: string; stop: string }[] };

export function dayForm(day: DayTimes | null, date: string): DayForm {
  if (!day) return { start: `${date}T07:00`, stop: `${date}T16:00`, breaks: [{ start: `${date}T12:00`, stop: `${date}T12:30` }] };
  return {
    start: timeInput(day.started_at),
    stop: timeInput(day.ended_at),
    breaks: day.breaks.map((each) => ({ start: timeInput(each.started_at), stop: timeInput(each.ended_at) })),
  };
}

/** The times to send, or what is wrong with them, by the backend's rules.
 * A field that was not touched keeps its seconds. */
export function dayChange(before: DayTimes | null, form: DayForm, now: number): { body: DayTimes } | { problem: string } {
  const kept = [before?.started_at, before?.ended_at, ...(before?.breaks ?? []).flatMap((each) => [each.started_at, each.ended_at])]
    .filter((each): each is string => Boolean(each));
  const time = (value: string) => typed(value, kept.find((each) => timeInput(each) === value) ?? null);
  const started = time(form.start);
  const ended = time(form.stop);
  const mayStayOpen = before !== null && before.ended_at === null;
  if (!started) return { problem: "Ange när dagen började." };
  if (!ended && (!mayStayOpen || form.stop)) return { problem: "Ange när dagen slutade." };
  const from = Date.parse(started);
  const to = ended ? Date.parse(ended) : now;
  if (from > now || to > now) return { problem: "Tiden kan inte ligga framåt i tiden." };
  if (to <= from) return { problem: "Dagen måste sluta efter att den började." };
  if (ended && to - from > 24 * 60 * 60 * 1000) return { problem: "En arbetsdag kan vara högst 24 timmar. Kontrollera datumet." };
  const breaks: BreakTimes[] = [];
  for (const each of form.breaks) {
    const start = time(each.start);
    const stop = time(each.stop);
    if (!start || (!stop && (ended !== null || each.stop))) return { problem: "Ange när rasten började och slutade." };
    breaks.push({ started_at: start, ended_at: stop });
  }
  breaks.sort((a, b) => Date.parse(a.started_at) - Date.parse(b.started_at));
  let previous = from;
  for (const [index, each] of breaks.entries()) {
    const stop = each.ended_at ? Date.parse(each.ended_at) : to;
    const last = index === breaks.length - 1;
    if (Date.parse(each.started_at) < previous || stop < Date.parse(each.started_at) || stop > to || (!each.ended_at && !last)) {
      return { problem: "Rasterna måste ligga inom dagen och får inte gå i varandra." };
    }
    previous = stop;
  }
  return { body: { started_at: started, ended_at: ended, breaks } };
}

/** The four weeks that end with the week starting `monday`. */
export function fourWeeks(monday: string): { from: string; to: string } {
  return { from: addDays(monday, -21), to: addDays(monday, 6) };
}

/** 0.634 -> "63 %"; "–" without attendance. */
export function shareText(share: number | null): string {
  return share === null ? "–" : `${Math.round(share * 100)} %`;
}

/** "7,5 h debiterat av 8,2 h klockat" on finished jobs. */
export function billedText(row: Pick<ReportRow, "billed_hours" | "done_seconds" | "jobs_done">): string {
  if (row.jobs_done === 0) return "–";
  const hours = (value: number) => value.toLocaleString("sv-SE", { maximumFractionDigits: 1 });
  return `${hours(Number(row.billed_hours))} h av ${hours(row.done_seconds / 3600)} h`;
}
