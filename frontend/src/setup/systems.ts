// What can be moved over from which system, as it is built and tested. The
// table on the page is this one: nothing is promised that is not here.

export type Support = "yes" | "partly" | "no";

export type DataType = {
  name: string;
  // Read from a file: the export from Pyramid or Winbas, or an own list.
  file: Support;
  // Fetched from Fortnox when the company is connected.
  fortnox: Support;
  note?: string;
};

export const DATA_TYPES: DataType[] = [
  { name: "Artiklar och artikelnummer", file: "yes", fortnox: "yes" },
  { name: "Tidigare artikelnummer", file: "yes", fortnox: "no", note: "Ett per artikel och fil. Går att söka på efteråt." },
  { name: "Streckkoder", file: "yes", fortnox: "yes", note: "En per artikel och fil." },
  { name: "Lagersaldon", file: "yes", fortnox: "no", note: "Startsaldo för nya artiklar. Finns artikeln redan ändras saldot med en inventering. Havra äger saldot, så det hämtas aldrig från Fortnox." },
  { name: "Lagerplatser (hyllor)", file: "yes", fortnox: "no", note: "Hyllor som saknas läggs upp under huvudlagret." },
  { name: "Inpris och utpris", file: "yes", fortnox: "yes", note: "Ett inpris och ett utpris per artikel." },
  { name: "Leverantörer", file: "partly", fortnox: "no", note: "Namnet, leverantörens artikelnummer och ledtid följer med artikeln. Kontaktuppgifter läggs in för hand." },
  { name: "Kunder", file: "yes", fortnox: "yes" },
  { name: "Maskiner", file: "yes", fortnox: "no", note: "Med ägare, registreringsnummer och årsmodell. Serienumret sparas i anteckningen." },
  { name: "Lagerställen", file: "no", fortnox: "no", note: "Läggs upp för hand under Lager, Lagerplatser." },
  { name: "Batch- och serienummer på delar", file: "no", fortnox: "no" },
  { name: "Leverantörens prisfil", file: "yes", fortnox: "no", note: "Uppdaterar inpriser, nya nummer, utgångna och ersatta artiklar, minsta beställning och ledtid på artiklar ni redan har. En leverantör per artikel." },
  { name: "Egna prislistor per kund", file: "no", fortnox: "no", note: "Kundens rabatt i procent går att läsa in." },
  { name: "Arbetsordrar, även öppna", file: "no", fortnox: "no" },
  { name: "Servicehistorik och materialrader", file: "no", fortnox: "no" },
  { name: "Inköpsordrar", file: "no", fortnox: "no" },
  { name: "Gamla lagerhändelser", file: "no", fortnox: "no" },
  { name: "Dokument och bilagor", file: "no", fortnox: "no", note: "Instruktioner kan laddas upp under Dokumentation." },
];

export const SUPPORT_LABELS: Record<Support, string> = { yes: "Ja", partly: "Delvis", no: "Nej" };
export const SUPPORT_TONES: Record<Support, string> = { yes: "success", partly: "warning", no: "" };
