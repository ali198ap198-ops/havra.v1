// Run with: npm test  (node --test; Node strips the TypeScript types).
import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  OFFICE_PATHS,
  OLD_SETTINGS,
  PATHS,
  PYRAMID_SECTIONS,
  SETTINGS_IDS,
  WAREHOUSE_MENU,
  WAREHOUSE_TABS,
  activeItem,
  bottomNavigation,
  chosenStart,
  jobPath,
  mayOpenOfficeView,
  myJobPath,
  navigationFor,
  pyramidPath,
  pyramidSection,
  saveStart,
  settingsGroups,
  settingsPath,
  startChoices,
  startPath,
  warehouseMenuItem,
  warehousePath,
  warehouseTab,
} from "../src/app/navigation.ts";
import { ROLE_PERMISSIONS, type UserRole } from "../src/shared/roles.ts";

const ALL_ROLES = Object.keys(ROLE_PERMISSIONS) as UserRole[];
const labels = (role: UserRole) => navigationFor(role).map((item) => item.label);

describe("navigationFor", () => {
  it("gives each role only the pages it may use", () => {
    assert.deepEqual(labels("technician"), ["Mina jobb", "Lager", "Meddelanden", "AI-assistent"]);
    assert.deepEqual(labels("warehouse"), ["Lager", "Importera lagerdata", "Mina jobb", "Meddelanden", "Avvikelser", "AI-assistent"]);
    assert.deepEqual(labels("office"), ["Lager", "Importera lagerdata", "Arbetsordrar", "Meddelanden", "Avvikelser", "AI-assistent"]);
    assert.deepEqual(labels("viewer"), ["Lager", "Arbetsordrar", "Avvikelser"]);
    // The administrator has everything: the office's list and "Mina jobb".
    assert.deepEqual(labels("customer_admin"), ["Lager", "Importera lagerdata", "Arbetsordrar", "Mina jobb", "Meddelanden", "Avvikelser", "AI-assistent", "Dokumentation", "Användare", "Ändringslogg", "Rapporterade problem"]);
    // The workshop manager leads everything but sees no audit log or problem reports.
    assert.deepEqual(labels("workshop_manager"), ["Lager", "Importera lagerdata", "Arbetsordrar", "Mina jobb", "Meddelanden", "Avvikelser", "AI-assistent", "Dokumentation", "Användare"]);
    // No workshop data for a platform administrator.
    assert.deepEqual(labels("platform_admin"), ["AI-assistent", "Dokumentation", "Användare", "Ändringslogg", "Rapporterade problem"]);
  });

  it("starts on the warehouse, except the technician, the office and a platform administrator", () => {
    for (const role of ALL_ROLES) {
      const expected = role === "platform_admin" ? PATHS.chat : role === "technician" ? PATHS.myJobs : role === "office" ? PATHS.workOrders : PATHS.warehouse;
      assert.equal(startPath(role), expected, role);
    }
  });

  it("finds the menu item of an address, also for the office's other tabs", () => {
    const office = navigationFor("office");
    assert.equal(activeItem(office, "/arbetsordrar/abc")?.key, "jobs");
    assert.equal(activeItem(office, "/pyramid/korningar")?.key, "jobs");
    assert.equal(activeItem(office, "/kunder")?.key, "jobs");
    assert.equal(activeItem(office, "/maskiner")?.key, "jobs");
    assert.equal(activeItem(office, "/lager/artiklar")?.key, "warehouse");
    const admin = navigationFor("customer_admin");
    assert.equal(activeItem(admin, "/arbetsordrar/abc")?.key, "jobs");
    assert.equal(activeItem(admin, "/jobb/abc")?.key, "myJobs");
    // A prefix of another word is not the same page.
    assert.equal(activeItem(office, "/lagerlista"), undefined);
    assert.equal(activeItem(office, "/okand"), undefined);
  });
});

describe("bottomNavigation", () => {
  it("shows every page when four or fewer fit", () => {
    const tech = navigationFor("technician");
    assert.deepEqual(bottomNavigation(tech), { tabs: tech, more: false });
  });

  it("keeps three pages and a Mer tab when the admin has more", () => {
    const admin = navigationFor("customer_admin");
    assert.ok(admin.length > 4);
    const bottom = bottomNavigation(admin);
    assert.equal(bottom.more, true);
    assert.deepEqual(bottom.tabs.map((item) => item.key), ["warehouse", "jobs", "myJobs"]);
    // The office reads its messages on the phone more often than it sets up the stock.
    assert.deepEqual(
      bottomNavigation(navigationFor("office")).tabs.map((item) => item.key),
      ["warehouse", "jobs", "messages"],
    );
  });
});

