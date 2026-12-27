import { useState, type FormEvent } from "react";
import { useApiClient } from "../api/query";
import { ROLE_DESCRIPTIONS, TENANT_MANAGED_ROLES, companyManagedRoles, roleLabel, type UserRole } from "../shared/roles";
import type { AppUser } from "../shared/types";
import { personName } from "../shared/utils";
import { emailProblem, passwordProblem, userErrorText } from "./users";

type Props = {
  currentUser: AppUser;
  users: AppUser[];
  onDone: (message: string) => void;
  onCancel: () => void;
};

type Problems = { email?: string; password?: string; tenant?: string; form?: string };

/** "Lägg till användare". Every problem is said beside its field, in the
 * app's own words rather than the browser's. */
function NewUserForm({ currentUser, users, onDone, onCancel }: Props) {
  const { request } = useApiClient();
  const roles = companyManagedRoles(currentUser.role) ?? (["platform_admin", "customer_admin", "workshop_manager", ...TENANT_MANAGED_ROLES] as UserRole[]);
  const platform = currentUser.role === "platform_admin";
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState<UserRole>(platform ? "customer_admin" : "technician");
  const [tenantId, setTenantId] = useState("");
  const [busy, setBusy] = useState(false);
  const [problems, setProblems] = useState<Problems>({});
  const needsTenant = platform && role !== "platform_admin";

  async function submit(event: FormEvent) {
    event.preventDefault();
    const found: Problems = {
      email: emailProblem(email, users) || undefined,
      password: passwordProblem(password, email) || undefined,
      tenant: needsTenant && !tenantId.trim() ? "Ange kundmiljöns ID." : undefined,
    };
    setProblems(found);
    if (found.email || found.password || found.tenant) return;
    setBusy(true);
    try {
      await request("/users", {
        method: "POST",
        body: JSON.stringify({
          email: email.trim(),
          password,
          role,
          ...(platform ? { tenant_id: needsTenant ? tenantId.trim() : null } : {}),
        }),
      });
      onDone(`${personName(email.trim())} är tillagd som ${roleLabel(role).toLowerCase()} och kan logga in med lösenordet du valde.`);
    } catch (err) {
      setProblems({ form: userErrorText(err, "Det gick inte att lägga till användaren. Försök igen.") });
    } finally {
      setBusy(false);
    }
  }

  const problem = (id: string, text: string | undefined) =>
    text && (
      <small id={id} className="field-problem" role="alert">
        {text}
      </small>
    );

  return (
    <form className="card form" onSubmit={(event) => void submit(event)} noValidate>
      <h2>Lägg till användare</h2>
      <div className="form-grid">
        <label className="field">
          <span>E-postadress</span>
          <input type="email" autoComplete="off" autoFocus value={email} placeholder="fornamn.efternamn@foretag.se" aria-invalid={problems.email !== undefined} aria-describedby="new-user-email" onChange={(event) => setEmail(event.target.value)} />
          {problem("new-user-email", problems.email) || <small className="muted">Namnet i appen tas från adressen.</small>}
        </label>
        <label className="field">
          <span>Tillfälligt lösenord</span>
          <input type="text" autoComplete="off" spellCheck={false} autoCapitalize="none" value={password} aria-invalid={problems.password !== undefined} aria-describedby="new-user-password" onChange={(event) => setPassword(event.target.value)} />
          {problem("new-user-password", problems.password) || <small className="muted">Minst 12 tecken. Personen byter det under Inställningar.</small>}
        </label>
        <label className="field">
          <span>Roll</span>
          <select value={role} onChange={(event) => setRole(event.target.value as UserRole)}>
            {roles.map((option) => (
              <option key={option} value={option}>
                {roleLabel(option)}
              </option>
            ))}
          </select>
          <small className="muted">{ROLE_DESCRIPTIONS[role]}</small>
        </label>
        {needsTenant && (
          <label className="field">
            <span>Kundmiljöns ID</span>
            <input type="text" value={tenantId} aria-invalid={problems.tenant !== undefined} aria-describedby="new-user-tenant" onChange={(event) => setTenantId(event.target.value)} />
            {problem("new-user-tenant", problems.tenant)}
          </label>
        )}
      </div>
      {problems.form && (
        <p className="notice error" role="alert">
          {problems.form}
        </p>
      )}
      <div className="actions">
        <button className="button primary" type="submit" disabled={busy}>
          {busy ? "Lägger till..." : "Lägg till"}
        </button>
        <button className="button ghost" type="button" disabled={busy} onClick={onCancel}>
          Avbryt
        </button>
      </div>
    </form>
  );
}

export default NewUserForm;
