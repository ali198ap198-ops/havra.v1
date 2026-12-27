import assert from "node:assert/strict";
import { test } from "node:test";
import { available, availabilityText } from "../src/warehouse/availability.ts";

const held = (reserved: number) => ({ part_id: "p", reserved, on_order: 0, for_orders: 0, reserved_for: [] });

test("what is reserved is not available for another job", () => {
  assert.equal(available({ stock_quantity: 10 }, undefined), 10);
  assert.equal(available({ stock_quantity: 10.1 }, held(0.3)), 9.8);
  assert.equal(availabilityText({ stock_quantity: 5, unit: "st" }, held(3)), "3 st reserverat, 2 st tillgängligt");
  assert.equal(availabilityText({ stock_quantity: 1, unit: "l" }, held(4)), "4 l reserverat, 3 l fattas");
  assert.equal(availabilityText({ stock_quantity: 1, unit: "l" }, undefined), "");
});
