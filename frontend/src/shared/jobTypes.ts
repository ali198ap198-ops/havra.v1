import type { JobCheck, JobTemplate } from "./serviceTemplates.ts";
import type { DocumentLot, PartBalance, Tracking } from "./types";

// Mirrors the job flow in backend/app/workshop/schemas.py. Decimals arrive
// as strings in JSON.

export type WorkOrderStatus = "open" | "in_progress" | "paused" | "completed" | "invoiced" | "no_charge";
export type Priority = "low" | "normal" | "high" | "urgent";
// Travel time in hours, call-outs, mileage in kilometres, and work bought
// from a supplier ("lego"), which the office adds when the invoice arrives.
export type ChargeKind = "travel_time" | "callout" | "mileage" | "external";
export type PhotoKind = "damage" | "nameplate" | "finished" | "other";

export type Job = {
  id: string;
  order_number: string;
  description: string | null;
  status: WorkOrderStatus;
  created_at: string;
  machine_id: string | null;
  assigned_to: string | null;
  work_text: string | null;
  priority: Priority;
  // "2026-12-07", the day the job is planned for.
  planned_date: string | null;
  // The customer's "Er referens": a name, requisition or PO number.
  customer_reference?: string | null;
  // The start of the running work session, and the seconds of the
  // finished ones.
  timer_started_at: string | null;
  worked_seconds: number;
  billed_hours: string | null;
  // The office's hourly rate for this order; null for the customer's or
  // the company's.
  hourly_rate: string | null;
  completed_at: string | null;
  completed_by: string | null;
  invoiced_at: string | null;
  invoiced_by: string | null;
  // The office's review of a completed job: approved for invoicing, or sent
  // back to the technician for what return_comment asks for.
  approved_at?: string | null;
  approved_by?: string | null;
  returned_at?: string | null;
  returned_by?: string | null;
  return_comment?: string | null;
  // When and by whom the work text was written.
  work_text_edited_at?: string | null;
  work_text_edited_by?: string | null;
  // A call from a customer is an order of its own.
  kind?: "job" | "phone_support";
  // The customer when the order has no machine; else the machine's owner's.
  customer_id?: string | null;
  // The job whose clock stopped when the customer called.
  interrupted_order_id?: string | null;
  campaign_id?: string | null;
  // What the invoice waits for.
  open_holds?: number;
  open_backorders?: number;
};

// A discount for a time: orders created in the period keep it however late
// they are done.
export type Campaign = {
  id: string;
  name: string;
  percent: string;
  starts_on: string;
  ends_on: string;
  on_labor: boolean;
  on_parts: boolean;
  archived_at: string | null;
};

// The invoice waits for this supplier's invoice.
export type InvoiceHold = {
  id: string;
  supplier: string;
  note: string | null;
  // What the supplier is expected to charge, excluding VAT, and when.
  expected_amount?: string | null;
  expected_date?: string | null;
  // Who follows it up.
  responsible_id?: string | null;
  created_by: string;
  created_at: string;
  released_at: string | null;
  released_by: string | null;
};

// One that has not come, on the office's list over every order.
export type OpenInvoiceHold = InvoiceHold & {
  work_order_id: string;
  order_number: string;
  order_status: WorkOrderStatus;
  customer_name: string | null;
  age_days: number;
  // Past the expected date.
  overdue: boolean;
};

export type ReviewKind = "submitted" | "returned" | "approved" | "approval_withdrawn" | "reopened" | "invoice_corrected";

// What may make the invoice wrong (GET .../billing-check). "info" is only
// shown, "confirm" is confirmed by whoever approves, "stop" is corrected
// first.
export type BillingWarning = { code: string; level: "info" | "confirm" | "stop"; text: string; deviation_id?: string | null };

// An invoice of the order, or what took one back: a void of one that never
// left the company, a credit of one that did.
export type InvoiceVersion = {
  id: string;
  version: number;
  kind: "invoice" | "void" | "credit";
  corrects_id: string | null;
  reason: string | null;
  created_at: string;
  created_by: string;
  total_amount: string;
  exported: boolean;
};

// One step between the technician and the office.
export type Review = {
  id: string;
  kind: ReviewKind;
  comment: string | null;
  user_id: string;
  created_at: string;
};

export type BackorderStatus = "to_order" | "ordered" | "received" | "cancelled";

// A part ordered home for this job.
export type Backorder = {
  id: string;
  part_id: string;
  article_number: string;
  name: string;
  unit: string;
  quantity: number;
  received_quantity: number;
  status: BackorderStatus;
  purchase_order_number: string | null;
  expected_date: string | null;
  created_by: string;
  created_at: string;
};