describe("the warehouse menu", () => {
  it("lists every page once, so nothing is hidden", () => {
    const listed = WAREHOUSE_MENU.flatMap((group) => group.items.map((item) => item.tab));
    assert.deepEqual([...listed].sort(), [...WAREHOUSE_TABS].sort());
    assert.equal(listed[0], "overview");
    assert.equal(warehouseMenuItem("stock-counts").label, "Inventering");
  });
});

describe("addresses", () => {
  it("opens a job where the role works on it", () => {
    assert.equal(jobPath("technician", "j 1"), "/jobb/j%201");
    assert.equal(jobPath("office", "j1"), "/arbetsordrar/j1");
    assert.equal(jobPath("customer_admin", "j1"), "/arbetsordrar/j1");
    assert.equal(myJobPath("j 1"), "/jobb/j%201");
  });

  it("lets only the office roles open the office's tabs", () => {
    assert.equal(mayOpenOfficeView("technician", "orders"), false);
    assert.equal(mayOpenOfficeView("platform_admin", "orders"), false);
    assert.equal(mayOpenOfficeView("viewer", "orders"), true);
    assert.equal(mayOpenOfficeView("viewer", "new"), false);
    assert.equal(mayOpenOfficeView("viewer", "pyramid"), false);
    assert.equal(mayOpenOfficeView("office", "pyramid"), true);
    assert.equal(mayOpenOfficeView("office", "new"), true);
    assert.deepEqual(Object.values(OFFICE_PATHS), ["/arbetsordrar", "/schema", "/tidrapport", "/arbetsordrar/ny", "/kunder", "/maskiner", "/pyramid"]);
  });

  it("shows each role only its own groups of Inställningar", () => {
    const everyone = ["account", "app", "system", "about"];
    assert.deepEqual(settingsGroups("customer_admin"), ["account", "app", "company", "users", "stock", "billing", "ai", "system", "about"]);
    // The workshop manager leads all of it; the audit log inside "system" is
    // the administrator's (canViewAuditLog).
    assert.deepEqual(settingsGroups("workshop_manager"), settingsGroups("customer_admin"));
    assert.deepEqual(settingsGroups("office"), ["account", "app", "billing", "system", "about"]);
    assert.deepEqual(settingsGroups("warehouse"), ["account", "app", "stock", "system", "about"]);
    assert.deepEqual(settingsGroups("technician"), everyone);
    assert.deepEqual(settingsGroups("viewer"), everyone);
    // No workshop data for a platform administrator.
    assert.deepEqual(settingsGroups("platform_admin"), ["account", "app", "users", "ai", "system", "about"]);
  });

  it("keeps the old addresses of Inställningar", () => {
    assert.equal(settingsPath("account"), "/installningar#konto");
    assert.deepEqual(OLD_SETTINGS, { storlek: "app", konto: "account" });
    assert.equal(new Set(Object.values(SETTINGS_IDS)).size, Object.keys(SETTINGS_IDS).length);
  });

  it("gives every warehouse tab and Pyramid section an address that leads back to it", () => {
    for (const tab of WAREHOUSE_TABS) {
      const slug = warehousePath(tab).split("/")[2];
      assert.equal(warehouseTab(slug), tab);
    }
    assert.equal(warehousePath("overview"), "/lager");
    assert.equal(warehousePath("stock-counts"), "/lager/inventering");
    assert.equal(warehouseTab("finns-inte"), null);
    for (const section of PYRAMID_SECTIONS) {
      assert.equal(pyramidSection(pyramidPath(section).split("/")[2]), section);
    }
    assert.equal(pyramidPath("runs"), "/pyramid/korningar");
    assert.equal(pyramidSection("x"), null);
  });
});

describe("the chosen start page", () => {
  const memory = (saved: Record<string, string> = {}) => ({
    getItem: (key: string) => saved[key] ?? null,
    setItem: (key: string, value: string) => void (saved[key] = value),
    removeItem: (key: string) => void delete saved[key],
  });

  it("opens the role's own page until another is chosen", () => {
    const store = memory();
    assert.equal(chosenStart("office", store), PATHS.workOrders);
    saveStart("office", PATHS.schedule, store);
    assert.equal(chosenStart("office", store), PATHS.schedule);
    saveStart("office", PATHS.workOrders, store);
    assert.equal(store.getItem("faltkoll.start"), null);
  });

  it("never opens a page the role does not have", () => {
    const store = memory({ "faltkoll.start": PATHS.schedule });
    assert.equal(chosenStart("technician", store), PATHS.myJobs);
    assert.equal(chosenStart("technician", memory({ "faltkoll.start": PATHS.users })), PATHS.myJobs);
    assert.equal(chosenStart("office", undefined), PATHS.workOrders);
    for (const role of ALL_ROLES) assert.ok(startChoices(role).some((choice) => choice.path === startPath(role)), role);
  });
});
