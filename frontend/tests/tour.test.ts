// Run with: npm test  (node --test; Node strips the TypeScript types).
import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { PATHS, activeItem, mayOpenOfficeView, navigationFor, settingsGroups } from "../src/app/navigation.ts";
import { tourFor } from "../src/app/tour.ts";
import { WORKSHOP_ROLES } from "../src/shared/roles.ts";

describe("tourFor", () => {
  it("shows every workshop role a few pages it may open", () => {
    for (const role of WORKSHOP_ROLES) {
      const steps = tourFor(role);
      assert.ok(steps.length >= 2 && steps.length <= 6, role);
      for (const { path } of steps) {
        if (path === PATHS.company) assert.ok(settingsGroups(role).includes("company"), `${role} ${path}`);
        else assert.ok(activeItem(navigationFor(role), path), `${role} ${path}`);
        if (path === PATHS.newWorkOrder) assert.ok(mayOpenOfficeView(role, "new"), role);
      }
    }
  });

  it("has nothing to show a platform administrator", () => {
    assert.deepEqual(tourFor("platform_admin"), []);
  });
});
