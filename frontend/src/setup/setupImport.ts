// "Lägg upp lagret": the labels, rules and texts of the page that reads a
// company's own lists (articles with balances, customers, machines) into
// the app. Pure, so tests/setupImport.test.ts can check it. The backend is
// backend/app/workshop/setup_import.py.

import { can, type UserRole } from "../shared/roles.ts";

export type SetupEntity = "parts" | "customers" | "machines" | "prices";

export const SETUP_ENTITIES: SetupEntity[] = ["parts", "customers", "machines", "prices"];

/** Who may read in and take out each list, like the backend. */
export function entitiesFor(role: UserRole): SetupEntity[] {
  return SETUP_ENTITIES.filter((entity) =>
    can(role, entity === "parts" || entity === "prices" ? "manage_parts" : "manage_registry"),
  );
}

export type Mapping = Record<string, string | null>;

export type FileDescription = {
  kind: "xlsx" | "csv";
  sheet: string | null;
  headers: string[];
  sample: (string | null)[][];
  rows: number;
  entity: SetupEntity;
  // The system that wrote the file, when its column titles tell.
  source: "winbas" | "pyramid" | null;
  suggestions: Record<SetupEntity, Mapping>;
  // Fields whose column was guessed from its values, not its title.
  guessed: Record<SetupEntity, string[]>;
};

export type SetupProblem = { code: string; row?: number; field?: string; column?: string; value?: string };

export type SetupChange = {
  row: number;
  action: "created" | "updated" | "linked";
  key: string;
  name: string;
  owner?: string;
  fields: Record<string, { from: unknown; to: unknown }>;
};

export type SetupResult = {
  entity: SetupEntity;
  rows: number;
  created: number;
  updated: number;
  unchanged: number;
  // Rows the user left out, and rows with corrected values.
  skipped: number;
  corrected: number;
  errors: number;
  error_rows: number[];
  problems: SetupProblem[];
  // What can be read but looks odd: for the user to judge.
  warning_count: number;
  warnings: SetupProblem[];
  examples: SetupChange[];
  new_customers: string[];
  new_suppliers: string[];
  new_locations: string[];
  opening_balances: number;
  balances_kept: number;
  // The latest import of exactly this file, unless it was undone.
  already_imported: { run_id: string; created_at: string; file_name: string; created_by: string | null } | null;
  saved: boolean;
  run_id: string | null;
  control: StockControl | null;
  // What a supplier's price file says beside its rows.
  prices: PriceFileInfo | null;
};

export type PriceFileInfo = {
  supplier: string;
  not_ours: number;
  not_ours_examples: { row: number; number: string; name: string | null; purchase_price: string | null }[];
  not_in_file: number;
  not_in_file_examples: { article_number: string; name: string; number: string }[];
  raised: number;
  lowered: number;
  average_percent: string | null;
  discontinued: number;
  new_numbers: number;
};

/** What the stock or register was before and after an import, and the
 * differences the import itself does not explain. */
export type StockControl = {
  before: Record<string, string | number>;
  after: Record<string, string | number>;
  unexplained: Record<string, string | number>;
};

// New values the user gave in the page: {row: {field: value}}.
export type Corrections = Record<number, Record<string, string>>;

export type SetupSystem = "pyramid" | "winbas" | "fortnox" | "other";

export const SYSTEM_LABELS: Record<SetupSystem, string> = {
  pyramid: "Pyramid",
  winbas: "Winbas",
  fortnox: "Fortnox",
  other: "Annat system eller egen lista",
};

// `extra`: shown when the file has it or the user asks for more fields.
export type SetupField = { name: string; label: string; hint?: string; required?: boolean; extra?: boolean };

export const ENTITY_LABELS: Record<SetupEntity, { title: string; short: string; noun: [string, string] }> = {
  parts: { title: "Artiklar och lagersaldo", short: "Artiklar", noun: ["artikel", "artiklar"] },
  customers: { title: "Kunder", short: "Kunder", noun: ["kund", "kunder"] },
  machines: { title: "Maskiner", short: "Maskiner", noun: ["maskin", "maskiner"] },
  prices: { title: "Leverantörens prisfil", short: "Prisfil", noun: ["artikel", "artiklar"] },
};

