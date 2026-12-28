// Where everything is: the app's addresses, the menu for each role and the
// page a role starts on. Pure, so tests/navigation.test.ts can check it.

import { WORKSHOP_ROLES, can, canManageDocuments, canManageFeedback, canManageUsers, canUseAiAssistant, canViewAuditLog, hasOwnJobs, worksInTheField, type UserRole } from "../shared/roles.ts";

export const PATHS = {
  myJobs: "/jobb",
  // A customer calls: /samtal?nummer=0701234567.
  phoneCall: "/samtal",
  workOrders: "/arbetsordrar",
  newWorkOrder: "/arbetsordrar/ny",
  // The user's own days at work.
  myTime: "/mina-tider",
  // Everyone's days, for the wages, and the work report.
  attendance: "/tidrapport",
  // The technicians' week.
  schedule: "/schema",
  registry: "/kunder",
  machines: "/maskiner",
  // Inställningar: one page in groups, and the two pages opened from it.
  settings: "/installningar",
  company: "/installningar/foretaget",
  prices: "/installningar/priser",
  pyramid: "/pyramid",
  warehouse: "/lager",
  // Lägg upp lagret: the company's own lists read in from a file.
  setup: "/lagg-upp",
  // Messages between the people in the company.
  messages: "/meddelanden",
  chat: "/ai",
  documents: "/dokumentation",
  users: "/anvandare",
  audit: "/andringslogg",
  feedback: "/feedback",
} as const;

export type NavKey = "jobs" | "myJobs" | "warehouse" | "setup" | "messages" | "chat" | "documents" | "users" | "audit" | "feedback";

export type NavItem = {
  key: NavKey;
  label: string;
  path: string;
  // Other addresses that belong to the same menu item.
  also?: readonly string[];
};

/** The address of one job: the technician's or the office's. */
export function jobPath(role: UserRole, jobId: string): string {
  return `${worksInTheField(role) ? PATHS.myJobs : PATHS.workOrders}/${encodeURIComponent(jobId)}`;
}

/** The address of one customer's page: their machines and jobs. */
export function customerPath(customerId: string): string {
  return `${PATHS.registry}/${encodeURIComponent(customerId)}`;
}

/** The address of one job on "Mina jobb", for every role that has the page. */
export function myJobPath(jobId: string): string {
  return `${PATHS.myJobs}/${encodeURIComponent(jobId)}`;
}

/** Whether the role may read in its own lists: articles (stock) or
 * customers and machines (office). */
export function maySetUp(role: UserRole): boolean {
  return WORKSHOP_ROLES.includes(role) && (can(role, "manage_parts") || can(role, "manage_registry"));
}

/** The menu: only pages the role may use, since the others answer 403.
 * Workshop data is tenant data, so a platform administrator gets none of
 * it. */
export function navigationFor(role: UserRole): NavItem[] {
  const items: NavItem[] = [];
  if (WORKSHOP_ROLES.includes(role)) {
    items.push(
      worksInTheField(role)
        ? { key: "jobs", label: "Mina jobb", path: PATHS.myJobs, also: [PATHS.phoneCall, PATHS.myTime] }
        : { key: "jobs", label: "Arbetsordrar", path: PATHS.workOrders, also: [PATHS.schedule, PATHS.attendance, PATHS.registry, PATHS.machines, PATHS.pyramid] },
    );
    // An office role that also works on jobs (the administrator) has both
    // lists, so one account can see and do everything.
    if (!worksInTheField(role) && hasOwnJobs(role)) items.push({ key: "myJobs", label: "Mina jobb", path: PATHS.myJobs, also: [PATHS.phoneCall, PATHS.myTime] });
    // The warehouse starts in the warehouse; its job list comes second.
    if (role === "warehouse") items.unshift({ key: "warehouse", label: "Lager", path: PATHS.warehouse });
    else items.push({ key: "warehouse", label: "Lager", path: PATHS.warehouse });
    if (maySetUp(role)) items.push({ key: "setup", label: "Lägg upp lagret", path: PATHS.setup });
  }
  if (WORKSHOP_ROLES.includes(role) && can(role, "send_messages")) items.push({ key: "messages", label: "Meddelanden", path: PATHS.messages });
  if (canUseAiAssistant(role)) items.push({ key: "chat", label: "AI-assistent", path: PATHS.chat });
  if (canManageDocuments(role)) items.push({ key: "documents", label: "Dokumentation", path: PATHS.documents });
  if (canManageUsers(role)) items.push({ key: "users", label: "Användare", path: PATHS.users });
  if (canViewAuditLog(role)) items.push({ key: "audit", label: "Ändringslogg", path: PATHS.audit });
  // What users sent with "Rapportera ett problem".
  if (canManageFeedback(role)) items.push({ key: "feedback", label: "Rapporterade problem", path: PATHS.feedback });
  return items;
}

