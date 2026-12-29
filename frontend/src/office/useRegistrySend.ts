import { useState } from "react";
import { ApiError } from "../api/errors";
import { workshopErrorMessage } from "../shared/messages";
import type { ApiRequest } from "../shared/types";

// The backend's question: another customer looks the same (duplicates.py).
const SIMILAR = "There may already be such a customer:";

export type SimilarQuestion = { text: string; answer: (saveAnyway: boolean) => void };

/** Sends a change to customers or machines and keeps the message to show.
 * `send` is true when the change went through. When the customer may
 * already exist the user is asked first (SimilarCustomer.tsx); two
 * customers can have the same name. */
export function useRegistrySend(apiRequest: ApiRequest, onChanged: () => void) {
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [similar, setSimilar] = useState<SimilarQuestion | null>(null);

  const ask = (text: string) =>
    new Promise<boolean>((resolve) => {
      setSimilar({
        text,
        answer: (saveAnyway) => {
          setSimilar(null);
          resolve(saveAnyway);
        },
      });
    });

  async function send(path: string, method: string, body: unknown, success: string): Promise<boolean> {
    // A new try answers no to an open question about the last one.
    similar?.answer(false);
    setBusy(true);
    setError("");
    setNotice("");
    const request = (sent: unknown) => apiRequest(path, { method, body: sent === undefined ? undefined : JSON.stringify(sent) });
    try {
      try {
        await request(body);
      } catch (err) {
        if (!(err instanceof ApiError) || typeof err.detail !== "string" || !err.detail.startsWith(SIMILAR)) throw err;
        setBusy(false);
        if (!(await ask(workshopErrorMessage(err, "")))) return false;
        setBusy(true);
        await request({ ...(body as object), allow_similar: true });
      }
      setNotice(success);
      onChanged();
      return true;
    } catch (err) {
      setError(workshopErrorMessage(err, "Kunde inte spara."));
      return false;
    } finally {
      setBusy(false);
    }
  }

  return { error, notice, busy, send, similar };
}
