// What is left to take of a service kit, tested in tests/wishes.test.ts.

import { roundQuantity } from "./quantities.ts";
import type { JobLine, ServiceKit } from "./jobTypes";

export type KitPart = ServiceKit["parts"][number];

/** The kit's parts not yet on the order, with the amount left. */
export function kitLeft(kit: ServiceKit, lines: Pick<JobLine, "part_id" | "quantity">[]): KitPart[] {
  return kit.parts.flatMap((part) => {
    const taken = lines.find((line) => line.part_id === part.part_id)?.quantity ?? 0;
    const left = roundQuantity(part.quantity - taken);
    return left > 0 ? [{ ...part, quantity: left }] : [];
  });
}

/** "1000-timmarsservice", or just "service". */
export function kitName(kit: Pick<ServiceKit, "interval_hours">): string {
  return kit.interval_hours ? `${kit.interval_hours}-timmarsservicen` : "servicen";
}
