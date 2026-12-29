// Avvikelser: what the backend found in the stock and on the orders that
// does not add up (backend/app/workshop/deviations). Pure, so
// tests/deviations.test.ts can check it.

import { PATHS, jobPath, partPath, warehousePath } from "../app/navigation.ts";
import { can, type UserRole } from "../shared/roles.ts";

export type Severity = "critical" | "high" | "medium" | "low" | "info";
export type DeviationStatus = "open" | "investigating" | "resolved" | "dismissed";
export type MaterialDecision = "added" | "not_used" | "fixed_price" | "agreement" | "customer_supplied" | "other_order" | "rejected";
export type DeviationView = "todo" | "info" | "done";

export type Deviation = {
  id: string;
  kind: string;
  kind_title: string;
  group: string;
  title: string;
  description: string;
  severity: Severity;
  // Why it has that severity.
  reasons: string[];
  status: DeviationStatus;
  part_id: string | null;
  article_number: string | null;
  part_name: string | null;
  unit: string | null;
  work_order_id: string | null;
  order_number: string | null;
  order_status: string | null;
  machine_id: string | null;
  machine_label: string | null;
  location_id: string | null;
  location_name: string | null;
  quantity: number | null;
  // What it may be worth, never money earned.
  amount: string | null;
  amount_basis: "purchase" | "sales" | null;
  // What the order's invoice grew by when the material was added.
  confirmed_amount: string | null;
  confidence: "high" | "medium" | "low" | null;
  sources: { kind: string; id: string | null; label: string }[];
  causes: string[];
  action: string | null;
  assigned_to: string | null;
  assigned_name: string | null;
  cause: string | null;
  decision: MaterialDecision | null;
  decided_name: string | null;
  decided_at: string | null;
  created_name: string | null;
  detected_at: string;
  // Set while what it was about is no longer so.
  cleared_at: string | null;
  occurrences: number;
};

export type DeviationEvent = {
  id: string;
  kind: string;
  comment: string | null;
  details: Record<string, unknown>;
  user_name: string | null;
  created_at: string;
};

// people: those who may be given it.
export type DeviationDetail = Deviation & { events: DeviationEvent[]; people: { id: string; name: string }[] };

export type DeviationList = {
  items: Deviation[];
  total: number;
  views: Record<DeviationView, number>;
  groups: { group: string; title: string; count: number }[];
  severities: Record<Severity, number>;
  money: { possible_amount: string; added_amount: string; invoiced_amount: string } | null;
};

export const VIEW_LABELS: Record<DeviationView, string> = { todo: "Att hantera", info: "Till kännedom", done: "Avslutade" };

export const SEVERITY_LABELS: Record<Severity, string> = {
  critical: "Kritisk",
  high: "Hög",
  medium: "Medel",
  low: "Låg",
  info: "Till kännedom",
};

export const DEVIATION_STATUS_LABELS: Record<DeviationStatus, string> = {
  open: "Ny",
  investigating: "Utreds",
  resolved: "Åtgärdad",
  dismissed: "Avvisad",
};

export const DECISION_LABELS: Record<MaterialDecision, string> = {
  added: "Materialet lades till",
  not_used: "Materialet användes inte",
  fixed_price: "Ingår i fast pris",
  agreement: "Ingår i serviceavtal",
  customer_supplied: "Kunden höll med materialet",
  other_order: "Hör till en annan order",
  rejected: "Förslaget stämde inte",
};

export const CONFIDENCE_LABELS = { high: "Säkert", medium: "Troligt", low: "Osäkert" } as const;

export const EVENT_LABELS: Record<string, string> = {
  found: "Upptäckt",
  changed: "Uppgifterna ändrades",
  returned: "Tillbaka igen",
  cleared: "Stämmer nu",
  comment: "Kommentar",
  assigned: "Ansvarig",
  cause: "Orsak",
  investigating: "Utreds",
  resolved: "Åtgärdad",
  dismissed: "Avvisad",
  reopened: "Öppnad igen",
  recount: "Omräkning begärd",
  material_added: "Material tillagt på ordern",
};

