// Run with: npm test. The account's codes by e-mail (src/app/account.ts).
import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { ConnectionError } from "../src/api/errors.ts";
import { createSession } from "../src/api/session.ts";
import { codeDigits, codeSentText, createAccountRequest } from "../src/app/account.ts";

function setup(answer: (url: string, init: RequestInit) => Response, token: string | null = null) {
  const data = new Map<string, string>(token ? [["access_token", token]] : []);
  const calls: { url: string; init: RequestInit }[] = [];
  const session = createSession({
    apiUrl: "",
    fetch: (async (input: RequestInfo | URL, init: RequestInit = {}) => {
      calls.push({ url: String(input), init });
      return answer(String(input), init);
    }) as typeof globalThis.fetch,
    storage: {
      getItem: (key) => data.get(key) ?? null,
      setItem: (key, value) => void data.set(key, value),
      removeItem: (key) => void data.delete(key),
    },
  });
  const sessions: string[] = [];
  return { session, calls, sessions, request: createAccountRequest(session, (value) => sessions.push(value)) };
}

describe("createAccountRequest", () => {
  it("takes over the new session when the code was right", async () => {
    const { session, sessions, request, calls } = setup(() => Response.json({ access_token: "B" }), "A");
    await request("/auth/email-change/confirm", { code: "123456" });
    assert.deepEqual(sessions, ["B"]);
    assert.equal(session.token(), "B");
    assert.equal(new Headers(calls[0]?.init.headers).get("Authorization"), "Bearer A");
    assert.equal(new Headers(calls[0]?.init.headers).get("Content-Type"), "application/json");
  });

  it("keeps the session it has when only a code was sent", async () => {
    const { session, sessions, request } = setup(() => Response.json({ expires_in_minutes: 15, mode: "smtp" }), "A");
    assert.deepEqual(await request("/auth/password-reset", { email: "a@b.se" }), { expires_in_minutes: 15, mode: "smtp" });
    assert.deepEqual(sessions, []);
    assert.equal(session.token(), "A");
  });

  it("throws the server's words, and says when there is no connection", async () => {
    const refused = setup(() => Response.json({ detail: "Koden stämmer inte." }, { status: 400 }));
    await assert.rejects(refused.request("/auth/password-reset/confirm", {}), { message: "Koden stämmer inte.", status: 400 });
    const offline = setup(() => {
      throw new TypeError("Failed to fetch");
    });
    await assert.rejects(offline.request("/auth/password-reset", {}), ConnectionError);
  });
});

describe("codes", () => {
  it("reads the digits of a pasted code", () => {
    assert.equal(codeDigits(" 123 456 "), "123456");
    assert.equal(codeDigits("1234567"), "123456");
  });

  it("never says whether a forgotten address has an account", () => {
    assert.match(codeSentText("a@b.se", { expires_in_minutes: 15, mode: "smtp" }, false), /^Om a@b\.se har ett konto/);
    assert.match(codeSentText("a@b.se", { expires_in_minutes: 15, mode: "smtp" }, true), /^Vi har skickat en kod till a@b\.se\./);
  });
});