/** The menu item an address belongs to. */
export function activeItem(items: NavItem[], pathname: string): NavItem | undefined {
  const within = (base: string) => pathname === base || pathname.startsWith(`${base}/`);
  return items.find((item) => within(item.path) || (item.also ?? []).some(within));
}

/** Where a user lands after signing in: the work orders for the workshop
 * roles, the AI assistant for a platform administrator. */
// The tab bar at the bottom of a phone has room for four tabs. With more
// pages, the first three stay and the fourth tab opens the full menu.
export const BOTTOM_TABS = 4;

export function bottomNavigation(items: NavItem[]): { tabs: NavItem[]; more: boolean } {
  if (items.length <= BOTTOM_TABS) return { tabs: items, more: false };
  // Lägg upp lagret is done once, at a computer: it stays under Mer.
  const daily = items.filter((item) => item.key !== "setup");
  return { tabs: daily.slice(0, BOTTOM_TABS - 1), more: true };
}

export function startPath(role: UserRole): string {
  return navigationFor(role)[0]?.path ?? PATHS.chat;
}

// The office's tabs.
export type OfficeView = "orders" | "schedule" | "time" | "new" | "registry" | "machines" | "pyramid";

export const OFFICE_PATHS: Record<OfficeView, string> = {
  orders: PATHS.workOrders,
  schedule: PATHS.schedule,
  time: PATHS.attendance,
  new: PATHS.newWorkOrder,
  registry: PATHS.registry,
  machines: PATHS.machines,
  pyramid: PATHS.pyramid,
};

/** Whether the role may open an office tab (the backend still decides what
 * can be changed there). */
export function mayOpenOfficeView(role: UserRole, view: OfficeView): boolean {
  if (!WORKSHOP_ROLES.includes(role) || worksInTheField(role)) return false;
  if (view === "new" || view === "time") return can(role, "manage_work_orders");
  if (view === "pyramid") return can(role, "manage_integrations");
  return true;
}

// The groups of Inställningar, from the top. Each is a heading on the page
// and a link in the list beside it; the company and the prices are pages of
// their own, opened from their group.
export type SettingsGroup = "account" | "app" | "company" | "users" | "stock" | "billing" | "ai" | "system" | "about";

export const SETTINGS_IDS: Record<SettingsGroup, string> = {
  account: "konto",
  app: "utseende",
  company: "foretaget",
  users: "anvandare",
  stock: "lager",
  billing: "fakturering",
  ai: "ai",
  system: "system",
  about: "om",
};

/** The groups this role has. What a role may not use is not shown at all;
 * the backend checks every change by itself. */
export function settingsGroups(role: UserRole): SettingsGroup[] {
  const workshop = WORKSHOP_ROLES.includes(role);
  const groups: SettingsGroup[] = ["account", "app"];
  if (workshop && can(role, "manage_company")) groups.push("company");
  if (canManageUsers(role)) groups.push("users");
  if (workshop && can(role, "count_stock")) groups.push("stock");
  if (workshop && can(role, "invoice")) groups.push("billing");
  if (canManageDocuments(role)) groups.push("ai");
  groups.push("system", "about");
  return groups;
}

