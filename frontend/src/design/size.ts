// How big everything is on a computer: text, controls and spacing, in
// percent. The choice is kept in localStorage and set as --scale on <html>,
// which src/design/tokens.css multiplies its sizes by. Phones and touch
// screens have fixed, finger-sized sizes and ignore it.

export const SIZE_MIN = 90;
export const SIZE_MAX = 150;

export const SIZE_PRESETS = [
  { label: "Kompakt", size: 100 },
  { label: "Normal", size: 112 },
] as const;

const DEFAULT_SIZE = SIZE_PRESETS[0].size;
const STORAGE_KEY = "size";

type Store = Pick<Storage, "getItem" | "setItem" | "removeItem">;

/** Whether the size applies: the same condition as in tokens.css. */
export function isComputer(): boolean {
  return typeof window !== "undefined" && typeof window.matchMedia === "function" && !window.matchMedia("(max-width: 700px), (pointer: coarse)").matches;
}

/** While the slider is dragged the frame around it (menu, margins) keeps
 * its size, so the slider stays under the pointer. */
export function holdFrame(hold: boolean, root = document.documentElement): void {
  if (hold) root.style.setProperty("--frame", getComputedStyle(root).getPropertyValue("--scale"));
  else root.style.removeProperty("--frame");
}

export function readSize(store: Store | undefined = globalThis.localStorage): number {
  const saved = Number(store?.getItem(STORAGE_KEY) ?? DEFAULT_SIZE);
  return Number.isFinite(saved) && saved >= SIZE_MIN && saved <= SIZE_MAX ? Math.round(saved) : DEFAULT_SIZE;
}

/** Saves the size and applies it to `root` (<html>). */
export function applySize(
  size: number,
  root: { style: Pick<CSSStyleDeclaration, "setProperty" | "removeProperty"> } | undefined = globalThis.document?.documentElement,
  store: Store | undefined = globalThis.localStorage,
): void {
  if (size === DEFAULT_SIZE) {
    store?.removeItem(STORAGE_KEY);
    root?.style.removeProperty("--scale");
  } else {
    store?.setItem(STORAGE_KEY, String(size));
    root?.style.setProperty("--scale", String(size / 100));
  }
}