export const ENTITY_HINTS: Record<SetupEntity, string> = {
  parts:
    "Artikelnummer och benämning räcker. Saldo blir startsaldo för nya artiklar, på sin lagerplats eller på huvudlagret; artiklar som redan finns behåller sitt saldo.",
  customers:
    "Namn räcker. Med kundnummer hittas kunden igen nästa gång. Adress, postnummer och ort slås ihop till en adress.",
  machines:
    "Modell och ägare räcker. Ägaren hittas på kundnummer eller namn; finns den inte läggs den till som ny kund. Maskiner utan nummer får nästa lediga MK-nummer.",
  prices:
    "Uppdaterar bara artiklar ni redan har, hittade på leverantörens artikelnummer. Resten av filen räknas men läggs inte upp. En ersättningsartikel visas som upplysning; appen säger aldrig att den passar.",
};

// The fields in the order the page shows them, the backend's order.
export const SETUP_FIELDS: Record<SetupEntity, SetupField[]> = {
  parts: [
    { name: "article_number", label: "Artikelnummer", required: true },
    { name: "name", label: "Benämning", hint: "Behövs för nya artiklar" },
    { name: "description", label: "Beskrivning" },
    { name: "unit", label: "Enhet", hint: "Tomt blir st" },
    { name: "unit_price", label: "Pris (utpris)" },
    { name: "purchase_price", label: "Inpris" },
    { name: "quantity", label: "Saldo", hint: "Startsaldo för nya artiklar" },
    { name: "min_level", label: "Beställningspunkt" },
    { name: "max_level", label: "Maxlager", extra: true },
    { name: "location", label: "Lagerplats", hint: "Hyllor som saknas läggs upp", extra: true },
    { name: "supplier_name", label: "Leverantör", hint: "Leverantörer som saknas läggs upp", extra: true },
    { name: "supplier_article_number", label: "Leverantörens artikelnummer", extra: true },
    { name: "lead_time_days", label: "Ledtid (dagar)", extra: true },
    { name: "barcode", label: "Streckkod", extra: true },
    { name: "old_number", label: "Tidigare artikelnummer", hint: "Går att söka på", extra: true },
  ],
  customers: [
    { name: "customer_number", label: "Kundnummer" },
    { name: "name", label: "Namn", required: true },
    { name: "org_number", label: "Organisationsnummer" },
    { name: "address", label: "Adress" },
    { name: "postal_code", label: "Postnummer" },
    { name: "city", label: "Ort" },
    { name: "phone", label: "Telefon" },
    { name: "email", label: "E-post" },
    { name: "hourly_rate", label: "Timpris" },
    { name: "parts_discount_percent", label: "Rabatt på delar (%)" },
    { name: "terms", label: "Betalningsvillkor" },
  ],
  machines: [
    { name: "machine_number", label: "MK-nummer", hint: "Tomt: nästa lediga" },
    { name: "make", label: "Fabrikat" },
    { name: "model", label: "Modell", hint: "Modell eller fabrikat behövs" },
    { name: "registration_number", label: "Registreringsnummer" },
    { name: "serial_number", label: "Serienummer", hint: "Sparas i anteckningen" },
    { name: "year", label: "Årsmodell" },
    { name: "notes", label: "Anteckning" },
    { name: "customer_number", label: "Ägarens kundnummer" },
    { name: "customer_name", label: "Ägare (kundnamn)", hint: "Kundnummer eller namn behövs" },
  ],
  prices: [
    { name: "supplier_article_number", label: "Leverantörens artikelnummer", required: true },
    { name: "name", label: "Benämning", hint: "Bara för att visa, ändrar inget" },
    { name: "purchase_price", label: "Ert inpris (netto)" },
    { name: "unit_price", label: "Nytt utpris", hint: "Välj bara om era utpriser ska följa filen" },
    { name: "new_number", label: "Nytt artikelnummer", hint: "Samma artikel med nytt nummer" },
    { name: "replacement_number", label: "Ersätts av", hint: "En annan artikel, visas som upplysning" },
    { name: "discontinued", label: "Utgången", hint: "Till exempel Ja, X eller Utgått" },
    { name: "min_order_quantity", label: "Minsta beställning" },
    { name: "lead_time_days", label: "Ledtid (dagar)" },
  ],
};

