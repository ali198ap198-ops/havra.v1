/** localStorage, or undefined where the browser does not allow it. */
export function browserStorage(): Storage | undefined {
  try {
    return window.localStorage;
  } catch {
    return undefined;
  }
}

/** A yes/no choice kept on this device. */
export function readFlag(storage: Pick<Storage, "getItem"> | undefined, key: string, fallback: boolean): boolean {
  try {
    const saved = storage?.getItem(key);
    return saved === "1" ? true : saved === "0" ? false : fallback;
  } catch {
    return fallback;
  }
}

/** Saves the choice; the fallback is kept as nothing at all. */
export function writeFlag(
  storage: Pick<Storage, "setItem" | "removeItem"> | undefined,
  key: string,
  on: boolean,
  fallback: boolean,
): void {
  try {
    if (on === fallback) storage?.removeItem(key);
    else storage?.setItem(key, on ? "1" : "0");
  } catch {
    // Private mode or full storage: the choice lasts for this visit.
  }
}
