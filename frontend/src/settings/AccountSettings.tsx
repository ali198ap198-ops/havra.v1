import { useState, type FormEvent } from "react";
import { codeSentText, useAccountRequest, type CodeSent } from "../app/account";
import CodeField from "../app/CodeField";
import PasswordByCode from "../app/PasswordByCode";

// A new sign-in address: the password and the new address, then the code
// that was sent there.
function EmailChange({ onDone, onCancel }: { onDone: (email: string) => void; onCancel: () => void }) {
  const request = useAccountRequest();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [sent, setSent] = useState<CodeSent | null>(null);
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setBusy(true);
    try {
      if (sent) {
        await request("/auth/email-change/confirm", { code });
        onDone(email.trim().toLowerCase());
      } else {
        setSent((await request("/auth/email-change", { new_email: email.trim(), current_password: password })) as CodeSent);
        setPassword("");
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Något gick fel. Försök igen.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="code-form" onSubmit={(event) => void submit(event)}>
      {sent ? (
        <>
          <p className="notice success" role="status">
            {codeSentText(email.trim(), sent, true)}
          </p>
          <CodeField id="email-code" value={code} onChange={setCode} />
        </>
      ) : (
        <>
          <label htmlFor="new-email">Ny e-postadress</label>
          <input
            id="new-email"
            type="email"
            autoComplete="off"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            placeholder="namn@foretag.se"
            required
            autoFocus
          />
          <label htmlFor="email-password">Ditt lösenord</label>
          <input
            id="email-password"
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            required
          />
        </>
      )}

      {error && (
        <div className="login-error" role="alert">
          {error}
        </div>
      )}

      <div className="code-actions">
        <button type="submit" className="button primary" disabled={busy}>
          {sent ? (busy ? "Sparar..." : "Byt e-postadress") : busy ? "Skickar..." : "Skicka kod"}
        </button>
        {sent && (
          <button
            type="button"
            className="button secondary"
            disabled={busy}
            onClick={() => {
              // Back to the address: it may have been misspelled.
              setSent(null);
              setCode("");
              setError("");
            }}
          >
            Ändra adress eller skicka igen
          </button>
        )}
        <button type="button" className="button ghost" onClick={onCancel}>
          Avbryt
        </button>
      </div>
    </form>
  );
}

// "Konto" under Inställningar: your own sign-in address and password. Both
// are changed with a code sent by e-mail.
function AccountSettings({ email }: { email: string }) {
  const request = useAccountRequest();
  const [open, setOpen] = useState<"email" | "password" | null>(null);
  const [notice, setNotice] = useState("");

  function show(which: "email" | "password") {
    setNotice("");
    setOpen(which);
  }

  return (
    <div className="account-settings">
      {notice && (
        <p className="notice success" role="status">
          {notice}
        </p>
      )}
      <section className="card">
        <h2>E-postadress</h2>
        {open === "email" ? (
          <EmailChange
            onCancel={() => setOpen(null)}
            onDone={(changed) => {
              setOpen(null);
              setNotice(`Klart. Du loggar nu in med ${changed}.`);
            }}
          />
        ) : (
          <div className="account-row">
            <span>
              Du loggar in med <strong>{email}</strong>
            </span>
            <button type="button" className="button secondary" onClick={() => show("email")}>
              Byt e-postadress
            </button>
          </div>
        )}
      </section>
      <section className="card">
        <h2>Lösenord</h2>
        {open === "password" ? (
          <PasswordByCode
            request={request}
            email={email}
            signedIn
            onCancel={() => setOpen(null)}
            onDone={() => {
              setOpen(null);
              setNotice("Klart. Ditt lösenord är bytt, och dina andra enheter är utloggade.");
            }}
          />
        ) : (
          <div className="account-row">
            <span>Du får en kod med e-post och väljer ett nytt.</span>
            <button type="button" className="button secondary" onClick={() => show("password")}>
              Byt lösenord
            </button>
          </div>
        )}
      </section>
    </div>
  );
}

export default AccountSettings;
