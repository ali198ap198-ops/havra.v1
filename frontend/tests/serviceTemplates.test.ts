// Run with: npm test  (node --test; Node strips the TypeScript types).
import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { TEMPLATE_PRESETS, emptyForm, templateForm, templatePayload, type ServiceTemplate } from "../src/shared/serviceTemplates.ts";

const saved: ServiceTemplate = {
  id: "t1",
  name: "Oljebyte",
  description: null,
  interval_hours: 500,
  keywords: ["oljebyte"],
  machines: [],
  expected_hours: "1.50",
  billing: "normal",
  checkpoints: ["Inget läckage"],
  archived_at: null,
  parts: [
    {
      part_id: "oil", article_number: "OLJA", name: "Motorolja", unit: "l", quantity: 12.5,
      alternatives: [{ part_id: "oil2", article_number: "OLJA2", name: "Motorolja 2", unit: "l", quantity: 12 }],
    },
  ],
};

describe("the service template form", () => {
  it("sends back what was saved when nothing is changed", () => {
    assert.deepEqual(templatePayload(templateForm(saved, () => false)), {
      body: {
        name: "Oljebyte", description: null, interval_hours: 500, keywords: ["oljebyte"], machines: [], expected_hours: "1.50",
        billing: "normal", checkpoints: ["Inget läckage"],
        parts: [{ part_id: "oil", quantity: 12.5, alternatives: [{ part_id: "oil2", quantity: 12 }] }],
      },
    });
  });

  it("says what is wrong", () => {
    const form = templateForm(saved, () => false);
    const problem = (change: Partial<typeof form>) => {
      const payload = templatePayload({ ...form, ...change });
      return "problem" in payload ? payload.problem : "";
    };
    assert.match(problem({ name: " " }), /namn/);
    assert.match(problem({ interval: "1,5" }), /hela timmar/);
    assert.match(problem({ hours: "0" }), /timmar/);
    assert.match(problem({ parts: [...form.parts, form.parts[0]!] }), /OLJA finns två gånger/);
    assert.match(problem({ parts: [{ ...form.parts[0]!, amount: "" }] }), /antalet för OLJA/);
  });

  it("starts from a common job without making up articles", () => {
    for (const preset of TEMPLATE_PRESETS) {
      const payload = templatePayload(emptyForm(preset));
      assert.ok("body" in payload, preset.name);
      assert.deepEqual(payload.body.parts, []);
    }
  });
});
