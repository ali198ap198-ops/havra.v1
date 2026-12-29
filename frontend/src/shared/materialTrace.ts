// Where the material on an order was really taken, from the ledger
// (backend app/workshop/material_trace.py). An article's ordinary shelf is
// something else and is shown apart from it. Tested in
// tests/materialTrace.test.ts.

import type { MaterialEvent } from "./jobTypes";

/** "Servicebil Sara", "14B" for a shelf; for material booked before places
 * were kept, that it is not known. */
export function eventPlace(event: Pick<MaterialEvent, "is_vehicle" | "location_code" | "location_name">): string {
  if (!event.location_code) return "okänd plats";
  return event.is_vehicle ? (event.location_name ?? event.location_code) : event.location_code;
}

/** The places the part was taken from, each once, in the order they were
 * used: "Servicebil Sara och 14B". Null when nothing is booked yet. */
export function takenFromText(events: MaterialEvent[], partId: string): string | null {
  const places = [...new Set(events.filter((each) => each.part_id === partId && each.kind === "withdrawal").map(eventPlace))];
  if (places.length === 0) return null;
  return places.length === 1 ? places[0]! : `${places.slice(0, -1).join(", ")} och ${places[places.length - 1]}`;
}
