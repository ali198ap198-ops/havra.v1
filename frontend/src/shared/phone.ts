// Finding the customer who calls by their number.

import type { Customer } from "./jobTypes";

/** The numbers in a phone field as national digits: "+46 70-174 06 05",
 * "0046701740605" and "070-174 06 05" are all "0701740605". */
export function phoneNumbers(text: string | null | undefined): string[] {
  if (!text) return [];
  return text
    .split(/[,;/|\n]|\beller\b|\boch\b/i)
    .map((part) => {
      // "+46 (0)70..." is written with a zero that is not dialled.
      const digits = part.replace(/\(0\)/g, "").replace(/[^\d+]/g, "");
      if (digits.startsWith("+46")) return `0${digits.slice(3).replace(/^0/, "")}`;
      if (digits.startsWith("0046")) return `0${digits.slice(4).replace(/^0/, "")}`;
      return digits.replace(/\+/g, "00");
    })
    .filter((digits) => digits.length >= 5);
}

/** The customers with this number, archived ones left out. */
export function customersByPhone(customers: Customer[], number: string): Customer[] {
  const wanted = new Set(phoneNumbers(number));
  if (wanted.size === 0) return [];
  return customers.filter((customer) => !customer.archived_at && phoneNumbers(customer.phone).some((each) => wanted.has(each)));
}