export function settingsPath(group: SettingsGroup): string {
  return `${PATHS.settings}#${SETTINGS_IDS[group]}`;
}

// The addresses the tabs of Inställningar had before they became one page.
export const OLD_SETTINGS: Record<string, SettingsGroup> = { storlek: "app", konto: "account" };

/** The pages a user can choose to start on: the ones they work in. */
export function startChoices(role: UserRole): { path: string; label: string }[] {
  const choices = navigationFor(role)
    .filter((item) => ["jobs", "myJobs", "warehouse", "chat"].includes(item.key))
    .map(({ path, label }) => ({ path, label }));
  if (mayOpenOfficeView(role, "schedule")) choices.push({ path: PATHS.schedule, label: "Schema" });
  if (WORKSHOP_ROLES.includes(role) && can(role, "count_stock")) choices.push({ path: warehousePath("stock-counts"), label: "Inventering" });
  return choices;
}

const START_KEY = "faltkoll.start";

/** Where the app opens: the page chosen on this device when the role has
 * it, else the role's own start page. */
export function chosenStart(role: UserRole, storage: Pick<Storage, "getItem"> | undefined): string {
  let saved: string | null = null;
  try {
    saved = storage?.getItem(START_KEY) ?? null;
  } catch {
    // No storage: the role's start page.
  }
  return startChoices(role).find((choice) => choice.path === saved)?.path ?? startPath(role);
}

export function saveStart(role: UserRole, path: string, storage: Pick<Storage, "setItem" | "removeItem"> | undefined): void {
  try {
    if (path === startPath(role)) storage?.removeItem(START_KEY);
    else storage?.setItem(START_KEY, path);
  } catch {
    // No storage: nothing to remember.
  }
}

// The warehouse tabs, and their addresses under /lager.
export const WAREHOUSE_TABS = [
  "overview",
  "withdrawals",
  "work-orders",
  "parts",
  "receipts",
  "purchasing",
  "refill",
  "transfers",
  "locations",
  "stock-counts",
  "reconciliations",
] as const;
export type WarehouseTab = (typeof WAREHOUSE_TABS)[number];

const WAREHOUSE_SLUGS: Record<WarehouseTab, string> = {
  overview: "",
  withdrawals: "uttag",
  "work-orders": "arbetsordrar",
  parts: "artiklar",
  receipts: "inleverans",
  purchasing: "inkop",
  refill: "pafyllning",
  transfers: "flytt",
  locations: "platser",
  "stock-counts": "inventering",
  reconciliations: "avstamning",
};

export function warehousePath(tab: WarehouseTab): string {
  const slug = WAREHOUSE_SLUGS[tab];
  return slug ? `${PATHS.warehouse}/${slug}` : PATHS.warehouse;
}

/** The tab of /lager/<slug>; null for an address that is no tab. */
export function warehouseTab(slug: string | undefined): WarehouseTab | null {
  if (!slug) return "overview";
  return WAREHOUSE_TABS.find((tab) => WAREHOUSE_SLUGS[tab] === slug) ?? null;
}

// The Pyramid tab's sections, under /pyramid.
export const PYRAMID_SECTIONS = ["export", "import", "runs", "settings"] as const;
export type PyramidSection = (typeof PYRAMID_SECTIONS)[number];

const PYRAMID_SLUGS: Record<PyramidSection, string> = {
  export: "",
  import: "importera",
  runs: "korningar",
  settings: "installningar",
};

export function pyramidPath(section: PyramidSection): string {
  const slug = PYRAMID_SLUGS[section];
  return slug ? `${PATHS.pyramid}/${slug}` : PATHS.pyramid;
}

export function pyramidSection(slug: string | undefined): PyramidSection | null {
  if (!slug) return "export";
  return PYRAMID_SECTIONS.find((section) => PYRAMID_SLUGS[section] === slug) ?? null;
}
