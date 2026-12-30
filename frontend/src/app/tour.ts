// "Visa mig runt": a short walk through the pages someone new needs first,
// one page at a time. Pure, so tests/tour.test.ts can check that every role
// may open the pages of its tour. Shown by Introduction.tsx.

import { APP_NAME } from "../shared/appName.ts";
import type { UserRole } from "../shared/roles.ts";
import { PATHS, warehousePath } from "./navigation.ts";

export type TourStep = { path: string; title: string; text: string };

const ASK: TourStep = {
  path: PATHS.chat,
  title: "Fråga när du undrar",
  text: "Skriv som till en kollega, till exempel: hur gör jag klart ett jobb?",
};

const TECHNICIAN: TourStep[] = [
  { path: PATHS.myJobs, title: "Börja dagen", text: "Tryck på Stämpla in när du kommer. Då räknas din arbetstid." },
  {
    path: PATHS.myJobs,
    title: "Dina jobb",
    text: "Dagens jobb ligger överst. Öppna ett jobb, lägg till delarna, skriv vad du gjort och tryck Klar – granska och skicka.",
  },
  { path: PATHS.warehouse, title: "Lagret", text: "Här ser du vad som finns och på vilken hylla det ligger." },
  { path: PATHS.messages, title: "Meddelanden", text: "Här skriver du till kontoret och kollegorna." },
  ASK,
];

const OFFICE: TourStep[] = [
  { path: PATHS.workOrders, title: "Alla jobb", text: "Det som ska granskas och faktureras ligger överst. Tryck på en order för att öppna den." },
  { path: PATHS.newWorkOrder, title: "Lägg upp ett jobb", text: "Välj maskin eller kund, skriv vad som ska göras och välj tekniker." },
  { path: PATHS.schedule, title: "Planera veckan", text: "Ge jobben en dag och en tekniker. Teknikern ser dem direkt i sin telefon." },
  { path: PATHS.registry, title: "Kunder", text: "Här finns kunderna med sina maskiner och tidigare jobb." },
  ASK,
];

const WAREHOUSE: TourStep[] = [
  { path: PATHS.warehouse, title: "Det som ska göras", text: "Översikten visar vad som behöver göras först, till exempel varor som håller på att ta slut." },
  { path: warehousePath("receipts"), title: "Ta emot varor", text: "När en leverans kommer lägger du in den här. Saldot ökar direkt." },
  { path: warehousePath("parts"), title: "Hitta en vara", text: "Sök på namn eller nummer för att se hur många som finns och var." },
  { path: warehousePath("stock-counts"), title: "Räkna hyllorna", text: "Starta en inventering och räkna. Saldot ändras först när en administratör eller verkmästare har godkänt." },
  ASK,
];

const ADMIN: TourStep[] = [
  { path: PATHS.company, title: "Företaget", text: "Fyll i företagets uppgifter och logga. De hamnar på underlag och rapporter." },
  { path: PATHS.users, title: "Personalen", text: "Tryck på Lägg till för att ge någon ett konto. Rollen avgör vad de får se och göra." },
  { path: PATHS.setup, title: "Era egna listor", text: "Läs in artiklar, kunder och maskiner från en fil, så slipper du skriva in dem." },
  { path: PATHS.workOrders, title: "Jobben", text: "Här följer du varje jobb från start till faktura." },
  { path: PATHS.warehouse, title: "Lagret", text: "Här ser du saldon, vad som behöver beställas och vad som ska godkännas." },
  ASK,
];

const VIEWER: TourStep[] = [
  { path: PATHS.workOrders, title: "Jobben", text: `Här ser du alla jobb i ${APP_NAME}. Du kan titta men inte ändra något.` },
  { path: PATHS.warehouse, title: "Lagret", text: "Här ser du varorna och hur många som finns." },
];

/** The role's tour. Empty for a platform administrator, who has none of the
 * workshop's pages. */
export function tourFor(role: UserRole): readonly TourStep[] {
  switch (role) {
    case "technician":
      return TECHNICIAN;
    case "office":
      return OFFICE;
    case "warehouse":
      return WAREHOUSE;
    case "customer_admin":
    case "workshop_manager":
      return ADMIN;
    case "viewer":
      return VIEWER;
    default:
      return [];
  }
}
