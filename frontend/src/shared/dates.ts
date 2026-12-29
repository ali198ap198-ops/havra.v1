// Which days the app takes, as the backend's Day (backend/app/workshop/
// schemas.py).
const FIRST = "2000-01-01";
const LAST = "2100-12-31";

/** What is wrong with a day to save, or "" ("" itself is no day). */
export function dateProblem(value: string): string {
  if (value === "") return "";
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return "Datumet var inte helt ifyllt. Den gamla dagen står kvar.";
  if (value < FIRST || value > LAST) return "Året måste ligga mellan 2000 och 2100. Den gamla dagen står kvar.";
  return "";
}