/** One line on what the app recognised in the file, or "" when nothing
 * was chosen for the user. */
export function recognisedText(description: FileDescription, entity: SetupEntity): string {
  const chosen = Object.values(description.suggestions[entity] ?? {}).filter(Boolean).length;
  if (chosen === 0) return "";
  const system = description.source === "winbas" ? "Winbas" : description.source === "pyramid" ? "Pyramid" : "";
  const columns = chosen === 1 ? "1 kolumn" : `${chosen} kolumner`;
  return system
    ? `Filen känns igen som en export från ${system}. ${columns} är redan valda, kolla dem och gå vidare.`
    : `${columns} är redan valda utifrån rubrikerna och innehållet. Kolla dem och gå vidare.`;
}

/** Whether the field's column was guessed from its values and is still
 * the one the app picked. */
export function guessedFromValues(description: FileDescription, entity: SetupEntity, field: string, mapping: Mapping): boolean {
  return (description.guessed?.[entity] ?? []).includes(field) && mapping[field] === description.suggestions[entity]?.[field];
}

export function fieldLabel(entity: SetupEntity, name: string | undefined): string {
  return SETUP_FIELDS[entity].find((field) => field.name === name)?.label ?? name ?? "";
}

/** What is missing before the file can be checked; empty when nothing. */
export function mappingProblems(entity: SetupEntity, mapping: Mapping): string[] {
  const chosen = (name: string) => Boolean(mapping[name]);
  const problems: string[] = [];
  for (const field of SETUP_FIELDS[entity]) {
    if (field.required && !chosen(field.name)) problems.push(`Välj vilken kolumn som är ${field.label.toLowerCase()}.`);
  }
  if (entity === "machines") {
    if (!chosen("model") && !chosen("make")) problems.push("Välj vilken kolumn som är modell eller fabrikat.");
    if (!chosen("customer_number") && !chosen("customer_name")) problems.push("Välj vilken kolumn som är ägaren.");
  }
  const used = new Map<string, string[]>();
  for (const field of SETUP_FIELDS[entity]) {
    const column = mapping[field.name];
    if (column) used.set(column, [...(used.get(column) ?? []), field.label]);
  }
  for (const [column, labels] of used) {
    if (labels.length > 1) problems.push(`Kolumnen ${column} är vald för både ${labels.join(" och ")}.`);
  }
  return problems;
}

/** The mapping with only this list's fields, unchosen as null. */
export function cleanMapping(entity: SetupEntity, mapping: Mapping): Mapping {
  return Object.fromEntries(SETUP_FIELDS[entity].map((field) => [field.name, mapping[field.name] || null]));
}

/** The first value of a column in the file's first rows, as an example. */
export function exampleValue(description: FileDescription, column: string | null | undefined): string {
  if (!column) return "";
  const index = description.headers.indexOf(column);
  if (index < 0) return "";
  for (const row of description.sample) {
    const value = row[index];
    if (value) return value;
  }
  return "";
}

function count(n: number, [one, many]: [string, string]): string {
  return `${n.toLocaleString("sv-SE")} ${n === 1 ? one : many}`;
}

function plural(n: number, one: string, many: string): string {
  return n === 1 ? one : many;
}

/** "12 nya artiklar, 3 ändras, 40 är redan som i filen." */
export function resultSummary(result: SetupResult): string {
  const noun = ENTITY_LABELS[result.entity].noun;
  const parts: string[] = [];
  if (result.created)
    parts.push(`${result.created.toLocaleString("sv-SE")} ${plural(result.created, `ny ${noun[0]}`, `nya ${noun[1]}`)}`);
  if (result.updated) parts.push(`${result.updated.toLocaleString("sv-SE")} ändras`);
  if (result.unchanged) parts.push(`${result.unchanged.toLocaleString("sv-SE")} är redan som i filen`);
  if (!parts.length) return "Filen har inga rader att lägga in.";
  const text = parts.join(", ");
  return `${text.charAt(0).toUpperCase()}${text.slice(1)}.`;
}

