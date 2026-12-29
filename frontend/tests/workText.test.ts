import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { ApiError, ConnectionError } from "../src/api/errors.ts";
import { SAVE_AFTER_MS, createTextDrafts } from "../src/field/workText.ts";
import type { ApiRequest } from "../src/shared/types.ts";

class FakeStorage {
  items = new Map<string, string>();
  full = false;
  get length() {
    return this.items.size;
  }
  key = (index: number) => [...this.items.keys()][index] ?? null;
  getItem = (key: string) => this.items.get(key) ?? null;
  setItem = (key: string, value: string) => {
    if (this.full) throw new Error("full");
    this.items.set(key, value);
  };
  removeItem = (key: string) => void this.items.delete(key);
}

const draft = (text: string, basedOn = "") => ({ text, basedOn, order: "AO-1", path: "/jobb/j1" });
const describeError = (error: unknown) => (error instanceof Error ? error.message : "");

function setup(answer: (body: Record<string, string>) => Promise<unknown>) {
  const storage = new FakeStorage();
  const sent: Record<string, string>[] = [];
  const api = ((_path: string, options?: RequestInit) => {
    const body = JSON.parse(options?.body as string) as Record<string, string>;
    sent.push(body);
    return answer(body);
  }) as ApiRequest;
  return { storage, sent, api, drafts: createTextDrafts(() => storage, describeError) };
}
const echo = (body: Record<string, string>) => Promise.resolve({ work_text: body.work_text });

describe("the work text while it is typed", () => {
  it("is on the device at once and gone from there when the server has it", async () => {
    const { storage, sent, api, drafts } = setup(echo);
    drafts.typed("u1", "j1", draft("Bytt filter"), api);
    assert.equal(storage.items.size, 1);
    assert.equal(sent.length, 0);
    await drafts.flush("u1", "j1", api);
    assert.equal(sent[0]?.work_text, "Bytt filter");
    assert.equal(storage.items.size, 0);
    assert.equal(drafts.state("u1", "j1"), "none");
  });

  it("is sent when the typing pauses, without the page", async () => {
    const { sent, api, drafts } = setup(echo);
    drafts.typed("u1", "j1", draft("B"), api);
    drafts.typed("u1", "j1", draft("Bytt"), api);
    await new Promise((resolve) => setTimeout(resolve, SAVE_AFTER_MS + 50));
    assert.deepEqual(sent.map((each) => each.work_text), ["Bytt"]);
  });

  it("comes back after the app was closed, and only for its user", async () => {
    const { storage, sent, api, drafts } = setup(echo);
    drafts.typed("u1", "j1", draft("Halvfärdig text", "Förr"), api);
    drafts.typed("u2", "j1", draft("Någon annans"), api);
    const opened = createTextDrafts(() => storage, describeError);
    assert.equal(opened.read("u1", "j1")?.text, "Halvfärdig text");
    await opened.flushAll("u1", api);
    assert.deepEqual(sent.map((each) => [each.work_text, each.work_text_based_on]), [["Halvfärdig text", "Förr"]]);
    assert.equal(opened.read("u2", "j1")?.text, "Någon annans");
    drafts.discard("u1", "j1");
    drafts.discard("u2", "j1");
  });

  it("sends what was typed while an earlier text was on its way, built on it", async () => {
    let release: (() => void) | undefined;
    const { sent, api, drafts } = setup((body) =>
      body.work_text === "Ett"
        ? new Promise((resolve) => {
            release = () => resolve({ work_text: "Ett" });
          })
        : echo(body),
    );
    drafts.typed("u1", "j1", draft("Ett"), api);
    const first = drafts.flush("u1", "j1", api);
    drafts.typed("u1", "j1", draft("Ett två"), api);
    const second = drafts.flush("u1", "j1", api);
    release?.();
    await Promise.all([first, second]);
    assert.deepEqual(sent.map((each) => [each.work_text, each.work_text_based_on]), [["Ett", ""], ["Ett två", "Ett"]]);
    assert.equal(drafts.state("u1", "j1"), "none");
  });

  it("keeps a text the server refuses, with the reason", async () => {
    const { api, drafts } = setup(() => Promise.reject(new ApiError("Jobbet är tilldelat en annan tekniker.", 403, "x")));
    drafts.typed("u1", "j1", draft("Viktig text"), api);
    await assert.rejects(drafts.flush("u1", "j1", api));
    assert.equal(drafts.state("u1", "j1"), "failed");
    const [unsaved] = drafts.unsaved("u1");
    assert.equal(unsaved?.text, "Viktig text");
    assert.equal(unsaved?.error, "Jobbet är tilldelat en annan tekniker.");
  });

  it("tries a lost connection again by itself, but not a refusal", async () => {
    let problem: Error | null = new ConnectionError();
    const { sent, api, drafts } = setup((body) => (problem ? Promise.reject(problem) : echo(body)));
    drafts.typed("u1", "j1", draft("Text"), api);
    await drafts.flushAll("u1", api);
    problem = new ApiError("nej", 409, "nej");
    await drafts.flushAll("u1", api, true);
    assert.equal(sent.length, 2);
    problem = null;
    await drafts.flushAll("u1", api, true);
    assert.equal(sent.length, 2, "a refusal waits for the user");
    await drafts.flush("u1", "j1", api);
    assert.equal(sent.length, 3);
  });

  it("holds the text while the app is open when the device is full", async () => {
    const { storage, api, drafts } = setup(echo);
    storage.full = true;
    drafts.typed("u1", "j1", draft("Text"), api);
    assert.equal(drafts.read("u1", "j1")?.text, "Text");
    assert.equal(drafts.onlyInMemory(), true);
    await drafts.flush("u1", "j1", api);
    assert.equal(drafts.onlyInMemory(), false);
  });

  it("never sends the office's correction by itself", async () => {
    const { sent, api, drafts } = setup(echo);
    drafts.typed("u1", "j1", { ...draft("Rättad"), manual: true }, api);
    await drafts.flushAll("u1", api);
    await drafts.flush("u1", "j1", api);
    assert.equal(sent.length, 0);
    assert.equal(drafts.read("u1", "j1")?.text, "Rättad");
  });

  it("tells when someone else's later text won", async () => {
    const { api, drafts } = setup(() => Promise.resolve({ work_text: "Kontorets text" }));
    const seen: string[] = [];
    drafts.onSent((_job, outcome) => seen.push(`${outcome.sent}/${outcome.saved}`));
    drafts.typed("u1", "j1", draft("Min text"), api);
    await drafts.flush("u1", "j1", api);
    assert.deepEqual(seen, ["Min text/Kontorets text"]);
  });
});
