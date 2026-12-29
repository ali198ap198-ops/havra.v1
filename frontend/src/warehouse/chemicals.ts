// Kemikalieregistret: names, what needs doing, search and filter. Pure,
// tested in tests/chemicals.test.ts.

import { searchList } from "../shared/search.ts";
import type { Chemical, ChemicalAttention } from "../shared/types";

// The nine hazard pictograms by their CLP codes, with Kemikalieinspektionen's names.
export const PICTOGRAMS: Record<string, string> = {
  GHS01: "Explosiv",
  GHS02: "Brandfarlig",
  GHS03: "Oxiderande",
  GHS04: "Gas under tryck",
  GHS05: "Frätande",
  GHS06: "Giftig",
  GHS07: "Skadlig",
  GHS08: "Hälsofarlig",
  GHS09: "Miljöfarlig",
};

export const ATTENTION: Record<ChemicalAttention, { text: string; tone: "danger" | "warn" }> = {
  expired: { text: "Utgången batch", tone: "danger" },
  no_sheet: { text: "Saknar säkerhetsdatablad", tone: "danger" },
  not_read: { text: "Nytt blad att läsa", tone: "warn" },
  review_due: { text: "Dags att granska bladet", tone: "warn" },
  review_soon: { text: "Granska bladet snart", tone: "warn" },
  expiring: { text: "Batch går snart ut", tone: "warn" },
};

export type ChemicalFilter = "all" | "todo" | "no_sheet" | "expiry" | string;

/** The chemicals that match the search, the filter ("GHS02" for a
 * pictogram) and the place. */
export function filterChemicals(
  chemicals: Chemical[],
  { query, filter, place }: { query: string; filter: ChemicalFilter; place: string },
): Chemical[] {
  const kept = chemicals.filter((each) => {
    if (place && !each.places.some((spot) => spot.location_id === place)) return false;
    if (filter === "all") return true;
    if (filter === "todo") return each.attention.length > 0;
    if (filter === "no_sheet") return each.attention.includes("no_sheet");
    if (filter === "expiry") return each.attention.includes("expired") || each.attention.includes("expiring");
    return each.pictograms.includes(filter);
  });
  return searchList(kept, query, (each) => [
    each.name,
    each.article_number,
    each.manufacturer,
    ...each.places.map((spot) => spot.location),
    ...each.lots.map((lot) => lot.number),
    ...each.pictograms.map((code) => PICTOGRAMS[code] ?? code),
  ]);
}

/** Every place with a chemical, by name. */
export function chemicalPlaces(chemicals: Chemical[]): { id: string; name: string }[] {
  const places = new Map(chemicals.flatMap((each) => each.places.map((spot) => [spot.location_id, spot.location] as const)));
  return [...places].map(([id, name]) => ({ id, name })).sort((a, b) => a.name.localeCompare(b.name, "sv"));
}

/** Whether what is said about hazards is from the newest sheet. */
export function readFromCurrent(chemical: Pick<Chemical, "current_sheet_id" | "verified_sheet_id">): boolean {
  return chemical.current_sheet_id !== null && chemical.current_sheet_id === chemical.verified_sheet_id;
}
