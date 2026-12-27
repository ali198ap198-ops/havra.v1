// Run with: npm test  (node --test; Node strips the TypeScript types).
import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { SIZE_MAX, SIZE_MIN, applySize, readSize } from "../src/design/size.ts";

function memoryStore() {
  const values = new Map<string, string>();
  return {
    getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, value: string) => void values.set(key, value),
    removeItem: (key: string) => void values.delete(key),
  };
}

function fakeRoot() {
  const set = new Map<string, string>();
  return {
    set,
    style: {
      setProperty: (name: string, value: string | null) => void set.set(name, value ?? ""),
      removeProperty: (name: string) => {
        set.delete(name);
        return "";
      },
    },
  };
}

describe("size", () => {
  it("is compact until something else is chosen", () => {
    const store = memoryStore();
    assert.equal(readSize(store), 100);
    for (const bad of ["", "stor", String(SIZE_MIN - 1), String(SIZE_MAX + 1)]) {
      store.setItem("size", bad);
      assert.equal(readSize(store), 100);
    }
  });

  it("saves and applies a size, and forgets it for compact", () => {
    const store = memoryStore();
    const root = fakeRoot();
    applySize(125, root, store);
    assert.equal(root.set.get("--scale"), "1.25");
    assert.equal(readSize(store), 125);
    applySize(100, root, store);
    assert.equal(root.set.has("--scale"), false);
    assert.equal(readSize(store), 100);
  });
});
