import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { APP_NAME } from "../src/shared/appName.ts";

const read = (path: string) => readFileSync(new URL(path, import.meta.url), "utf8");

test("the page title and the installed app have the app's name", () => {
  assert.match(read("../index.html"), new RegExp(`<title>${APP_NAME}</title>`));
  const manifest = JSON.parse(read("../public/manifest.webmanifest")) as { name: string; short_name: string };
  assert.deepEqual([manifest.name, manifest.short_name], [APP_NAME, APP_NAME]);
});