// What a person can report. The rest is found by the app.
export const REPORT_KINDS: readonly { kind: string; label: string }[] = [
  { kind: "count_difference", label: "Saldot stämmer inte" },
  { kind: "wrong_location", label: "Ligger på fel plats" },
  { kind: "missed_transfer", label: "Överföring som inte registrerats" },
  { kind: "shrinkage", label: "Misstänkt svinn" },
  { kind: "wrong_article_number", label: "Felaktigt artikelnummer" },
  { kind: "replaced_article_number", label: "Ersatt artikelnummer" },
  { kind: "other", label: "Annat" },
];

/** Everyone who sees prices has the page; the backend leaves out what the
 * role may not see. */
export function maySeeDeviations(role: UserRole): boolean {
  return can(role, "view_prices");
}

/** The same rule as may_handle in the backend. */
export function mayHandle(role: UserRole, group: string): boolean {
  if (group === "billing") return can(role, "invoice");
  return can(role, "count_stock") || can(role, "manage_work_orders");
}

export const isActive = (status: DeviationStatus) => status === "open" || status === "investigating";

const VIEW_SLUGS: Record<DeviationView, string> = { todo: "", info: "kannedom", done: "avslutade" };

export type DeviationFilter = { view: DeviationView; group: string | null; severity: Severity | null; search: string; mine: boolean };

/** The filter in the page's address, so a link opens exactly its rows. */
export function readFilter(params: URLSearchParams): DeviationFilter {
  const slug = params.get("visa") ?? "";
  const severity = params.get("grad") as Severity | null;
  return {
    view: (Object.keys(VIEW_SLUGS) as DeviationView[]).find((view) => VIEW_SLUGS[view] === slug) ?? "todo",
    group: params.get("grupp"),
    severity: severity && severity in SEVERITY_LABELS ? severity : null,
    search: params.get("sok") ?? "",
    mine: params.get("mina") === "1",
  };
}

export function filterParams(filter: Partial<DeviationFilter>): Record<string, string> {
  const params: Record<string, string> = {};
  if (filter.view && VIEW_SLUGS[filter.view]) params.visa = VIEW_SLUGS[filter.view];
  if (filter.group) params.grupp = filter.group;
  if (filter.severity) params.grad = filter.severity;
  if (filter.search) params.sok = filter.search;
  if (filter.mine) params.mina = "1";
  return params;
}

/** Where the page asks for the rows. */
export function listPath(filter: DeviationFilter, limit: number): string {
  const query = new URLSearchParams({ view: filter.view, limit: String(limit) });
  if (filter.group) query.set("group", filter.group);
  if (filter.severity) query.set("severity", filter.severity);
  if (filter.search.trim()) query.set("search", filter.search.trim());
  if (filter.mine) query.set("mine", "true");
  return `/workshop/deviations?${query.toString()}`;
}

export function deviationPath(id: string, filter: Partial<DeviationFilter> = {}): string {
  const query = new URLSearchParams(filterParams(filter)).toString();
  return `${PATHS.deviations}/${encodeURIComponent(id)}${query ? `?${query}` : ""}`;
}

/** Where a source of the deviation is opened; null when it has no page. */
export function sourcePath(source: { kind: string; id: string | null }, role: UserRole): string | null {
  if (!source.id) return null;
  if (source.kind === "part") return partPath(source.id);
  if (source.kind === "work_order") return can(role, "manage_parts") && !can(role, "manage_work_orders") ? null : jobPath(role, source.id);
  if (source.kind === "stock_count") return `${warehousePath("stock-counts")}?inventering=${encodeURIComponent(source.id)}`;
  if (source.kind === "reconciliation") return warehousePath("reconciliations");
  return null;
}

/** What an event says besides who and when. */
export function eventText(event: DeviationEvent, causes: Record<string, string>): string {
  const { details } = event;
  if (event.kind === "assigned") return typeof details.to === "string" ? details.to : "Ingen";
  if (event.kind === "cause") return typeof details.cause === "string" ? (causes[details.cause] ?? "") : "Borttagen";
  if (event.kind === "material_added") return `${String(details.article_number ?? "")}, ${details.charged === false ? "utan debitering" : "debiteras"}`;
  if (typeof details.decision === "string") return DECISION_LABELS[details.decision as MaterialDecision] ?? "";
  return "";
}
