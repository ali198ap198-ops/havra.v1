import assert from "node:assert/strict";
import { test } from "node:test";

import { hideSuggestion, neededText, readHidden, suggestionsFor, takingWarning, type NeedLine, type PartNeed, type Suggestion } from "../src/ai/needs.ts";
import { kitSource } from "../src/shared/serviceKit.ts";

const TODAY = "2026-12-28";
const hose = { stock_quantity: 5, unit: "m" };

function line(fields: Partial<NeedLine>): NeedLine {
  return { work_order_id: "a", order_number: "1002", planned_date: "2026-12-29", person: "Patrik", quantity: 3, kind: "planned", reason: null, ...fields };
}

function need(...lines: NeedLine[]): PartNeed {
  return { part_id: "p", reserved: 0, expected: 0, missing: 0, lines };
}

test("a part says who else needs it, and not the job itself", () => {
  assert.equal(neededText(hose, need(line({})), TODAY), "Reserverat: 3 m till order 1002 (Patrik, imorgon)");
  assert.equal(neededText(hose, need(line({})), TODAY, "a"), "");
  assert.equal(neededText(hose, undefined, TODAY), "");
  const guess = line({ work_order_id: "b", order_number: "1007", person: null, planned_date: null, kind: "expected" });
  assert.equal(neededText(hose, need(guess, line({})), TODAY), "Behövs troligen: 3 m till order 1007 och 1 jobb till");
});

test("taking a part warns only when it leaves too little for the others", () => {
  assert.equal(takingWarning(hose, need(line({})), 2, TODAY), "");
  assert.equal(takingWarning(hose, need(line({})), 2.5, TODAY), "Tänk på: det behövs 3 m till order 1002 (Patrik, imorgon).");
  assert.equal(takingWarning(hose, need(line({})), 5, TODAY, "a"), "");
  assert.match(takingWarning(hose, need(line({ kind: "expected" })), 5, TODAY), /det behövs troligen/);
});

test("a suggestion put away stays away for the day, on its own page", () => {
  const kept = new Map<string, string>();
  const store = { getItem: (key: string) => kept.get(key) ?? null, setItem: (key: string, value: string) => void kept.set(key, value) };
  const all = [{ key: "pack:1", area: "field" }, { key: "plan:1", area: "office" }] as Suggestion[];
  assert.deepEqual(suggestionsFor(all, "field", readHidden(store, TODAY)).map((each) => each.key), ["pack:1"]);
  hideSuggestion(store, TODAY, "pack:1");
  assert.deepEqual(suggestionsFor(all, null, readHidden(store, TODAY)).map((each) => each.key), ["plan:1"]);
  assert.equal(readHidden(store, "2026-12-29").size, 0);
  kept.set([...kept.keys()][0]!, "{broken");
  assert.equal(readHidden(store, TODAY).size, 0);
  assert.equal(hideSuggestion(undefined, TODAY, "x").has("x"), true);
  assert.deepEqual(suggestionsFor(undefined, null, new Set()), []);
});

test("the material card says what it is based on", () => {
  const kit = { order_number: "1000", completed_at: "2026-12-01T10:00:00Z", interval_hours: 500, same_machine: true, machine_number: "MK-1", model: "Volvo L60H" };
  assert.equal(kitSource(kit), "Det här gick åt vid 500-timmarsservicen på samma maskin 2026-12-01, order 1000.");
  assert.match(kitSource({ ...kit, interval_hours: null, similar_jobs: 3 }), /liknande jobb på Volvo L60H. Räknat på 3 tidigare jobb/);
});