function namesText(names: string[], one: string, many: string, what: string): string {
  const more = names.length > 5 ? " med flera" : "";
  return `${plural(names.length, one, many)} ${what}: ${names.slice(0, 5).join(", ")}${more}.`;
}

/** The extra lines under the summary: balances and new customers. */
export function resultDetails(result: SetupResult): string[] {
  const lines: string[] = [];
  if (result.opening_balances)
    lines.push(
      `${count(result.opening_balances, ["ny artikel", "nya artiklar"])} får startsaldo${result.new_locations.length ? "" : " på huvudlagret"}.`,
    );
  if (result.new_locations.length) lines.push(namesText(result.new_locations, "Ny lagerplats", "Nya lagerplatser", "läggs upp på huvudlagret"));
  if (result.new_suppliers.length) lines.push(namesText(result.new_suppliers, "Ny leverantör", "Nya leverantörer", "läggs upp"));
  if (result.skipped) lines.push(`${count(result.skipped, ["rad", "rader"])} hoppas över.`);
  if (result.corrected) lines.push(`${count(result.corrected, ["rad", "rader"])} är rättade här på sidan.`);
  if (result.balances_kept)
    lines.push(
      `${count(result.balances_kept, ["artikel", "artiklar"])} finns redan och behåller sitt saldo. Gör en inventering om saldot ska ändras.`,
    );
  if (result.new_customers.length) {
    const names = result.new_customers.slice(0, 5).join(", ");
    const more = result.new_customers.length > 5 ? " med flera" : "";
    lines.push(`${plural(result.new_customers.length, "Ny kund", "Nya kunder")} läggs till som ägare: ${names}${more}.`);
  }
  return lines;
}

const PROBLEMS: Record<string, string> = {
  required: "saknar värde",
  invalid_number: "är inget tal",
  too_many_decimals: "har för många decimaler",
  negative: "får inte vara negativt",
  too_large: "är för stort",
  over_100_percent: "är över 100 %",
  too_long: "är för långt",
  invalid_email: "är ingen giltig e-postadress",
  duplicate_key: "finns redan längre upp i filen",
  number_is_barcode: "är redan en streckkod på en annan artikel",
  invalid_article_number: "innehåller tecken som inte får finnas i ett artikelnummer",
  required_for_new: "behövs för en ny artikel",
  not_whole: "måste vara ett heltal för artiklar i hela enheter (st)",
  over_max_level: "är högre än artikelns maxnivå",
  invalid_year: "är ingen årsmodell (ett år mellan 1900 och 2100)",
  unknown_customer: "är ingen kund; lägg till kundnamnet i filen så skapas kunden",
  invalid_days: "är inget antal dagar mellan 0 och 365",
  invalid_location: "kan inte vara en lagerplats (högst 30 tecken)",
  location_is_vehicle: "är en servicebil, inte en hylla",
  unknown_location: "finns inte bland lagerplatserna",
  supplier_archived: "är en arkiverad leverantör; ta fram den igen först",
  barcode_taken: "är redan en streckkod eller ett artikelnummer på en annan artikel",
  number_taken: "är redan ett nummer på en annan artikel",
  invalid_flag: "är varken ja eller nej",
  // Warnings.
  own_number: "hittades på ert eget artikelnummer. Kolla att det är samma artikel; leverantören sätts på den",
  other_supplier: "är ert artikelnummer på en vara från en annan leverantör. Den ändras inte",
  price_moved: "ändras med mer än hälften (nu / i filen)",
  discontinued_empty: "är utgången och slut i lagret",
  similar_number: "liknar ett nummer som redan finns (filens / det som finns). Kolla inledande nollor och bindestreck",
  unusual_unit: "är ingen vanlig enhet",
  cost_over_price: "är högre än försäljningspriset",
  price_jump: "ändras mer än fem gånger (nu / i filen). Kolla decimaltecknet",
  broken_letters: "har trasiga bokstäver. Spara filen igen som CSV UTF-8 eller Excel",
};

