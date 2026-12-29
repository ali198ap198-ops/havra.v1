// Run with: npm test  (node --test; Node strips the TypeScript types).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";

import {
  REPORT_KINDS,
  deviationPath,
  eventText,
  filterParams,
  listPath,
  mayHandle,
  maySeeDeviations,
  readFilter,
  sourcePath,
  type DeviationEvent,
  type DeviationFilter,
} from "../src/deviations/deviations.ts";

const kinds = readFileSync(new URL("../../backend/app/workshop/deviations/kinds.py", import.meta.url), "utf8");
const everything: DeviationFilter = { view: "todo", group: null, severity: null, search: "", mine: false };

describe("the deviations page's address", () => {
  it("opens exactly what was chosen", () => {
    const filter: DeviationFilter = { view: "done", group: "billing", severity: "high", search: "olja 1006", mine: true };
    assert.deepEqual(readFilter(new URLSearchParams(filterParams(filter))), filter);
    assert.deepEqual(readFilter(new URLSearchParams("")), everything);
    assert.deepEqual(filterParams(everything), {});
    // An address somebody has changed by hand.
    assert.deepEqual(readFilter(new URLSearchParams("visa=nej&grad=enorm")), everything);
  });

  it("asks the backend for the same rows as the number counted", () => {
    assert.equal(listPath(everything, 50), "/workshop/deviations?view=todo&limit=50");
    assert.equal(
      listPath({ ...everything, group: "negative", severity: "high", search: " olja ", mine: true }, 50),
      "/workshop/deviations?view=todo&limit=50&group=negative&severity=high&search=olja&mine=true",
    );
    assert.equal(deviationPath("a/b", { group: "low" }), "/avvikelser/a%2Fb?grupp=low");
  });
});

describe("who may do what", () => {
  it("keeps amounts from technicians, and billing for those who invoice", () => {
    assert.equal(maySeeDeviations("technician"), false);
    assert.equal(maySeeDeviations("warehouse"), true);
    assert.equal(mayHandle("warehouse", "billing"), false);
    assert.equal(mayHandle("warehouse", "negative"), true);
    assert.equal(mayHandle("office", "billing"), true);
    assert.equal(mayHandle("viewer", "negative"), false);
  });

  it("opens a source only where the role has a page", () => {
    assert.equal(sourcePath({ kind: "work_order", id: "o1" }, "office"), "/arbetsordrar/o1");
    assert.equal(sourcePath({ kind: "part", id: "p1" }, "viewer"), "/lager/artiklar?artikel=p1");
    assert.equal(sourcePath({ kind: "note", id: null }, "office"), null);
  });
});

describe("the words", () => {
  it("lets people report only kinds the backend knows", () => {
    for (const { kind } of REPORT_KINDS) assert.match(kinds, new RegExp(`^    "${kind}": Kind\\(`, "m"));
  });

  it("says what an event was", () => {
    const event = (kind: string, details: Record<string, unknown>) => ({ kind, details }) as DeviationEvent;
    assert.equal(eventText(event("cause", { cause: "found" }), { found: "Återfunnen" }), "Återfunnen");
    assert.equal(eventText(event("assigned", { to: null }), {}), "Ingen");
    assert.equal(eventText(event("material_added", { article_number: "OLJA-10", charged: false }), {}), "OLJA-10, utan debitering");
    assert.equal(eventText(event("resolved", { decision: "fixed_price" }), {}), "Ingår i fast pris");
    assert.equal(eventText(event("comment", {}), {}), "");
  });
});
