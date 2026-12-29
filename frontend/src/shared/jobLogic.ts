// Pure helpers for the job flow, tested in tests/jobs.test.ts.

import type { BackorderStatus, Campaign, ChargeKind, Job, JobDetail, PhotoKind, Priority, ReviewKind, StockPart, WorkOrderStatus, WorkSession } from "./jobTypes";
import { addDays } from "./lots.ts";
import { searchList } from "./search.ts";

export const PRIORITY_LABELS: Record<Priority, string> = {
  urgent: "Akut",
  high: "Hög",
  normal: "Normal",
  low: "Låg",
};
export const PRIORITIES: Priority[] = ["urgent", "high", "normal", "low"];

/** Lists flag only what needs attention: urgent and high. Low and normal
 * are shown on the job itself. */
export function flagsPriority(priority: Priority): boolean {
  return priority === "urgent" || priority === "high";
}
const PRIORITY_RANK: Record<Priority, number> = { urgent: 0, high: 1, normal: 2, low: 3 };

export const CHARGE_LABELS: Record<ChargeKind, string> = {
  travel_time: "Restid",
  callout: "Framkörning",
  mileage: "Milersättning",
  external: "Legoarbete",
};
export const CHARGE_UNITS: Record<ChargeKind, string> = { travel_time: "h", callout: "st", mileage: "km", external: "st" };
// What the technician picks from; supplier's work comes from its invoice.
export const CHARGE_KINDS: ChargeKind[] = ["travel_time", "callout", "mileage"];
// As the backend checks them: most on one row, and the step.
const CHARGE_LIMITS: Record<ChargeKind, number> = { travel_time: 24, callout: 10, mileage: 5000, external: 1000 };
const CHARGE_STEP_TEXT: Record<ChargeKind, string> = {
  travel_time: "Ange restiden i kvartar, t.ex. 1,25.",
  callout: "Ange ett heltal.",
  mileage: "Ange kilometer med högst en decimal.",
  external: "Ange ett heltal.",
};

export const PHOTO_KIND_LABELS: Record<PhotoKind, string> = {
  damage: "Skada",
  nameplate: "Typskylt",
  finished: "Färdigt arbete",
  other: "Övrigt",
};
export const PHOTO_KINDS: PhotoKind[] = ["damage", "nameplate", "finished", "other"];

/** Where a photo's file is served (with the session; it is not public). */
export function photoPath(photo: { work_order_id: string; id: string }): string {
  return `/workshop/work-orders/${photo.work_order_id}/photos/${photo.id}`;
}

export const STATUS_LABELS: Record<WorkOrderStatus, string> = {
  open: "Ny",
  in_progress: "Pågår",
  paused: "Pausad",
  completed: "Klar för granskning",
  invoiced: "Fakturerad",
  no_charge: "Avslutad utan faktura",
};

// Where a job is, for the lists and the job itself. "planned" is a new job
// with a day or a technician; "returned" waits for the technician to add
// what the office asked for; "approved" may be invoiced.
export type JobStage = "new" | "planned" | "in_progress" | "paused" | "returned" | "review" | "approved" | "invoiced" | "no_charge";

export const STAGE_LABELS: Record<JobStage, string> = {
  new: "Ny",
  planned: "Planerad",
  in_progress: "Pågår",
  paused: "Pausad",
  returned: "Behöver komplettering",
  review: "Klar för granskning",
  approved: "Klar för fakturering",
  invoiced: "Fakturerad",
  no_charge: "Avslutad utan faktura",
};

export function jobStage(
  job: Pick<Job, "status" | "assigned_to" | "planned_date" | "approved_at" | "returned_at">,
): JobStage {
  if (job.status === "completed") return job.approved_at ? "approved" : "review";
  if (job.status === "invoiced" || job.status === "no_charge") return job.status;
  if (job.returned_at) return "returned";
  if (job.status === "open") return job.assigned_to || job.planned_date ? "planned" : "new";
  return job.status;
}

export const REVIEW_LABELS: Record<ReviewKind, string> = {
  submitted: "Skickad till kontoret",
  returned: "Komplettering begärd",
  approved: "Godkänd för fakturering",
  approval_withdrawn: "Godkännandet är borta, granskas igen",
  reopened: "Öppnad igen",
  invoice_corrected: "Fakturan rättas",
};

/** What the technician should look at before sending the job to the office.
 * None of it stops the job from being sent. */
