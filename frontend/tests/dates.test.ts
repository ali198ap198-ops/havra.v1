import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { dateProblem } from "../src/shared/dates.ts";

describe("a day that is saved by itself", () => {
  it("takes whole days and no day", () => {
    assert.equal(dateProblem("2026-12-31"), "");
    assert.equal(dateProblem(""), "");
  });

  it("refuses the years a browser reports while the year is typed", () => {
    for (const value of ["0002-12-31", "0020-12-31", "0202-12-31", "20266-12-31"]) assert.notEqual(dateProblem(value), "", value);
  });
});
