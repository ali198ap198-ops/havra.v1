import { useState, type FormEvent } from "react";
import { Link } from "react-router";
import { Truck } from "lucide-react";
import { warehousePath } from "../app/navigation";
import { useApiClient } from "../api/query";
import { ROLE_DESCRIPTIONS, assignableRoles, canChangeRole, can, companyManagedRoles, roleLabel, type UserRole } from "../shared/roles";
import type { AppUser, StockLocation } from "../shared/types";
import { personName } from "../shared/utils";
import { passwordProblem, userErrorText } from "./users";

type Props = {
  user: AppUser;
  currentUser: AppUser;
  // Their company's only active administrator.
  lastAdmin: boolean;
  van: StockLocation | undefined;
  onDone: (message: string) => void;
};

type Open = "role" | "password" | "status" | null;

/** One user: who they are, what the role means, their van and whether
 * they can sign in; and what may be changed, one thing at a time. */
function UserItem({ user, currentUser, lastAdmin, van, onDone }: Props) {
  const { request } = useApiClient();
  const [open, setOpen] = useState<Open>(null);
  const [role, setRole] = useState<UserRole>(user.role);
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const name = personName(user.email);
  const isSelf = user.id === currentUser.id;
  const companyRoles = companyManagedRoles(currentUser.role);
  const manages = !isSelf && (companyRoles === null || companyRoles.includes(user.role));
  const roles = assignableRoles(currentUser.role, user.tenant_id);
  const changesRole = manages && !lastAdmin && roles.length > 1 && canChangeRole(currentUser.role, user.role, user.tenant_id);
  const worksJobs = can(user.role, "work_on_jobs");
  const vans = user.role === "technician" || van !== undefined;

  function show(next: Open) {
    setOpen(next);
    setRole(user.role);
    setPassword("");
    setError("");
  }

  async function send(path: string, method: "PATCH" | "POST", body: object, message: string) {
    setBusy(true);
    setError("");
    try {
      await request(`/users/${encodeURIComponent(user.id)}/${path}`, { method, body: JSON.stringify(body) });
      setOpen(null);
      onDone(message);
    } catch (err) {
      setError(userErrorText(err, "Det gick inte att spara. Försök igen."));
    } finally {
      setBusy(false);
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    if (open === "role") void send("role", "PATCH", { role }, `${name} är nu ${roleLabel(role).toLowerCase()}.`);
    else if (open === "status")
      void send(
        "status",
        "PATCH",
        { is_active: !user.is_active },
        user.is_active ? `${name} är inaktiverad och utloggad. Historiken finns kvar.` : `${name} kan logga in igen.`,
      );
    else {
      const problem = passwordProblem(password, user.email);
      if (problem) setError(problem);
      else void send("password", "POST", { new_password: password }, `${name} har ett nytt lösenord och är utloggad överallt.`);
    }
  }

  const why = isSelf
    ? "Ditt eget konto ändrar du under Inställningar, Mitt konto."
    : lastAdmin && manages
      ? "Företagets enda administratör. Gör någon annan till administratör först, så går det att ändra."
      : !manages
        ? "Bara någon med högre behörighet kan ändra det här kontot."
        : "";

  return (
    <li className="user-item">
      <div className="user-item-head">
        <div className="user-who">
          <strong>{name}</strong>
          {isSelf && <span className="tag">Du</span>}
          {name !== user.email && <span className="muted user-address">{user.email}</span>}
        </div>
        <span className={`status-pill ${user.is_active ? "success" : "neutral"}`}>{user.is_active ? "Aktiv" : "Inaktiverad"}</span>
      </div>
      <p className="user-role">
        <strong>{roleLabel(user.role)}</strong> <span className="muted">{ROLE_DESCRIPTIONS[user.role]}</span>
      </p>
      {vans && currentUser.role !== "platform_admin" && (
        <p className="user-van">
          <Truck size={16} aria-hidden="true" />
          {van ? (
            <span>{/^servicebil/i.test(van.name) ? van.name : `Servicebil: ${van.name}`}</span>
          ) : (
            <span className="muted">
              Ingen servicebil.
              {can(currentUser.role, "manage_parts") && (
                <>
                  {" "}
                  <Link to={warehousePath("locations")}>Lägg till under Platser</Link>
                </>
              )}
            </span>
          )}
        </p>
      )}
      {why && <p className="muted">{why}</p>}

      {manages && open === null && (
        <div className="actions">
          {changesRole && user.is_active && (
            <button type="button" className="button secondary small" onClick={() => show("role")} aria-label={`Byt roll för ${user.email}`}>
              Byt roll
            </button>
          )}
          {user.is_active && (
            <button type="button" className="button secondary small" onClick={() => show("password")} aria-label={`Nytt lösenord för ${user.email}`}>
              Nytt lösenord
            </button>
          )}
          {!lastAdmin && (
            <button type="button" className={`button small ${user.is_active ? "ghost" : "secondary"}`} onClick={() => show("status")} aria-label={`${user.is_active ? "Inaktivera" : "Aktivera"} ${user.email}`}>
              {user.is_active ? "Inaktivera" : "Aktivera"}
            </button>
          )}
        </div>
      )}

      {open !== null && (
        <form className="user-change" onSubmit={submit} noValidate>
          {open === "role" && (
            <label className="field">
              <span>Ny roll för {name}</span>
              <select value={role} disabled={busy} autoFocus onChange={(event) => setRole(event.target.value as UserRole)}>
                {roles.map((option) => (
                  <option key={option} value={option}>
                    {roleLabel(option)}
                  </option>
                ))}
              </select>
              <small className="muted">
                {ROLE_DESCRIPTIONS[role]} Gäller direkt.
                {worksJobs && !can(role, "work_on_jobs") ? ` ${name}s jobb som inte är klara blir lediga, och en klocka som går stoppas.` : ""}
              </small>
            </label>
          )}
          {open === "password" && (
            <label className="field">
              <span>Nytt lösenord för {name}</span>
              <input type="text" autoComplete="off" spellCheck={false} autoCapitalize="none" autoFocus value={password} disabled={busy} onChange={(event) => setPassword(event.target.value)} />
              <small className="muted">Minst 12 tecken. Berätta det för {name}, som loggas ut och loggar in med det nya.</small>
            </label>
          )}
          {open === "status" && (
            <p>
              {user.is_active
                ? `${name} loggas ut och kan inte logga in. ${worksJobs ? `Jobb som inte är klara blir lediga för någon annan, och en klocka som går stoppas. ` : ""}Allt ${name} har räknat, tagit ut och jobbat med finns kvar under samma namn, och du kan aktivera kontot igen.`
                : `${name} kan logga in igen med samma lösenord och roll som förut.`}
            </p>
          )}
          {error && (
            <p className="notice error" role="alert">
              {error}
            </p>
          )}
          <div className="actions">
            <button type="submit" className={`button small ${open === "status" && user.is_active ? "danger" : "primary"}`} disabled={busy || (open === "role" && role === user.role)}>
              {busy ? "Sparar..." : open === "role" ? "Spara roll" : open === "password" ? "Spara lösenord" : user.is_active ? "Ja, inaktivera" : "Ja, aktivera"}
            </button>
            <button type="button" className="button ghost small" disabled={busy} onClick={() => show(null)}>
              Avbryt
            </button>
          </div>
        </form>
      )}
    </li>
  );
}

export default UserItem;
