// The words and rules of the Fortnox page. Pure, so tests/fortnox.test.ts
// can check it. The backend is backend/app/workshop/economy.

export type FortnoxState = "not_configured" | "not_connected" | "connected";
export type InvoiceState = "sending" | "uncertain" | "draft" | "booked" | "paid" | "cancelled";

export type FortnoxOverview = {
  state: FortnoxState;
  ownership: Record<string, "havra" | "fortnox" | "shared">;
  company_name: string | null;
  verified_at: string | null;
  last_error: string | null;
  last_error_at: string | null;
  waiting: {
    work_order_id: string;
    order_number: string;
    customer_name: string | null;
    customer_number: string | null;
    invoiced_at: string;
    total_amount?: string | null;
    problem: string | null;
  }[];
  invoices: { id: string; order_number: string; state: InvoiceState; number: string | null; created_at: string; checked_at: string | null }[];
  events: { action: string; error: string | null; detail: string | null; created_at: string; created_by: string | null }[];
};

export type SendResult = { order_number: string; number: string | null; error: string | null; detail: string | null };

export const FORTNOX_STATE: Record<FortnoxState, { label: string; tone: string }> = {
  not_configured: { label: "Ej ansluten", tone: "" },
  not_connected: { label: "Ej ansluten", tone: "" },
  connected: { label: "Ansluten", tone: "success" },
};

export const OWNER_ROWS: { key: string; label: string }[] = [
  { key: "stock", label: "Lagersaldon" },
  { key: "work_orders", label: "Arbetsordrar" },
  { key: "articles", label: "Artiklar och priser" },
  { key: "customers", label: "Kunder" },
  { key: "invoices", label: "Fakturor" },
  { key: "payments", label: "Betalningar" },
  { key: "bookkeeping", label: "Bokföring" },
];
export const OWNERS = { havra: "Havra", fortnox: "Fortnox", shared: "Båda, du väljer när kunderna hämtas" } as const;

export const INVOICE_STATES: Record<InvoiceState, { label: string; tone: string }> = {
  sending: { label: "Skickas", tone: "info" },
  uncertain: { label: "Svar saknas", tone: "warning" },
  draft: { label: "Utkast i Fortnox", tone: "info" },
  booked: { label: "Bokförd", tone: "success" },
  paid: { label: "Betald", tone: "success" },
  cancelled: { label: "Makulerad", tone: "" },
};

const ERRORS: Record<string, string> = {
  not_authorized: "Fortnox godtar inte längre anslutningen. Anslut igen.",
  refused: "Fortnox sa nej.",
  busy: "Fortnox svarade inte. Försök igen om en stund.",
  uncertain: "Svaret från Fortnox kom aldrig. Titta i Fortnox om fakturan finns innan du skickar igen.",
  failed: "Det gick inte.",
  already_sent: "Underlaget är redan skickat.",
  no_customer: "Ordern saknar kund.",
  no_customer_number: "Kunden saknar kundnummer. Det måste vara samma nummer som i Fortnox.",
};

export function errorText(code: string | null, detail?: string | null): string {
  if (!code) return "";
  return [ERRORS[code] ?? ERRORS.failed, code === "refused" ? detail : ""].filter(Boolean).join(" ");
}

const ACTIONS: Record<string, string> = {
  connect_started: "Började ansluta",
  connected: "Anslöt",
  disconnected: "Kopplade från",
  refreshed: "Förnyade anslutningen",
  read_customers: "Hämtade kunder",
  saved_customers: "Sparade kunder",
  read_parts: "Hämtade artiklar",
  read_articles: "Hämtade artiklar",
  saved_parts: "Sparade artiklar",
  sent_invoice: "Skickade fakturautkast",
  settled_invoice: "Redde ut fakturautkast",
  read_invoices: "Uppdaterade fakturornas status",
};

export function eventText(event: { action: string; error: string | null; detail: string | null }): string {
  const what = ACTIONS[event.action] ?? event.action;
  if (event.error) return `${what}: ${errorText(event.error, event.detail)}`;
  if (event.action === "read_invoices") return `${what}: ${event.detail ?? 0} hade ändrats`;
  return event.detail ? `${what}: ${event.detail}` : what;
}
