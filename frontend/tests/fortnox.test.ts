// Run with: npm test  (node --test; Node strips the TypeScript types).
import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { setupSection, setupSections } from "../src/app/navigation.ts";
import { FORTNOX_STATE, errorText, eventText } from "../src/setup/fortnox.ts";
import { DATA_TYPES } from "../src/setup/systems.ts";

describe("Fortnox", () => {
  it("says connected only when the server has a verified connection", () => {
    assert.equal(FORTNOX_STATE.not_configured.label, "Ej ansluten");
    assert.equal(FORTNOX_STATE.not_connected.label, "Ej ansluten");
    assert.equal(FORTNOX_STATE.connected.label, "Ansluten");
  });

  it("explains an error, with Fortnox's own words only when it refused", () => {
    assert.equal(errorText("refused", "Kunden finns inte"), "Fortnox sa nej. Kunden finns inte");
    assert.equal(errorText("busy", "HTTP 503"), "Fortnox svarade inte. Försök igen om en stund.");
    assert.equal(errorText(null), "");
    assert.equal(eventText({ action: "connected", error: null, detail: "Demo AB" }), "Anslöt: Demo AB");
  });

  it("is hidden from the warehouse, which has no integrations", () => {
    assert.ok(!setupSections("warehouse").includes("fortnox"));
    assert.equal(setupSection("warehouse", "fortnox"), undefined);
    assert.equal(setupSection("office", "fortnox"), "fortnox");
    assert.equal(setupSection("office", undefined), "file");
  });

  it("does not promise what is not built", () => {
    const no = DATA_TYPES.filter((type) => type.file === "no" && type.fortnox === "no").map((type) => type.name);
    assert.ok(no.includes("Servicehistorik och materialrader"));
    assert.ok(no.includes("Arbetsordrar, även öppna"));
  });
});