/** One error in Swedish: "Rad 4, Pris (kolumn Utpris): är inget tal: tolv." */
export function problemText(entity: SetupEntity, problem: SetupProblem): string {
  const where = problem.row ? `Rad ${problem.row}` : "Filen";
  const field = problem.field ? `, ${fieldLabel(entity, problem.field)}` : "";
  const column = problem.column && problem.column !== fieldLabel(entity, problem.field) ? ` (kolumn ${problem.column})` : "";
  const message = PROBLEMS[problem.code] ?? problem.code;
  return `${where}${field}${column}: ${message}${problem.value ? `: ${problem.value}` : ""}.`;
}

// Shown in the title of an example row, so not again in its details.
const TITLE_FIELDS = new Set(["article_number", "name", "customer_number", "machine_number", "model"]);

/** A value as the page shows it: numbers the Swedish way (1 290, 35,5). */
export function shownValue(value: unknown): string {
  if (value === null || value === undefined || value === "") return "tomt";
  const text = String(value);
  if (/^-?\d+(\.\d+)?$/.test(text)) return Number(text).toLocaleString("sv-SE", { maximumFractionDigits: 3 });
  return text;
}

/** What changes on one example row, in words, in the page's field order:
 * "Pris (utpris): 100 → 120, Saldo: 9". */
export function changeText(entity: SetupEntity, change: SetupChange): string {
  const shown = SETUP_FIELDS[entity]
    .filter((field) => field.name in change.fields && !(change.action === "created" && TITLE_FIELDS.has(field.name)))
    .map((field) => {
      const value = change.fields[field.name]!;
      const to = shownValue(value.to);
      if (change.action === "created" || value.from === null || value.from === undefined) return `${field.label}: ${to}`;
      return `${field.label}: ${shownValue(value.from)} → ${to}`;
    });
  // Fields shown under another name: the address put together, a new owner.
  if (change.fields.address && !shown.some((line) => line.startsWith("Adress")))
    shown.push(`Adress: ${shownValue(change.fields.address.to)}`);
  if (change.fields.customer_id) shown.push("Ny ägare");
  return shown.join(", ");
}

// Templates for a company without a system to export from: the columns
// the page suggests on its own.
const TEMPLATES: Record<SetupEntity, string[][]> = {
  parts: [
    ["Artikelnr", "Benämning", "Enhet", "Pris", "Inpris", "Saldo", "Beställningspunkt"],
    ["BR-1001", "Bromsskiva fram", "st", "1450", "980", "4", "2"],
    ["OL-1040", "Motorolja 10W-40", "l", "89,50", "55", "60", "20"],
  ],
  customers: [
    ["Kundnr", "Namn", "Orgnr", "Adress", "Postnr", "Ort", "Telefon", "E-post"],
    ["10045", "Ekholms Åkeri AB", "556677-8899", "Industrivägen 4", "745 37", "Enköping", "070-174 06 11", "info@ekholm.se"],
  ],
  machines: [
    ["MK-nr", "Fabrikat", "Modell", "Regnr", "Årsmodell", "Serienr", "Kundnr", "Kund"],
    ["", "Volvo", "L60H", "ABC123", "2018", "", "10045", "Ekholms Åkeri AB"],
  ],
  prices: [
    ["Artikelnr", "Benämning", "Nettopris", "Nytt artikelnummer", "Ersätts av", "Utgått", "Minsta order", "Ledtid"],
    ["F-100", "Oljefilter", "84,50", "", "", "", "5", "3"],
  ],
};

/** A template as CSV that Excel opens with Swedish letters (UTF-8 with a
 * byte order mark, semicolons). */
