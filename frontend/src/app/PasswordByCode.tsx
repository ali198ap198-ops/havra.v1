import { useState, type FormEvent } from "react";
import { codeSentText, type AccountRequest, type CodeSent } from "./account";
import CodeField from "./CodeField";

type Props = {
  request: AccountRequest;
  // Fixed for someone who is signed in; asked for on the sign-in page.
  email: string;
  signedIn: boolean;
  onDone?: () => void;
  // Back to where it was opened.
  onCancel: () => void;
};

// A new password with a code by e-mail: ask for the code, then enter it
// with the new password. On the sign-in page this also signs in.
function PasswordByCode({ request, email: knownEmail, signedIn, onDone, onCancel }: Props) {
  const [email, setEmail] = useState(knownEmail);
  const [sent, setSent] = useState<CodeSent | null>(null);
  const [code, setCode] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function run(work: () => Promise<void>) {
    setError("");
    setBusy(true);
    try {
      await work();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Något gick fel. Försök igen.");
    } finally {
      setBusy(false);
    }
  }

  const askForCode = () =>
    run(async () => {
      setSent((await request("/auth/password-reset", { email: email.trim() })) as CodeSent);
      setCode("");
    });

  const save = () =>
    run(async () => {
      await request("/auth/password-reset/confirm", { email: email.trim(), code, new_password: password });
      onDone?.();
    });

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void (sent ? save() : askForCode());
  }

  return (
    <form className="code-form" onSubmit={submit}>
      {!sent && signedIn && <p className="muted">Vi skickar en kod till {email}. Med den väljer du ett nytt lösenord.</p>}
      {!sent && !signedIn && (
        <>
          <p className="muted">Skriv din e-postadress, så skickar vi en kod som du väljer ett nytt lösenord med.</p>
          <label htmlFor="reset-email">E-postadress</label>
          <input
            id="reset-email"
            type="email"
            autoComplete="username"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            placeholder="namn@foretag.se"
            required
            autoFocus
          />
        </>
      )}
      {sent && (
        <>
          <p className="notice success" role="status">
            {codeSentText(email.trim(), sent, signedIn)}
          </p>
          <CodeField id="reset-code" value={code} onChange={setCode} />
          {/* Password managers save the new password for this address. */}
          <input type="email" autoComplete="username" value={email} readOnly hidden />
          <label htmlFor="reset-password">Nytt lösenord</label>
          <input
            id="reset-password"
            type={showPassword ? "text" : "password"}
            autoComplete="new-password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            minLength={12}
            maxLength={128}
            placeholder="Minst 12 tecken"
            required
          />
          <label className="login-show">
            <input type="checkbox" checked={showPassword} onChange={(event) => setShowPassword(event.target.checked)} />
            Visa lösenordet
          </label>
          <p className="muted">Alla andra enheter där du är inloggad loggas ut.</p>
        </>
      )}

      {error && (
        <div className="login-error" role="alert">
          {error}
        </div>
      )}

      <div className="code-actions">
        <button type="submit" className="button primary" disabled={busy}>
          {sent ? (busy ? "Sparar..." : "Spara nytt lösenord") : busy ? "Skickar..." : "Skicka kod"}
        </button>
        {sent && (
          <button type="button" className="button secondary" disabled={busy} onClick={() => void askForCode()}>
            Skicka en ny kod
          </button>
        )}
        <button type="button" className="button ghost" onClick={onCancel}>
          {signedIn ? "Avbryt" : "Tillbaka till inloggningen"}
        </button>
      </div>
    </form>
  );
}

export default PasswordByCode;
