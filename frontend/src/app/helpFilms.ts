// The film in the help, in the languages it is spoken in. Swedish is the
// first choice; another one is kept on this device. Pure, so
// tests/helpFilms.test.ts can check it.

export const FILM_LANGUAGES = ["sv", "en"] as const;
export type FilmLanguage = (typeof FILM_LANGUAGES)[number];

/** The words around the film, in its own language. */
export const FILM_TEXTS: Record<FilmLanguage, { name: string; about: string; failed: string }> = {
  sv: {
    name: "Svenska",
    about: "Se steg för steg hur du läser in lagret, gör ett jobb, beställer varor och räknar en hylla. Ungefär 5 minuter, med röst och text.",
    failed: "Filmen gick inte att spela. Den behöver internet. Stegen här under fungerar ändå.",
  },
  en: {
    name: "English",
    about: "See step by step how to import your stock, do a job, order parts and count a shelf. About 5 minutes, with voice and text. The app itself is in Swedish.",
    failed: "The film could not be played. It needs an internet connection.",
  },
};

const KEY = "faltkoll.film.language";

export function readFilmLanguage(storage: Pick<Storage, "getItem"> | undefined): FilmLanguage {
  try {
    const saved = storage?.getItem(KEY);
    return FILM_LANGUAGES.find((language) => language === saved) ?? "sv";
  } catch {
    return "sv";
  }
}

export function saveFilmLanguage(storage: Pick<Storage, "setItem"> | undefined, language: FilmLanguage): void {
  try {
    storage?.setItem(KEY, language);
  } catch {
    // No storage: the choice lasts while the help is open.
  }
}
