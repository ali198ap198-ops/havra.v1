// The work text as it is typed: on the device at once, on the server a
// moment later.
//
// Every key press is written to the device (localStorage) before anything
// else, and the text is removed from there only when the server has it or
// the sync queue keeps it (src/offline/queue.ts). The sending belongs to
// this module, not to the page: leaving the order, closing the app or
// signing out never drops a text. What the server refuses stays here, with
// the reason, until the user has seen it (UnsavedTexts.tsx).
//
// The .ts extension lets `node --test` load this module directly.
import { ApiError } from "../api/errors.ts";
import { isQueued } from "../api/client.ts";
import { browserStorage } from "../shared/storage.ts";
import { workshopErrorMessage } from "../shared/messages.ts";
import type { ApiRequest } from "../shared/types.ts";

export type Draft = {
  text: string;
  // The text it was written from: the server keeps both when it has
  // another one by now.
  basedOn: string;
  // When it was last typed.
  editedAt: string;
  // For the user, when it could not be saved: which order, and where.
  order: string;
  path: string;
  // Saved with a press (the office's corrections), never by itself.
  manual?: boolean;
};

export type Outcome = { sent: string; saved: string; queued: boolean };
export type DraftState = "none" | "waiting" | "sending" | "failed";
export type UnsavedDraft = Draft & { jobId: string; error: string | null };

type Store = Pick<Storage, "getItem" | "setItem" | "removeItem" | "key" | "length">;

const PREFIX = "havra.worktext.";
export const SAVE_AFTER_MS = 800;

function parse(raw: string | null): Draft | null {
  if (raw === null) return null;
  try {
    const value = JSON.parse(raw) as Partial<Draft> | null;
    return typeof value?.text === "string" && typeof value.basedOn === "string" && typeof value.editedAt === "string"
      ? { ...value, text: value.text, basedOn: value.basedOn, editedAt: value.editedAt, order: value.order ?? "", path: value.path ?? "/" }
      : null;
  } catch {
    return null;
  }
}

/** Whether trying again by itself can help: no answer, or a server that
 * was busy. A refusal (the order is someone else's now) needs the user. */
export function worthRetrying(error: unknown): boolean {
  return !(error instanceof ApiError) || error.status >= 500 || error.status === 429 || error.status === 401;
}

