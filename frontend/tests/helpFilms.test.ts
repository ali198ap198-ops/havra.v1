// Run with: npm test  (node --test; Node strips the TypeScript types).
import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { readFilmLanguage, saveFilmLanguage } from "../src/app/helpFilms.ts";

describe("the film's language", () => {
  it("is Swedish until someone chooses English, and the choice is kept", () => {
    const items = new Map<string, string>();
    const storage = { getItem: (key: string) => items.get(key) ?? null, setItem: (key: string, value: string) => void items.set(key, value) };
    assert.equal(readFilmLanguage(storage), "sv");
    saveFilmLanguage(storage, "en");
    assert.equal(readFilmLanguage(storage), "en");
    saveFilmLanguage(storage, "sv");
    assert.equal(readFilmLanguage(storage), "sv");
  });

  it("is Swedish without storage or with a language there is no film in", () => {
    assert.equal(readFilmLanguage(undefined), "sv");
    assert.equal(readFilmLanguage({ getItem: () => "de" }), "sv");
  });
});
