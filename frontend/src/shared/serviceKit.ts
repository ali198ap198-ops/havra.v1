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

/** Where the suggestion comes from, in one sentence. */
export function kitSource(kit: Omit<ServiceKit, "parts" | "text" | "work_order_id">): string {
  const when = kit.completed_at ? ` ${kit.completed_at.slice(0, 10)}` : "";
  if (kit.similar_jobs) {
    return `Det här brukar gå åt på liknande jobb på ${kit.model}. Räknat på ${kit.similar_jobs} tidigare jobb, senast order ${kit.order_number}${when}.`;
  }
  const machine = kit.same_machine ? "samma maskin" : `en annan ${kit.model} (${kit.machine_number})`;
  return `Det här gick åt vid ${kitName(kit)} på ${machine}${when}, order ${kit.order_number}.`;
}

/** "1000-timmarsservice", or just "service". */
export function kitName(kit: Pick<ServiceKit, "interval_hours">): string {
  return kit.interval_hours ? `${kit.interval_hours}-timmarsservicen` : "servicen";
}
