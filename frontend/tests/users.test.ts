// Run with: npm test  (node --test; Node strips the TypeScript types).
import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { emailProblem, isLastAdmin, listedUsers, passwordProblem, userErrorText, vanOf } from "../src/admin/users.ts";
import { ApiError } from "../src/api/errors.ts";
import { ROLE_DESCRIPTIONS, ROLE_PERMISSIONS, roleLabel, type UserRole } from "../src/shared/roles.ts";
import type { AppUser, StockLocation } from "../src/shared/types.ts";

const user = (id: string, role: UserRole, more: Partial<AppUser> = {}): AppUser => ({
  id, email: `${id}@firma.se`, role, tenant_id: "t1", is_active: true, ...more,
});

describe("listedUsers", () => {
  const users = [user("sara", "technician"), user("bo", "technician"), user("anna", "customer_admin"), user("kim", "office", { is_active: false })];

  it("puts the most access first, then the names in order", () => {
    assert.deepEqual(listedUsers(users, "active", "", roleLabel).map((each) => each.id), ["anna", "bo", "sara"]);
    assert.deepEqual(listedUsers(users, "inactive", "", roleLabel).map((each) => each.id), ["kim"]);
  });

  it("searches names, addresses and roles", () => {
    assert.deepEqual(listedUsers(users, "active", "TEKNIKER sa", roleLabel).map((each) => each.id), ["sara"]);
    assert.deepEqual(listedUsers(users, "active", "kim", roleLabel), []);
  });
});

describe("isLastAdmin", () => {
  it("is the only active administrator of the company", () => {
    const anna = user("anna", "customer_admin");
    const elsewhere = user("ola", "customer_admin", { tenant_id: "t2" });
    const gone = user("eva", "customer_admin", { is_active: false });
    assert.equal(isLastAdmin(anna, [anna, elsewhere, gone, user("vm", "workshop_manager")]), true);
    assert.equal(isLastAdmin(anna, [anna, user("per", "customer_admin")]), false);
    assert.equal(isLastAdmin(gone, [gone]), false);
    assert.equal(isLastAdmin(user("bo", "technician"), []), false);
  });
});

describe("vanOf", () => {
  it("finds the user's van in use", () => {
    const van = { id: "v", kind: "vehicle", technician_id: "sara", archived_at: null, name: "Bil 1" } as StockLocation;
    assert.equal(vanOf(user("sara", "technician"), [van])?.id, "v");
    assert.equal(vanOf(user("bo", "technician"), [van]), undefined);
    assert.equal(vanOf(user("sara", "technician"), [{ ...van, archived_at: "2026-01-01" }]), undefined);
  });
});

describe("a new user", () => {
  it("explains a missing, misspelled or taken address in Swedish", () => {
    const users = [user("sara", "technician"), user("kim", "office", { is_active: false })];
    assert.equal(emailProblem("ny@firma.se", users), "");
    assert.match(emailProblem(" ", users), /Skriv/);
    for (const wrong of ["ny", "ny@firma", "ny @firma.se"]) assert.match(emailProblem(wrong, users), /ser inte rätt ut/, wrong);
    assert.match(emailProblem(" Sara@Firma.se ", users), /finns redan i listan/);
    assert.match(emailProblem("kim@firma.se", users), /inaktiverad/);
  });

  it("refuses the passwords the server refuses", () => {
    assert.equal(passwordProblem("Hammare-2026-x", "ny@firma.se"), "");
    assert.match(passwordProblem("kort", "ny@firma.se"), /12 tecken/);
    assert.match(passwordProblem("ababababababab", "x@firma.se"), /för enkelt/);
    assert.match(passwordProblem("sara-hammare-2026", "Sara@firma.se"), /namnet i e-postadressen/);
  });

  it("keeps the server's own Swedish answer and replaces a list of technical ones", () => {
    assert.equal(userErrorText(new ApiError("Det finns redan ett konto med den e-postadressen.", 409, ""), "x"), "Det finns redan ett konto med den e-postadressen.");
    assert.match(userErrorText(new ApiError("body.email: value is not a valid email", 422, [{}]), "x"), /godkändes inte/);
    assert.equal(userErrorText("?", "Försök igen."), "Försök igen.");
  });
});

describe("ROLE_DESCRIPTIONS", () => {
  it("says what every role does, in one short line", () => {
    for (const role of Object.keys(ROLE_PERMISSIONS) as UserRole[]) {
      const text = ROLE_DESCRIPTIONS[role];
      assert.ok(text.length > 20 && text.length <= 95, `${role}: ${text.length}`);
    }
  });
});
