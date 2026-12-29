// Servicemallar: what a kind of job normally takes (backend
// templates_service.py). Pure, so tests/serviceTemplates.test.ts can check
// it.

import { parseQuantity } from "./quantities.ts";

export type TemplateBilling = "normal" | "fixed_price" | "agreement";

export type TemplatePart = { part_id: string; article_number: string; name: string; unit: string; quantity: number };

export type ServiceTemplate = {
  id: string;
  name: string;
  description: string | null;
  interval_hours: number | null;
  keywords: string[];
  machines: string[];
  expected_hours: string | null;
  billing: TemplateBilling;
  checkpoints: string[];
  parts: (TemplatePart & { alternatives: TemplatePart[] })[];
  archived_at: string | null;
};

export type JobCheck = { id: string; text: string; done_at: string | null; done_by: string | null };
export type JobTemplate = { id: string; name: string; billing: TemplateBilling; expected_hours: string | null };

export const TEMPLATE_BILLING_LABELS: Record<TemplateBilling, string> = {
  normal: "Material debiteras som vanligt",
  fixed_price: "Materialet ingår i fast pris",
  agreement: "Materialet ingår i serviceavtal",
};

// Common jobs to start a template from. Only words: the articles are the
// company's own, so none are filled in.
export type TemplatePreset = Pick<ServiceTemplate, "name" | "interval_hours" | "keywords" | "checkpoints">;

export const TEMPLATE_PRESETS: readonly TemplatePreset[] = [
  { name: "Oljebyte", interval_hours: null, keywords: ["oljebyte", "byta olja"], checkpoints: ["Oljenivå kontrollerad efter provkörning", "Inget läckage vid filter och plugg"] },
  { name: "Årsservice", interval_hours: null, keywords: ["årsservice", "årlig service"], checkpoints: ["Vätskenivåer", "Slangar och kopplingar", "Batteri och laddning", "Bromsar", "Belysning"] },
  { name: "1000-timmarsservice", interval_hours: 1000, keywords: ["1000 timmar"], checkpoints: ["Oljor och filter bytta", "Slangar och kopplingar", "Remmar", "Provkörd"] },
  { name: "Bromsservice", interval_hours: null, keywords: ["broms"], checkpoints: ["Belägg och skivor mätta", "Bromsvätska kontrollerad", "Provbromsad"] },
  { name: "Hydraulikservice", interval_hours: null, keywords: ["hydraul"], checkpoints: ["Hydrauloljans nivå", "Slangar och kopplingar", "Cylindrar täta", "Arbetstryck kontrollerat"] },
  { name: "Filterbyte", interval_hours: null, keywords: ["filterbyte", "byta filter"], checkpoints: ["Tätningar bytta", "Inget läckage efter start"] },
  { name: "Maskinunderhåll", interval_hours: null, keywords: ["underhåll"], checkpoints: ["Smörjpunkter", "Slitdelar kontrollerade", "Maskinen rengjord"] },
];

export type PartRow = { part: { id: string; article_number: string; name: string; unit: string; whole_units?: boolean }; amount: string; alternatives: PartRow[] };

export type TemplateForm = {
  name: string;
  description: string;
  interval: string;
  keywords: string;
  machines: string;
  hours: string;
  billing: TemplateBilling;
  checkpoints: string;
  parts: PartRow[];
};

const amountText = (value: number) => String(value).replace(".", ",");
const words = (text: string) => [...new Set(text.split(/[,\n]/).map((word) => word.trim()).filter(Boolean))];
const lines = (text: string) => [...new Set(text.split("\n").map((line) => line.trim()).filter(Boolean))];

export function emptyForm(preset?: TemplatePreset): TemplateForm {
  return {
    name: preset?.name ?? "",
    description: "",
    interval: preset?.interval_hours ? String(preset.interval_hours) : "",
    keywords: preset?.keywords.join(", ") ?? "",
    machines: "",
    hours: "",
    billing: "normal",
    checkpoints: preset?.checkpoints.join("\n") ?? "",
    parts: [],
  };
}

export function templateForm(template: ServiceTemplate, wholeUnits: (partId: string) => boolean): TemplateForm {
  const row = (part: TemplatePart): PartRow => ({
    part: { id: part.part_id, article_number: part.article_number, name: part.name, unit: part.unit, whole_units: wholeUnits(part.part_id) },
    amount: amountText(part.quantity),
    alternatives: [],
  });
  return {
    name: template.name,
    description: template.description ?? "",
    interval: template.interval_hours ? String(template.interval_hours) : "",
    keywords: template.keywords.join(", "),
    machines: template.machines.join(", "),
    hours: template.expected_hours ? amountText(Number(template.expected_hours)) : "",
    billing: template.billing,
    checkpoints: template.checkpoints.join("\n"),
    parts: template.parts.map((part) => ({ ...row(part), alternatives: part.alternatives.map(row) })),
  };
}

/** What is sent, or the first thing that is wrong. */
export function templatePayload(form: TemplateForm): { body: Record<string, unknown> } | { problem: string } {
  if (form.name.trim().length < 2) return { problem: "Ge mallen ett namn." };
  const interval = form.interval.trim() ? Number(form.interval.trim()) : null;
  if (interval !== null && (!Number.isInteger(interval) || interval < 1 || interval > 100_000)) return { problem: "Skriv intervallet i hela timmar, till exempel 1000." };
  const hours = form.hours.trim() ? Number(form.hours.trim().replace(",", ".")) : null;
  if (hours !== null && !(hours > 0 && hours <= 1000)) return { problem: "Skriv arbetstiden i timmar, till exempel 3,5." };
  const keywords = words(form.keywords);
  const machines = words(form.machines);
  if ([...keywords, ...machines].some((word) => word.length < 2)) return { problem: "Sökord och modeller behöver minst två tecken." };
  const seen = new Set<string>();
  const line = (row: PartRow): { part_id: string; quantity: number } | string => {
    if (seen.has(row.part.id)) return `${row.part.article_number} finns två gånger i mallen.`;
    seen.add(row.part.id);
    const quantity = parseQuantity(row.amount, { unit: row.part.unit, whole_units: row.part.whole_units ?? true });
    return quantity === null ? `Ange antalet för ${row.part.article_number}.` : { part_id: row.part.id, quantity };
  };
  const parts = [];
  for (const row of form.parts) {
    const main = line(row);
    if (typeof main === "string") return { problem: main };
    const alternatives = [];
    for (const other of row.alternatives) {
      const each = line(other);
      if (typeof each === "string") return { problem: each };
      alternatives.push(each);
    }
    parts.push({ ...main, alternatives });
  }
  return {
    body: {
      name: form.name.trim(),
      description: form.description.trim() || null,
      interval_hours: interval,
      keywords,
      machines,
      expected_hours: hours === null ? null : hours.toFixed(2),
      billing: form.billing,
      checkpoints: lines(form.checkpoints),
      parts,
    },
  };
}
