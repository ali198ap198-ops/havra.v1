// The company as seller on customer documents (GET/PUT
// /workshop/company-details). Pure, tested in tests/companyDetails.test.ts.

export type CompanyDetails = {
  legal_name: string | null;
  org_number: string | null;
  vat_number: string | null;
  f_skatt: boolean | null;
  address: string | null;
  phone: string | null;
  email: string | null;
  bankgiro: string | null;
  payment_terms: string | null;
  contact_name: string | null;
  contact_phone: string | null;
  contact_email: string | null;
};

type TextKey = Exclude<keyof CompanyDetails, "f_skatt">;

export type CompanyForm = Record<TextKey, string> & { f_skatt: "" | "yes" | "no" };

type Field = { key: TextKey; label: string; example: string; max: number };

// How to reach the company, and whom to ask for. The first two are printed
// on every PDF; the person is optional and printed when given.
export const CONTACT_FIELDS: Field[] = [
  { key: "email", label: "Företagets e-post", example: "faktura@foretaget.se", max: 255 },
  { key: "phone", label: "Företagets telefon", example: "0NN-NNN NN NN", max: 50 },
  { key: "contact_name", label: "Kontaktperson", example: "Förnamn Efternamn, verkmästare", max: 200 },
  { key: "contact_phone", label: "Kontaktpersonens telefon", example: "07N-NNN NN NN", max: 50 },
  { key: "contact_email", label: "Kontaktpersonens e-post", example: "namn@foretaget.se", max: 255 },
];

// Examples are formats, never real details.
export const COMPANY_FIELDS: Field[] = [
  { key: "legal_name", label: "Bolagsnamn", example: "Verkstaden i Exempelby AB", max: 200 },
  { key: "org_number", label: "Organisationsnummer", example: "NNNNNN-NNNN", max: 20 },
  { key: "vat_number", label: "Momsregistreringsnummer", example: "SENNNNNNNNNN01", max: 20 },
  { key: "address", label: "Adress", example: "Gatan 1, 123 45 Orten", max: 300 },
  { key: "bankgiro", label: "Bankgiro", example: "NNN-NNNN", max: 20 },
  { key: "payment_terms", label: "Betalningsvillkor", example: "30 dagar netto", max: 200 },
];

const ALL_FIELDS = [...CONTACT_FIELDS, ...COMPANY_FIELDS];
const OPTIONAL: ReadonlySet<TextKey> = new Set(["contact_name", "contact_phone", "contact_email"]);

export function companyForm(details: CompanyDetails): CompanyForm {
  const form = Object.fromEntries(ALL_FIELDS.map((field) => [field.key, details[field.key] ?? ""])) as Record<
    TextKey,
    string
  >;
  return { ...form, f_skatt: details.f_skatt === null ? "" : details.f_skatt ? "yes" : "no" };
}

export function companyPayload(form: CompanyForm): CompanyDetails {
  const values = Object.fromEntries(
    ALL_FIELDS.map((field) => [field.key, form[field.key].trim() || null]),
  ) as Record<TextKey, string | null>;
  return { ...values, f_skatt: form.f_skatt === "" ? null : form.f_skatt === "yes" };
}

/** How many of the details printed on the customer's PDF are still empty
 * (each is printed as "[FYLL I: ...]"). */
export function missingCompanyFields(form: CompanyForm): number {
  return ALL_FIELDS.filter((field) => !OPTIONAL.has(field.key) && !form[field.key].trim()).length + (form.f_skatt === "" ? 1 : 0);
}