export function missingBeforeSubmit(
  detail: Pick<JobDetail, "work_order" | "lines" | "charges" | "photos" | "backorders">,
  seconds: number,
  workText: string,
  queuedPhotos = 0,
): string[] {
  const missing: string[] = [];
  if (!workText.trim()) missing.push("Det står inget under Utfört arbete.");
  if (seconds < 60) missing.push("Ingen arbetstid är registrerad.");
  if (detail.lines.length === 0) missing.push("Inga artiklar är tillagda.");
  if (detail.photos.length + queuedPhotos === 0) missing.push("Inga foton är tagna.");
  if ((detail.backorders ?? []).some((line) => line.status === "to_order" || line.status === "ordered"))
    missing.push("En orderlagd del har inte kommit.");
  return missing;
}

// A clock that has run this long without a pause was probably forgotten
// (LONG_SESSION in the backend, which asks the office about it).
export const LONG_CLOCK_SECONDS = 12 * 3600;

/** Seconds of the longest stretch without a pause, when it was probably
 * forgotten; else null. `running`: the seconds of the clock now running. */
export function forgottenClock(sessions: Pick<WorkSession, "seconds" | "started_at" | "ended_at">[], running: number): number | null {
  const finished = sessions.filter((each) => each.started_at && each.ended_at).map((each) => each.seconds);
  const longest = Math.max(running, 0, ...finished);
  return longest > LONG_CLOCK_SECONDS ? longest : null;
}

/** "Klockan har gått 26,4 h i sträck." */
export function forgottenClockText(seconds: number): string {
  return `Klockan har gått ${formatHours(Math.round(seconds / 360) / 10)} i sträck.`;
}

export const BACKORDER_LABELS: Record<BackorderStatus, string> = {
  to_order: "Ska beställas",
  ordered: "Orderlagd",
  received: "Framme",
  cancelled: "Avbeställd",
};

export function isClosed(status: WorkOrderStatus): boolean {
  return status === "completed" || status === "invoiced" || status === "no_charge";
}

/** What the invoice waits for: "leverantörsfaktura och delar"; null when
 * nothing holds it. */
export function waitsFor(job: Pick<Job, "open_holds" | "open_backorders">): string | null {
  const reasons = [(job.open_holds ?? 0) > 0 && "leverantörsfaktura", (job.open_backorders ?? 0) > 0 && "delar"].filter(Boolean);
  return reasons.length > 0 ? reasons.join(" och ") : null;
}

/** Whether opening the job starts its clock: a new job of the user's own,
 * planned for today, late or without a day, and no other clock running.
 * A paused job is continued with a press, since it was paused on purpose. */
export function startsWhenOpened(
  job: Pick<Job, "id" | "status" | "assigned_to" | "planned_date" | "timer_started_at">,
  others: Pick<Job, "id" | "assigned_to" | "timer_started_at">[],
  userId: string,
  today: string,
): boolean {
  if (job.status !== "open" || job.assigned_to !== userId || job.timer_started_at) return false;
  if (job.planned_date !== null && job.planned_date > today) return false;
  return !others.some((other) => other.id !== job.id && other.assigned_to === userId && other.timer_started_at);
}

/** The campaigns an order created that day can have, best first. */
export function campaignsFor(campaigns: Campaign[], createdOn: string): Campaign[] {
  return campaigns
    .filter((each) => !each.archived_at && each.starts_on <= createdOn && createdOn <= each.ends_on)
    .sort((a, b) => Number(b.percent) - Number(a.percent));
}

/** "10 % på timmar och artiklar". */
export function campaignText(campaign: Pick<Campaign, "percent" | "on_labor" | "on_parts">): string {
  const on = [campaign.on_labor && "timmar", campaign.on_parts && "artiklar"].filter(Boolean).join(" och ");
  return `${Number(campaign.percent).toLocaleString("sv-SE")} % på ${on}`;
}

/** Worked seconds: finished intervals plus the running one. */
export function elapsedSeconds(job: Pick<Job, "worked_seconds" | "timer_started_at">, now: number): number {
  let seconds = job.worked_seconds ?? 0;
  if (job.timer_started_at) {
    seconds += Math.max(0, Math.floor((now - Date.parse(job.timer_started_at)) / 1000));
  }
  return seconds;
}

