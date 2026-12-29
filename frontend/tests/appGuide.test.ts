// The assistant's written answers about the app (backend app_guide.json)
// against the app itself: a renamed button, a moved page or a changed word
// fails here, so the answers cannot fall behind.
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { describe, it } from "node:test";

import { GLOSSARY } from "../src/app/help.ts";
import { OFFICE_PATHS, PATHS, maySetUp, setupSection, mayOpenOfficeView, navigationFor, warehouseTab, type OfficeView } from "../src/app/navigation.ts";
import { APP_NAME } from "../src/shared/appName.ts";
import { WORKSHOP_ROLES, can, hasOwnJobs, worksInTheField, type Permission, type UserRole } from "../src/shared/roles.ts";

type Entry = {
  id: string;
  roles?: UserRole[];
  can?: Permission[];
  who?: string;
  text?: string;
  steps?: string[];
  facts?: string[];
  page?: string;
};

const guide = JSON.parse(
  readFileSync(new URL("../../backend/app/services/assistant/app_guide.json", import.meta.url), "utf8").replaceAll("{app}", APP_NAME),
) as { groups: { name: string; entries: Entry[] }[]; words: [string, string][] };
const entries = guide.groups.flatMap((group) => group.entries);

/** Everything written in the app, except the help panel's own texts. */
function appSource(): string {
  const root = new URL("../src/", import.meta.url);
  return readdirSync(root, { recursive: true, encoding: "utf8" })
    .filter((file) => /\.tsx?$/.test(file) && !file.endsWith("app/help.ts"))
    .map((file) => readFileSync(new URL(file, root), "utf8"))
    .join(" ")
    .replace(/\s+/g, " ");
}

function mayUse(entry: Entry, role: UserRole): boolean {
  if (entry.roles) return entry.roles.includes(role);
  return !entry.can || entry.can.some((permission) => can(role, permission));
}

/** The same conditions as in AppRoutes.tsx. */
function mayOpen(role: UserRole, page: string): boolean {
  if (page === PATHS.myJobs || page === PATHS.phoneCall) return hasOwnJobs(role);
  if (page === PATHS.myTime) return hasOwnJobs(role) || can(role, "manage_work_orders");
  if (page === PATHS.setup || page.startsWith(`${PATHS.setup}/`))
    return maySetUp(role) && setupSection(role, page.split("/")[2]) !== undefined;
  if (page.startsWith(PATHS.warehouse)) return warehouseTab(page.split("/")[2]) !== null;
  if (page === PATHS.settings) return true;
  if (page === PATHS.prices) return can(role, "invoice");
  if (page === PATHS.serviceTemplates) return can(role, "invoice");
  if (page === PATHS.company) return can(role, "manage_company");
  const view = (Object.keys(OFFICE_PATHS) as OfficeView[]).find((each) => OFFICE_PATHS[each] === page);
  return view ? mayOpenOfficeView(role, view) : navigationFor(role).some((item) => item.path === page);
}

describe("the assistant's answers about the app", () => {
  it("names only buttons and headings that exist", () => {
    const source = appSource();
    for (const entry of entries) {
      const texts = [entry.text, entry.who, ...(entry.steps ?? []), ...(entry.facts ?? [])].join(" ");
      for (const [, label] of texts.matchAll(/”([^”]+)”/g)) {
        assert.ok(source.includes(label ?? ""), `${entry.id}: ”${label}” finns inte i appen`);
      }
    }
  });

  it("links to a page every role that gets the answer may open", () => {
    for (const entry of entries) {
      for (const role of WORKSHOP_ROLES) {
        if (!entry.page || !can(role, "use_ai") || !mayUse(entry, role)) continue;
        const page = entry.page === "@jobs" ? (worksInTheField(role) ? PATHS.myJobs : PATHS.workOrders) : entry.page;
        assert.ok(mayOpen(role, page), `${entry.id}: ${role} kommer inte åt ${page}`);
      }
    }
  });

  it("explains the words like the help panel", () => {
    assert.deepEqual(guide.words, GLOSSARY);
  });
});