export function templateCsv(entity: SetupEntity): string {
  const cell = (text: string) => (/[;"\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text);
  return `\ufeff${TEMPLATES[entity].map((row) => row.map(cell).join(";")).join("\r\n")}\r\n`;
}

export const TEMPLATE_NAMES: Record<SetupEntity, string> = {
  parts: "mall-artiklar.csv",
  customers: "mall-kunder.csv",
  machines: "mall-maskiner.csv",
  prices: "mall-prisfil.csv",
};

/** What a price file says beside the rows that change something. */
export function priceFileLines(info: PriceFileInfo): string[] {
  const lines: string[] = [];
  if (info.raised || info.lowered) {
    const average = info.average_percent === null ? "" : `, i snitt ${percentText(info.average_percent)}`;
    lines.push(`Inpriset höjs på ${count(info.raised, ["artikel", "artiklar"])} och sänks på ${info.lowered}${average}.`);
  }
  if (info.new_numbers) lines.push(`${count(info.new_numbers, ["artikel får", "artiklar får"])} nytt leverantörsnummer. Det gamla går att söka på.`);
  if (info.discontinued) lines.push(`${count(info.discontinued, ["artikel har", "artiklar har"])} utgått hos leverantören.`);
  if (info.not_ours) lines.push(`${count(info.not_ours, ["rad", "rader"])} gäller artiklar ni inte har. De läggs inte upp.`);
  if (info.not_in_file)
    lines.push(`${count(info.not_in_file, ["av era artiklar", "av era artiklar"])} från ${info.supplier} finns inte i filen och ändras inte.`);
  return lines;
}

function percentText(value: string): string {
  const number = Number(value);
  return `${number > 0 ? "+" : ""}${number.toLocaleString("sv-SE", { maximumFractionDigits: 1 })} %`;
}

// What the user decided about the file's rows: left out, or corrected.
export type Choices = { exclude: number[]; corrections: Corrections };

export const NO_CHOICES: Choices = { exclude: [], corrections: {} };

/** The choices as the file is read with these columns: a correction in a
 * column no longer used is dropped. */
export function keptChoices(choices: Choices, mapping: Mapping): Choices {
  const corrections: Corrections = {};
  for (const [row, values] of Object.entries(choices.corrections)) {
    const kept = Object.fromEntries(Object.entries(values).filter(([field]) => mapping[field]));
    if (Object.keys(kept).length) corrections[Number(row)] = kept;
  }
  return { exclude: choices.exclude, corrections };
}

/** Whether a check still describes what would be saved: same file, list
 * and columns. */
export function checkStillValid(
  checked: { file: File; entity: SetupEntity; mapping: Mapping } | null,
  file: File | null,
  entity: SetupEntity,
  mapping: Mapping,
): boolean {
  if (!checked || checked.file !== file || checked.entity !== entity) return false;
  const now = cleanMapping(entity, mapping);
  const then = cleanMapping(entity, checked.mapping);
  return SETUP_FIELDS[entity].every((field) => now[field.name] === then[field.name]);
}

/** The text of the error report: every error and warning, one per row, as
 * a CSV that Excel opens. A value that would start a formula is text. */
export function problemReportCsv(entity: SetupEntity, result: Pick<SetupResult, "problems" | "warnings">): string {
  const cell = (value: string) => {
    const text = /^[=+\-@\t\r]/.test(value) ? `'${value}` : value;
    return /[;"\n\r]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
  };
  const line = (kind: string, problem: SetupProblem) =>
    [kind, String(problem.row ?? ""), fieldLabel(entity, problem.field), problem.column ?? "", problem.value ?? "", PROBLEMS[problem.code] ?? problem.code]
      .map(cell)
      .join(";");
  const rows = [...result.problems.map((each) => line("Fel", each)), ...result.warnings.map((each) => line("Kontrollera", each))];
  return `\ufeff${["Typ;Rad;Fält;Kolumn;Värde;Vad som är fel", ...rows].join("\r\n")}\r\n`;
}

const CONTROL_LABELS: Record<string, string> = {
  parts: "Artiklar",
  quantity: "Antal i lager",
  value: "Lagervärde (inpris)",
  customers: "Kunder",
  machines: "Maskiner",
};

export type ControlRow = { name: string; label: string; before: string; after: string; difference: string | null };

/** The rows of the table with the stock before and after. */
export function controlRows(control: StockControl): ControlRow[] {
  const shown = (name: string, value: string | number | undefined) =>
    name === "value" ? `${Number(value ?? 0).toLocaleString("sv-SE", { maximumFractionDigits: 0 })} kr` : shownValue(value ?? 0);
  return Object.keys(control.after).map((name) => ({
    name,
    label: CONTROL_LABELS[name] ?? name,
    before: shown(name, control.before[name]),
    after: shown(name, control.after[name]),
    difference: name in control.unexplained ? shown(name, control.unexplained[name]) : null,
  }));
}

/** Whether the import did exactly what it said. One with differences
 * nobody can explain is not called done. */
export function whollyDone(control: StockControl): boolean {
  return Object.keys(control.unexplained).length === 0;
}

// -------------------------
// The history (GET /workshop/setup-import/runs)
// -------------------------

export type ImportRun = {
  id: string;
  entity: SetupEntity;
  system: SetupSystem;
  // Whose price file it was.
  supplier_name: string | null;
  file_name: string;
  counts: Record<string, number>;
  control: StockControl;
  status: "done" | "partly_undone" | "undone";
  created_at: string;
  created_by: string | null;
  undone_at: string | null;
  undone_by: string | null;
  has_skipped: boolean;
};

export type ImportRunDetail = ImportRun & {
  mapping: Record<string, string>;
  outcomes: Record<string, number>;
  changes: {
    object_type: string;
    label: string;
    created: boolean;
    fields: Record<string, { from: unknown; to: unknown }>;
    outcome: "undone" | "zeroed" | "kept" | null;
    reason: string | null;
  }[];
};

export type UndoReport = {
  undone: number;
  zeroed: number;
  kept: number;
  examples: { object_type: string; label: string; reason: string | null }[];
  before: Record<string, string>;
  after: Record<string, string>;
  saved: boolean;
};

export const RUN_STATUS: Record<ImportRun["status"], { label: string; tone: string }> = {
  done: { label: "Inläst", tone: "success" },
  partly_undone: { label: "Delvis ångrad", tone: "warning" },
  undone: { label: "Ångrad", tone: "" },
};

export const OBJECT_LABELS: Record<string, string> = {
  part: "Artikel",
  customer: "Kund",
  machine: "Maskin",
  supplier: "Leverantör",
  location: "Lagerplats",
  barcode: "Streckkod",
  alias: "Tidigare nummer",
};

const REASONS: Record<string, string> = {
  changed_since: "har ändrats sedan importen",
  stock_moved: "har haft uttag, inleverans eller inventering sedan importen",
  in_use: "används på annat håll, till exempel på en arbetsorder",
};

export function keptText(kept: { object_type: string; label: string; reason: string | null }): string {
  return `${OBJECT_LABELS[kept.object_type] ?? kept.object_type} ${kept.label}: ${REASONS[kept.reason ?? ""] ?? "behålls"}.`;
}

/** What an undo does, or did, in words. */
export function undoText(report: UndoReport): string[] {
  const lines: string[] = [];
  const will = !report.saved;
  if (report.undone) lines.push(`${count(report.undone, ["sak", "saker"])} ${will ? "går tillbaka till" : "gick tillbaka till"} hur det var före importen.`);
  if (report.zeroed)
    lines.push(
      `${count(report.zeroed, ["artikel", "artiklar"])} ${will ? "blir" : "blev"} kvar med saldo 0. Lagerhistoriken tas aldrig bort, så startsaldot dras tillbaka med en egen rad.`,
    );
  if (report.kept) lines.push(`${count(report.kept, ["sak", "saker"])} ${will ? "behålls" : "behölls"} som de är, för de har ändrats eller använts sedan dess.`);
  if (!lines.length) lines.push("Det finns inget att ångra.");
  return lines;
}

/** "3 nya, 2 ändrade, 1 överhoppad" */
export function runCounts(counts: Record<string, number>): string {
  const parts = [`${counts.created ?? 0} nya`, `${counts.updated ?? 0} ändrade`];
  if (counts.unchanged) parts.push(`${counts.unchanged} oförändrade`);
  if (counts.skipped) parts.push(`${counts.skipped} överhoppade`);
  return parts.join(", ");
}