/** 3725 -> "01:02:05". */
export function formatClock(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(Math.floor(s / 3600))}:${pad(Math.floor(s / 60) % 60)}:${pad(s % 60)}`;
}

/** Hours to bill, as the backend counts them: every started quarter, and
 * nothing when no time was worked. */
export function billableHours(seconds: number): number {
  return Math.ceil(Math.max(0, seconds) / 900) / 4;
}

/** "1.25" -> "1,25 h"; numbers as Swedish decimals. */
export function formatHours(hours: string | number | null): string {
  if (hours === null || hours === "") return "–";
  const value = Number(hours);
  return `${value.toLocaleString("sv-SE", { maximumFractionDigits: 2 })} h`;
}

/** "1450.00" -> "1 450 kr" (no decimals when there are none). */
export function formatMoney(amount: string | number | null | undefined): string {
  if (amount === null || amount === undefined) return "–";
  const value = Number(amount);
  return `${value.toLocaleString("sv-SE", {
    minimumFractionDigits: Number.isInteger(value) ? 0 : 2,
    maximumFractionDigits: 2,
  })} kr`;
}

function normalize(value: string): string {
  return value.trim().toUpperCase();
}

export type CodeMatch = {
  part: StockPart;
  // Units one scan means: a package barcode's factor, otherwise 1.
  quantity: number;
  // The package the code is printed on, if any ("kartong").
  package: string | null;
};

/**
 * The part a scanned or typed code identifies exactly: a barcode (with its
 * package factor), the article number or an active alias. Null when the
 * code is not exactly one of them.
 */
export function partForCode(parts: StockPart[], code: string): CodeMatch | null {
  const q = normalize(code);
  if (!q) return null;
  for (const part of parts) {
    const barcode = (part.barcodes ?? []).find((item) => normalize(item.code) === q);
    if (barcode) return { part, quantity: barcode.factor, package: barcode.package };
  }
  const part = parts.find(
    (item) =>
      normalize(item.article_number) === q ||
      (item.aliases ?? []).some((alias) => normalize(alias) === q),
  );
  return part ? { part, quantity: 1, package: null } : null;
}

/**
 * Parts matching what was typed or scanned. An exact barcode, article
 * number or alias gives that part only; otherwise parts whose name,
 * number or shelf hold every word typed, best first, at most `limit`.
 */
export function findParts(parts: StockPart[], query: string, limit = 6): StockPart[] {
  const q = normalize(query);
  if (!q) return [];
  const exact = partForCode(parts, query);
  if (exact) return [exact.part];
  // Every word somewhere, in any order: "fram broms" or "4410".
  return searchList(parts, query, (part) => [part.name, part.article_number, part.location]).slice(0, limit);
}

export type JobDay = "overdue" | "today" | "upcoming" | "unplanned";

/** When the job is planned, compared with today ("2026-12-07"). */
export function jobDay(job: Pick<Job, "planned_date">, today: string): JobDay {
  if (!job.planned_date) return "unplanned";
  if (job.planned_date < today) return "overdue";
  return job.planned_date === today ? "today" : "upcoming";
}

/** Most urgent first, then the earliest day, then the order number. */
export function byUrgency(a: Job, b: Job): number {
  return (
    PRIORITY_RANK[a.priority] - PRIORITY_RANK[b.priority] ||
    (a.planned_date ?? "9999").localeCompare(b.planned_date ?? "9999") ||
    a.order_number.localeCompare(b.order_number, "sv", { numeric: true })
  );
}

/**
 * "Mina jobb": the job whose clock runs, what the office sent back, what is planned for today (and
 * late), what comes later, the rest of mine without a day, free jobs, and
 * the last ones done.
 */
export function myJobs(
  jobs: Job[],
  userId: string,
  today: string,
): { running: Job[]; returned: Job[]; today: Job[]; upcoming: Job[]; unplanned: Job[]; free: Job[]; done: Job[] } {
  const open = jobs.filter((j) => !isClosed(j.status));
  const own = open.filter((j) => j.assigned_to === userId && !j.timer_started_at);
  // Sent back by the office: shown by themselves, whatever their day is.
  const mine = own.filter((j) => !j.returned_at);
  const day = (j: Job) => jobDay(j, today);
  return {
    running: open.filter((j) => j.assigned_to === userId && j.timer_started_at).sort(byUrgency),
    returned: own.filter((j) => j.returned_at).sort(byUrgency),
    today: mine.filter((j) => day(j) === "today" || day(j) === "overdue").sort(byUrgency),
    upcoming: mine
      .filter((j) => day(j) === "upcoming")
      .sort((a, b) => (a.planned_date ?? "").localeCompare(b.planned_date ?? "") || byUrgency(a, b)),
    unplanned: mine.filter((j) => day(j) === "unplanned").sort(byUrgency),
    free: open.filter((j) => j.assigned_to === null).sort(byUrgency),
    done: jobs
      .filter((j) => j.assigned_to === userId && isClosed(j.status))
      .sort((a, b) => (b.completed_at ?? "").localeCompare(a.completed_at ?? ""))
      .slice(0, 5),
  };
}

/** "2026-12-07" -> "mån 7 dec"; "Idag" and "Imorgon" for those days. */
export function plannedDayText(planned: string, today: string): string {
  if (planned === today) return "Idag";
  if (planned === addDays(today, 1)) return "Imorgon";
  return new Date(`${planned}T12:00:00Z`).toLocaleDateString("sv-SE", {
    weekday: "short",
    day: "numeric",
    month: "short",
    timeZone: "UTC",
  });
}

/** The planned day on a job: "Planerad idag", or "Försenad, planerad tor
 * 3 dec." in red for a job still open after its day. */
export function plannedText(
  job: Pick<Job, "planned_date" | "status">,
  today: string,
): { text: string; late: boolean } | null {
  if (!job.planned_date) return null;
  const day = plannedDayText(job.planned_date, today).toLowerCase();
  const late = !isClosed(job.status) && job.planned_date < today;
  return { text: `${late ? "Försenad, planerad" : "Planerad"} ${day}`, late };
}

/**
 * A travel row's quantity as typed (comma or point), or the problem with
 * it, by the backend's rules: travel in quarter hours, whole call-outs,
 * kilometres with one decimal.
 */
export function parseChargeQuantity(kind: ChargeKind, text: string): { quantity: number } | { problem: string } {
  const value = Number(text.trim().replace(",", "."));
  if (!text.trim() || !Number.isFinite(value) || value <= 0) return { problem: "Ange ett antal större än noll." };
  if (value > CHARGE_LIMITS[kind]) {
    return { problem: `Högst ${CHARGE_LIMITS[kind]} ${CHARGE_UNITS[kind]} på en rad.` };
  }
  const step = kind === "travel_time" ? 4 : kind === "callout" || kind === "external" ? 1 : 10;
  if (Math.abs(value * step - Math.round(value * step)) > 1e-9) return { problem: CHARGE_STEP_TEXT[kind] };
  return { quantity: value };
}

/** "1.50" h -> "1,5 h"; "84.50" km -> "84,5 km". */
export function formatCharge(kind: ChargeKind, quantity: string | number): string {
  return `${Number(quantity).toLocaleString("sv-SE", { maximumFractionDigits: 2 })} ${CHARGE_UNITS[kind]}`;
}

/** Phone number for a tel: link: digits and a leading plus only. */
export function telHref(phone: string): string {
  return `tel:${phone.replace(/[^\d+]/g, "")}`;
}

export function mapsHref(address: string): string {
  return `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(address)}`;
}

/** The office's lists: what it has to act on first (review, invoice), then running, new, and the last invoiced. */
export function officeGroups(jobs: Job[]): {
  toReview: Job[];
  toInvoice: Job[];
  onHold: Job[];
  returned: Job[];
  active: Job[];
  waiting: Job[];
  invoiced: Job[];
} {
  const byNumber = (a: Job, b: Job) => a.order_number.localeCompare(b.order_number, "sv", { numeric: true });
  const done = jobs
    .filter((j) => j.status === "completed")
    .sort((a, b) => (a.completed_at ?? "").localeCompare(b.completed_at ?? ""));
  return {
    toReview: done.filter((j) => !j.approved_at),
    toInvoice: done.filter((j) => j.approved_at && !waitsFor(j)),
    // Approved, but a supplier's invoice or a part has not come.
    onHold: done.filter((j) => j.approved_at && waitsFor(j)),
    returned: jobs.filter((j) => jobStage(j) === "returned").sort(byNumber),
    active: jobs.filter((j) => (j.status === "in_progress" || j.status === "paused") && !j.returned_at).sort(byNumber),
    // Not started yet: the most urgent and earliest planned first.
    waiting: jobs.filter((j) => j.status === "open" && !j.returned_at).sort(byUrgency),
    invoiced: jobs
      .filter((j) => j.status === "invoiced")
      .sort((a, b) => (b.invoiced_at ?? "").localeCompare(a.invoiced_at ?? ""))
      .slice(0, 10),
  };
}
