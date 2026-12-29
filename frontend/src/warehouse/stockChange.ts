// What a movement does to the balance of a place, shown before it is saved.
// Pure, so tests/stockChange.test.ts can check it.

import { roundQuantity } from "../shared/quantities.ts";

export type PlaceChange = { place: string; before: number; after: number };

/** The balance of one place before and after `change` (minus when taken). */
export function placeChange(place: string, before: number, change: number): PlaceChange {
  return { place, before, after: roundQuantity(before + change) };
}

// The latest movements a page shows before "Visa alla".
export const RECENT_ROWS = 10;
