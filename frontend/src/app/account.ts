// The signed-in account itself: a forgotten password and a new sign-in
// address, each confirmed with a code sent by e-mail (backend
// app/security/verification_service.py).

import { createContext, useContext } from "react";
import { ApiError, ConnectionError, formatApiErrorDetail } from "../api/errors.ts";
import { SessionExpiredError, type Session } from "../api/session.ts";

/** POST to an /auth address. Throws an Error to show as it is. An answer
 * with a new session (the code was right) is taken over by the app. */
export type AccountRequest = (path: string, body: object) => Promise<unknown>;

/** The answer when a code has been sent. */
export type CodeSent = { expires_in_minutes: number; mode: "smtp" | "log" };

export function createAccountRequest(
  session: Pick<Session, "start">,
  onSession: (token: string) => void,
): AccountRequest {
  return async (path, body) => {
    let response: Response;
    try {
      response = await session.start(path, body);
    } catch (error) {
      // fetch only throws when the server cannot be reached.
      throw error instanceof SessionExpiredError ? error : new ConnectionError();
    }
    // A proxy's error page is not JSON; the generic message is used then.
    const data: unknown = await response.json().catch(() => ({}));
    const field = (name: string) => (data && typeof data === "object" ? (data as Record<string, unknown>)[name] : undefined);
    if (!response.ok) {
      const detail = field("detail");
      throw new ApiError(formatApiErrorDetail(detail) || "Något gick fel. Försök igen.", response.status, detail);
    }
    const token = field("access_token");
    if (typeof token === "string") onSession(token);
    return data;
  };
}

/** What to tell someone who has asked for a code. A forgotten password
 * never says whether the address has an account. */
export function codeSentText(email: string, sent: CodeSent, certain: boolean): string {
  if (sent.mode === "log") return "Testläge: servern skickar ingen e-post, koden står i serverns logg.";
  const where = certain ? `Vi har skickat en kod till ${email}.` : `Om ${email} har ett konto har vi skickat en kod dit.`;
  return `${where} Den gäller i ${sent.expires_in_minutes} minuter. Titta även i skräpposten.`;
}

/** Only the digits of what was typed or pasted ("123 456"), at most six. */
export function codeDigits(value: string): string {
  return value.replace(/\D/g, "").slice(0, 6);
}

export const AccountContext = createContext<AccountRequest | null>(null);

export function useAccountRequest(): AccountRequest {
  const request = useContext(AccountContext);
  if (!request) throw new Error("useAccountRequest needs an AccountContext provider");
  return request;
}
