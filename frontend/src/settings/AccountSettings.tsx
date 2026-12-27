import { useState, type FormEvent } from "react";
import { codeSentText, useAccountRequest, type CodeSent } from "../app/account";
import CodeField from "../app/CodeField";
import PasswordByCode from "../app/PasswordByCode";
import { ROLE_DESCRIPTIONS, roleLabel, type UserRole } from "../shared/roles";
import { personName } from "../shared/utils";
import { InfoRow, OpenRow } from "./rows";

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

type Props = { email: string; role: UserRole; onLogout: () => void };

// "Mitt konto": who you are, your own sign-in address and password (both
// changed with a code sent by e-mail), and your other devices.
function AccountSettings({ email, role, onLogout }: Props) {
  const request = useAccountRequest();
  const [open, setOpen] = useState<"email" | "password" | "devices" | null>(null);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  function show(which: typeof open) {
    setNotice("");
    setError("");
    setOpen(which);
  }

  async function endOthers() {
    setBusy(true);
    setError("");
    try {
      await request("/auth/logout-others", {});
      setOpen(null);
      setNotice("Klart. Du är bara inloggad här. Andra enheter loggas ut inom en kvart.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Något gick fel. Försök igen.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      {notice && (
        <p className="notice success" role="status">
          {notice}
        </p>
      )}
      <InfoRow label={personName(email)} hint={`${roleLabel(role)}. ${ROLE_DESCRIPTIONS[role]}`} />
      {open === "email" ? (
        <div className="settings-open">
          <h3>Byt e-postadress</h3>
          <EmailChange
            onCancel={() => setOpen(null)}
            onDone={(changed) => {
              setOpen(null);
              setNotice(`Klart. Du loggar nu in med ${changed}.`);
            }}
          />
        </div>
      ) : (
        <InfoRow label="E-postadress" hint={<span className="account-email">{email}</span>}>
          <button type="button" className="button secondary" onClick={() => show("email")} aria-label="Byt e-postadress">
            Byt
          </button>
        </InfoRow>
      )}
      {open === "password" ? (
        <div className="settings-open">
          <h3>Byt lösenord</h3>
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
        </div>
      ) : (
        <InfoRow label="Lösenord" hint="Du får en kod med e-post och väljer ett nytt.">
          <button type="button" className="button secondary" onClick={() => show("password")} aria-label="Byt lösenord">
            Byt
          </button>
        </InfoRow>
      )}
      {open === "devices" ? (
        <div className="settings-open">
          <h3>Logga ut andra enheter?</h3>
          <p>Du är kvar här. Telefoner och datorer där du också är inloggad måste logga in igen.</p>
          {error && (
            <p className="notice error" role="alert">
              {error}
            </p>
          )}
          <div className="code-actions">
            <button type="button" className="button primary" disabled={busy} onClick={() => void endOthers()}>
              {busy ? "Loggar ut..." : "Logga ut andra enheter"}
            </button>
            <button type="button" className="button ghost" disabled={busy} onClick={() => setOpen(null)}>
              Avbryt
            </button>
          </div>
        </div>
      ) : (
        <OpenRow label="Mina enheter" hint="Tappat telefonen? Logga ut överallt utom här." onClick={() => show("devices")} />
      )}
      <OpenRow label="Logga ut" hint="Bara på den här enheten" onClick={onLogout} />
    </>
  );
}

export default AccountSettings;
