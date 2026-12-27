// The user list: its order, what is said about each user, and the checks
// before one is added. Pure, tested in tests/users.test.ts; the backend
// makes the same checks itself.

import { ApiError } from "../api/errors.ts";
import type { UserRole } from "../shared/roles.ts";
import type { AppUser, StockLocation } from "../shared/types.ts";
import { personName } from "../shared/utils.ts";

const ROLE_ORDER: readonly UserRole[] = ["platform_admin", "customer_admin", "workshop_manager", "office", "warehouse", "technician", "viewer"];

export type UserFilter = "active" | "inactive";

/** The users to show: those with the status and every word of the search
 * in their name, address or role, most access first and then by name. */
export function listedUsers(users: AppUser[], filter: UserFilter, search: string, roleName: (role: UserRole) => string): AppUser[] {
  const words = search.toLocaleLowerCase("sv").split(/\s+/).filter(Boolean);
  return users
    .filter((user) => user.is_active === (filter === "active"))
    .filter((user) => {
      const text = `${personName(user.email)} ${user.email} ${roleName(user.role)}`.toLocaleLowerCase("sv");
      return words.every((word) => text.includes(word));
    })
    .sort((a, b) => ROLE_ORDER.indexOf(a.role) - ROLE_ORDER.indexOf(b.role) || personName(a.email).localeCompare(personName(b.email), "sv"));
}

/** Whether the user is their company's only active administrator, who can
 * be neither deactivated nor given another role. */
export function isLastAdmin(user: AppUser, users: AppUser[]): boolean {
  if (user.role !== "customer_admin" || !user.is_active) return false;
  return !users.some((other) => other.id !== user.id && other.tenant_id === user.tenant_id && other.role === "customer_admin" && other.is_active);
}

/** The user's own van, if they have one in use. */
export function vanOf(user: AppUser, locations: StockLocation[]): StockLocation | undefined {
  return locations.find((location) => location.kind === "vehicle" && location.technician_id === user.id && location.archived_at === null);
}

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;

/** What is wrong with the address of a new user, or "". */
export function emailProblem(email: string, users: AppUser[]): string {
  const address = email.trim().toLowerCase();
  if (!address) return "Skriv personens e-postadress.";
  if (!EMAIL.test(address)) return "E-postadressen ser inte rätt ut. Den ska se ut som namn@foretag.se.";
  const taken = users.find((user) => user.email.toLowerCase() === address);
  if (!taken) return "";
  return taken.is_active
    ? "Den e-postadressen finns redan i listan."
    : "Den e-postadressen finns redan, men är inaktiverad. Aktivera den under Inaktiverade i stället.";
}

/** What is wrong with a password chosen for someone, or "" (backend
 * password_problem). */
export function passwordProblem(password: string, email: string): string {
  if (password.length < 12) return "Lösenordet måste ha minst 12 tecken.";
  if (password.length > 128) return "Lösenordet får ha högst 128 tecken.";
  if (new Set(password).size < 4) return "Lösenordet är för enkelt. Blanda fler olika tecken.";
  const name = email.trim().split("@")[0]?.toLowerCase();
  if (name && password.toLowerCase().includes(name)) return "Lösenordet får inte innehålla namnet i e-postadressen.";
  return "";
}

/** The server's answer in words that help. */
export function userErrorText(error: unknown, fallback: string): string {
  if (error instanceof ApiError && error.status === 422 && Array.isArray(error.detail)) {
    return "E-postadressen eller lösenordet godkändes inte. Kontrollera dem och försök igen.";
  }
  return error instanceof Error ? error.message : fallback;
}