export function createTextDrafts(
  storage: () => Store | undefined,
  describe: (error: unknown) => string,
) {
  // What the device could not store (private mode, a full storage) is kept
  // here as long as the app is open.
  const memory = new Map<string, Draft>();
  const errors = new Map<string, { text: string; retry: boolean }>();
  const timers = new Map<string, ReturnType<typeof setTimeout>>();
  const inFlight = new Map<string, Promise<Outcome | null>>();
  const listeners = new Set<() => void>();
  const sentListeners = new Set<(jobId: string, outcome: Outcome) => void>();
  let version = 0;

  const keyOf = (userId: string, jobId: string) => `${PREFIX}${userId}.${jobId}`;

  function changed() {
    version += 1;
    for (const listener of listeners) listener();
  }

  function get(key: string): Draft | null {
    const kept = memory.get(key);
    if (kept) return kept;
    try {
      return parse(storage()?.getItem(key) ?? null);
    } catch {
      return null;
    }
  }

  function put(key: string, draft: Draft) {
    try {
      const store = storage();
      if (!store) throw new Error("no storage");
      store.setItem(key, JSON.stringify(draft));
      memory.delete(key);
    } catch {
      memory.set(key, draft);
    }
  }

  function remove(key: string) {
    memory.delete(key);
    errors.delete(key);
    try {
      storage()?.removeItem(key);
    } catch {
      // Nothing was stored.
    }
  }

  function cancelTimer(key: string) {
    clearTimeout(timers.get(key));
    timers.delete(key);
  }

  async function deliver(key: string, jobId: string, api: ApiRequest): Promise<Outcome | null> {
    for (;;) {
      const draft = get(key);
      if (!draft) return null;
      let result: unknown;
      try {
        result = await api(`/workshop/work-orders/${jobId}`, {
          method: "PATCH",
          queue: true,
          // Lets the browser finish it when the app is being closed; it
          // refuses more than 64 KB that way.
          keepalive: draft.text.length < 15_000,
          body: JSON.stringify({
            work_text: draft.text,
            work_text_based_on: draft.basedOn,
            work_text_edited_at: draft.editedAt,
          }),
        });
      } catch (error) {
        errors.set(key, { text: describe(error), retry: worthRetrying(error) });
        throw error;
      }
      errors.delete(key);
      const queued = isQueued(result);
      const outcome: Outcome = {
        sent: draft.text,
        saved: queued ? draft.text : ((result as { work_text: string | null }).work_text ?? ""),
        queued,
      };
      const latest = get(key);
      if (!latest || latest.text === draft.text) {
        remove(key);
        for (const listener of sentListeners) listener(jobId, outcome);
        return outcome;
      }
      // More was typed meanwhile: it builds on the text just sent.
      put(key, { ...latest, basedOn: draft.text });
    }
  }

  function flush(userId: string, jobId: string, api: ApiRequest): Promise<Outcome | null> {
    const key = keyOf(userId, jobId);
    cancelTimer(key);
    const running = inFlight.get(key);
    if (running) return running;
    const draft = get(key);
    if (!draft || draft.manual) return Promise.resolve(null);
    const run = deliver(key, jobId, api).finally(() => {
      inFlight.delete(key);
      changed();
    });
    inFlight.set(key, run);
    changed();
    return run;
  }

  function list(userId: string): UnsavedDraft[] {
    const prefix = keyOf(userId, "");
    const keys = new Set([...memory.keys()].filter((key) => key.startsWith(prefix)));
    try {
      const store = storage();
      for (let index = 0; store && index < store.length; index += 1) {
        const key = store.key(index);
        if (key?.startsWith(prefix)) keys.add(key);
      }
    } catch {
      // Only what is kept in memory.
    }
    return [...keys].flatMap((key) => {
      const draft = get(key);
      return draft ? [{ ...draft, jobId: key.slice(prefix.length), error: errors.get(key)?.text ?? null }] : [];
    });
  }

  return {
    /** What is typed but not saved for the order, if anything. */
    read: (userId: string, jobId: string) => get(keyOf(userId, jobId)),

    /** A key press: on the device now, sent when the typing pauses. */
    typed(userId: string, jobId: string, draft: Omit<Draft, "editedAt">, api: ApiRequest) {
      const key = keyOf(userId, jobId);
      const before = get(key);
      // What the first unsaved key press was written from still holds.
      put(key, { ...draft, basedOn: before && !before.manual ? before.basedOn : draft.basedOn, editedAt: new Date().toISOString() });
      cancelTimer(key);
      if (!draft.manual) {
        timers.set(
          key,
          setTimeout(() => void flush(userId, jobId, api).catch(() => undefined), SAVE_AFTER_MS),
        );
      }
      changed();
    },

    /** Sends the order's unsaved text now. Rejects when it was refused; the
     * text is then still kept. */
    flush,

    /** Everything that is not saved, e.g. from the last time the app was
     * open. Never rejects. */
    async flushAll(userId: string, api: ApiRequest, onlyRetryable = false): Promise<void> {
      await Promise.all(
        list(userId)
          .filter((draft) => !draft.manual && !(onlyRetryable && errors.get(keyOf(userId, draft.jobId))?.retry === false))
          .map((draft) => flush(userId, draft.jobId, api).catch(() => undefined)),
      );
    },

    /** When a text on its way has arrived, or been refused. */
    settled: (userId: string, jobId: string): Promise<unknown> =>
      (inFlight.get(keyOf(userId, jobId)) ?? Promise.resolve(null)).catch(() => undefined),

    discard(userId: string, jobId: string) {
      const key = keyOf(userId, jobId);
      cancelTimer(key);
      remove(key);
      changed();
    },

    state(userId: string, jobId: string): DraftState {
      const key = keyOf(userId, jobId);
      if (inFlight.has(key)) return "sending";
      if (errors.has(key)) return "failed";
      return get(key) ? "waiting" : "none";
    },

    /** Texts the server refused, or could not be reached with. */
    unsaved: (userId: string): UnsavedDraft[] => list(userId).filter((draft) => draft.error !== null),

    /** Whether closing the app now loses a text: the device could not
     * store it. */
    onlyInMemory: () => [...memory.values()].some((draft) => !draft.manual),

    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => void listeners.delete(listener);
    },
    version: () => version,
    onSent(listener: (jobId: string, outcome: Outcome) => void) {
      sentListeners.add(listener);
      return () => void sentListeners.delete(listener);
    },
  };
}

export type TextDrafts = ReturnType<typeof createTextDrafts>;

/** The app's one set of unsaved texts. */
export const textDrafts = createTextDrafts(browserStorage, (error) => workshopErrorMessage(error, "Texten kunde inte sparas."));