// What was fitted at the same service last time, or on similar jobs.
export type ServiceKit = {
  work_order_id: string;
  order_number: string;
  completed_at: string | null;
  text: string | null;
  interval_hours: number | null;
  // For a job that is no service: how many similar jobs it is based on.
  similar_jobs?: number | null;
  // false: another machine of the same model.
  same_machine: boolean;
  machine_number: string;
  model: string;
  parts: { part_id: string; article_number: string; name: string; unit: string; quantity: number; stock: number }[];
};

export type Customer = {
  id: string;
  name: string;
  // The customer's number in Pyramid; how imports and exports find it.
  customer_number: string | null;
  phone: string | null;
  address: string | null;
  email: string | null;
  org_number: string | null;
  // The customer's own hourly rate; null for the company's.
  hourly_rate: string | null;
  parts_discount_percent: string;
  terms: string | null;
  // One way from the workshop, for the service van's fee.
  distance_km?: string | null;
  archived_at: string | null;
  created_at: string;
};

export type Machine = {
  id: string;
  machine_number: string;
  model: string;
  registration_number: string | null;
  year: number | null;
  customer_id: string;
  notes: string | null;
  archived_at: string | null;
  created_at: string;
};

export type JobLine = {
  part_id: string;
  article_number: string;
  name: string;
  // The article's ordinary shelf; see MaterialEvent for where it was taken.
  location: string | null;
  unit: string;
  quantity: number;
  // The price billed: the office's price on the order, else list_price.
  // Every price is null for a role that does not see prices.
  unit_price: string | null;
  list_price?: string | null;
  price_adjusted?: boolean;
  // Before the customer's discount on parts.
  amount: string | null;
  // Batches and serial numbers on the order, net of returns.
  lots?: DocumentLot[];
};

// One withdrawal to the order or return from it, as the stock ledger has it
// (backend app/workshop/material_trace.py).
export type MaterialEvent = {
  id: string;
  kind: "withdrawal" | "return";
  part_id: string;
  quantity: number;
  // Null for material booked before places were kept.
  location_id: string | null;
  location_code: string | null;
  location_name: string | null;
  is_vehicle: boolean;
  user_id: string;
  created_at: string;
  lots: DocumentLot[];
  // How much more than the place showed was taken.
  shortfall: number;
};

// A change of an order's discount, price or hours (the audit log's row).
export type PriceChange = {
  id: string;
  created_at: string;
  actor_id: string | null;
  actor_email: string | null;
  action: string;
  details: Record<string, unknown>;
};

export type WorkSession = {
  id: string;
  // Both null for the time worked before sessions were recorded.
  user_id: string | null;
  started_at: string | null;
  ended_at: string | null;
  // Up to now for the running session.
  seconds: number;
  // What the clock said, and who corrected it; null when never corrected.
  // original_ended_at is null for a clock that still ran.
  original_started_at?: string | null;
  original_ended_at?: string | null;
  adjusted_at?: string | null;
  adjusted_by?: string | null;
  adjust_reason?: string | null;
};

export type JobCharge = {
  id: string;
  kind: ChargeKind;
  quantity: string;
  note: string | null;
  user_id: string;
  created_at: string;
  // Null when no price is set for the kind.
  unit_price: string | null;
  // The office set this row's price.
  price_adjusted?: boolean;
  amount: string | null;
  // The day of a service van trip, and whether that day's fee was already
  // on the order (then nothing was added).
  trip_date?: string | null;
  included?: boolean;
};

export type JobPhoto = {
  id: string;
  work_order_id: string;
  machine_id: string | null;
  kind: PhotoKind;
  caption: string | null;
  width: number;
  height: number;
  user_id: string;
  created_at: string;
};

export type MachineHistoryEntry = {
  work_order_id: string;
  order_number: string;
  status: WorkOrderStatus;
  completed_at: string | null;
  completed_by: string | null;
  text: string | null;
  // Parts fitted, net of returns.
  parts: { part_id: string; article_number: string; name: string; unit: string; quantity: number }[];
  photos: JobPhoto[];
};

// A work text that lost to a concurrent one; the later text wins and this
// one is kept (backend WorkOrderTextVersionDB).
export type TextVersion = {
  id: string;
  text: string;
  reason: "replaced" | "older_edit";
  written_by: string | null;
  written_at: string | null;
  saved_at: string;
};

