import type { SettingsGroup } from "../app/navigation";

export const GROUP_TITLES: Record<SettingsGroup, string> = {
  account: "Mitt konto",
  app: "Utseende och app",
  company: "Företaget",
  users: "Användare och roller",
  stock: "Lager och inventering",
  billing: "Fakturering och kopplingar",
  ai: "AI och kunskapsbas",
  system: "Säkerhet och system",
  about: "Om Havra och juridik",
};

// The website with the policies. A copy of the app published together with
// the site points at the pages beside it.
export const SITE_URL: string = (import.meta.env.VITE_SITE_URL as string | undefined) || "https://havra.se";

export const SITE_LINKS = [
  { path: "integritetspolicy/", label: "Integritetspolicy", hint: "Vilka uppgifter Havra sparar om dig, och varför" },
  { path: "cookies/", label: "Cookiepolicy", hint: "Vad som sparas i din webbläsare" },
  { path: "villkor/", label: "Användarvillkor", hint: "Vad som gäller när ni använder appen" },
  { path: "dataskydd/", label: "Dataskydd och PUB-avtal", hint: "Så skyddas företagets och kundernas uppgifter" },
  { path: "kontakt/", label: "Kontakta Havra", hint: "Frågor och hjälp" },
] as const;
