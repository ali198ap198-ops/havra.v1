// Run with: npm test  (node --test; Node strips the TypeScript types).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";

import { STATUS_TEXTS, statusText, type StatusDomain } from "../src/shared/statusText.ts";

const models = readFileSync(new URL("../../backend/app/workshop/models.py", import.meta.url), "utf8");

function listed(name: string): string[] {
  const match = models.match(new RegExp(`^${name} = \\(([^)]*)\\)`, "m"));
  assert.ok(match, `${name} is not in models.py`);
  return [...match[1]!.matchAll(/"([a-z_]+)"/g)].map((each) => each[1]!);
}

describe("statusText", () => {
  it("has a Swedish word for everything the backend stores", () => {
    const lists: [StatusDomain, string[]][] = [
      ["review", listed("REVIEW_KINDS")],
      ["purchase_order", listed("PURCHASE_ORDER_STATUSES")],
      ["stock_count", listed("STOCK_COUNT_STATUSES")],
      ["count_reason", listed("COUNT_REASONS")],
      ["movement", listed("MOVEMENT_KINDS")],
      ["deviation", listed("DEVIATION_STATUSES")],
      ["deviation_severity", listed("DEVIATION_SEVERITIES")],
      ["deviation_event", listed("DEVIATION_EVENTS")],
      ["material_decision", listed("MATERIAL_DECISIONS")],
      ["invoice", listed("INVOICE_KINDS")],
      ["work_order", ["open", "in_progress", "paused", "completed", "invoiced", "no_charge"]],
      ["reconciliation", ["pending", "approved", "rejected"]],
    ];
    for (const [domain, values] of lists) {
      assert.ok(values.length > 1, domain);
      assert.deepEqual(values.filter((value) => !(value in STATUS_TEXTS[domain])), [], domain);
    }
  });

  it("never shows the stored value itself", () => {
    for (const [domain, words] of Object.entries(STATUS_TEXTS)) {
      for (const [value, word] of Object.entries(words)) assert.notEqual(word.toLowerCase(), value, `${domain}.${value}`);
    }
    assert.equal(statusText("work_order", "archived_by_new_server"), "Okänd status");
    assert.equal(statusText("work_order", null), "–");
    assert.equal(statusText("work_order", "invoiced"), "Fakturerad");
  });
});
