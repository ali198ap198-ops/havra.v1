// Physical, reserved and available stock, tested in tests/availability.test.ts.
// The backend counts the reservations (backend/app/workshop/availability.py).
import { formatQuantity, roundQuantity } from "../shared/quantities.ts";
import type { Part, PartAvailability } from "../shared/types.ts";

/** What can be used for something new: in stock and not reserved. */
export function available(part: Pick<Part, "stock_quantity">, availability: PartAvailability | undefined): number {
  return roundQuantity(part.stock_quantity - (availability?.reserved ?? 0));
}

/** "3 st reserverat, 2 st tillgängligt". */
export function availabilityText(part: Pick<Part, "stock_quantity" | "unit">, availability: PartAvailability | undefined): string {
  if (!availability || availability.reserved === 0) return "";
  const free = available(part, availability);
  const left = free < 0 ? `${formatQuantity(-free, part.unit)} fattas` : `${formatQuantity(free, part.unit)} tillgängligt`;
  return `${formatQuantity(availability.reserved, part.unit)} reserverat, ${left}`;
}