export type JobDetail = {
  work_order: Job;
  customer: Customer | null;
  machine: Machine | null;
  machine_history: MachineHistoryEntry[];
  lines: JobLine[];
  // Missing in a job a phone saved before this was added.
  material_events?: MaterialEvent[];
  sessions: WorkSession[];
  charges: JobCharge[];
  photos: JobPhoto[];
  text_versions: TextVersion[];
  hourly_rate: string | null;
  hours: string;
  labor_amount: string | null;
  parts_amount: string | null;
  // Travel, call-outs and mileage with a price.
  charges_amount: string | null;
  // Rows without a price, left out of the total.
  unpriced_charges: number;
  // Excluding VAT; basis has the VAT.
  total_amount: string | null;
  // Null for a role that does not see prices.
  basis: InvoiceBasis | null;
  // What the basis says besides its rows: who, when, which order.
  invoice_facts?: InvoiceFacts;
  campaign?: Campaign | null;
  invoice_holds?: InvoiceHold[];
  backorders?: Backorder[];
  // Newest first.
  reviews?: Review[];
  // Every invoice and correction of the order, oldest first; empty for a
  // role that does not see prices.
  invoices?: InvoiceVersion[];
  // The service template it follows, and what to check. Missing in a job a
  // phone saved before this was added.
  template?: JobTemplate | null;
  checks?: JobCheck[];
};

export type InvoiceFacts = {
  customer_number: string | null;
  customer_reference?: string | null;
  // What the customer ordered.
  order_text: string | null;
  // The first and last day work was done ("2026-12-14").
  work_from: string | null;
  work_to: string | null;
  technicians: string[];
  machine_number: string | null;
  registration_number: string | null;
};

export type InvoiceLineKind = "labor" | ChargeKind | "part";

export type InvoiceBasisLine = {
  kind: InvoiceLineKind;
  // The part or the travel row the line comes from.
  ref_id: string | null;
  article_number: string | null;
  description: string;
  quantity: number;
  unit: string;
  // Null for a travel row without a price.
  unit_price: string | null;
  // At the ordinary price, and what the discount takes off. Missing in a
  // job a phone saved before this was added.
  gross_amount?: string | null;
  discount_percent: string;
  discount_amount?: string | null;
  // Who gave it; the campaign and the customer's own are never added.
  discount_source?: "campaign" | "customer" | null;
  amount: string | null;
  price_adjusted: boolean;
};

// Who and what a frozen basis was billed for, as it was then.
export type BilledTo = {
  customer_name: string | null;
  customer_org_number: string | null;
  customer_address: string | null;
  customer_email: string | null;
  customer_terms: string | null;
  machine: string | null;
  work_text: string | null;
};

// The invoice basis: frozen once invoiced, else as it stands with today's
// prices (backend/app/workshop/billing.py).
export type InvoiceBasis = {
  frozen: boolean;
  // The prices are those approved then, whatever the registers say now.
  locked_at?: string | null;
  created_at: string | null;
  created_by: string | null;
  lines: InvoiceBasisLine[];
  // Frozen only.
  billed_to: BilledTo | null;
  hourly_rate: string;
  rate_source: "order" | "customer" | "company" | "frozen";
  parts_discount_percent: string;
  labor_discount_percent?: string;
  vat_percent: string;
  gross_amount?: string;
  discount_amount?: string;
  net_amount: string;
  vat_amount: string;
  total_amount: string;
  unpriced: number;
};

// The company's prices excluding VAT (GET /workshop/prices).
export type Prices = {
  hourly_rate: string;
  travel_rate: string | null;
  callout_fee: string | null;
  mileage_rate: string | null;
  vat_percent: string;
  // The service van: a fixed fee within this distance, mileage beyond it.
  callout_radius_km?: string;
  // Added to the purchase price of parts and supplier's work without a price.
  parts_markup_percent?: string | null;
  // Calls no longer than this are not invoiced.
  free_support_minutes?: number;
  // The clock starts when the technician opens the order.
  auto_start_clock?: boolean;
  configured: boolean;
  updated_at: string | null;
  updated_by: string | null;
};

// The part fields the job flow uses (GET /workshop/parts).
export type StockPart = {
  id: string;
  article_number: string;
  name: string;
  stock_quantity: number;
  unit: string;
  // false: litres, metres... taken with up to three decimals.
  whole_units: boolean;
  unit_price?: string | null;
  // Code of the part's location (its shelf).
  location?: string | null;
  default_location_id?: string | null;
  // Stock per location; the technician takes from their van.
  stock_balances?: PartBalance[];
  needs_count?: boolean;
  aliases?: string[];
  // A scan of a package barcode means `factor` units.
  barcodes?: { code: string; package: string | null; factor: number }[];
  tracking?: Tracking;
  tracks_best_before?: boolean;
};

// is_active: false for one who no longer can sign in.
export type Person = { id: string; email: string; is_active?: boolean };
