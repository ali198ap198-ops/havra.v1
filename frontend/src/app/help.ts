// Help for someone new to workshops: how the app works for their role, and
// the words of the trade in plain Swedish. Pure, so tests/help.test.ts can
// check it. Shown by HelpPanel.tsx.

import { APP_NAME } from "../shared/appName.ts";
import type { UserRole } from "../shared/roles";

export type HelpGuide = { title: string; steps: string[] };

const TECHNICIAN: HelpGuide = {
  title: "Så jobbar du som tekniker",
  steps: [
    "Mina jobb visar dagens jobb överst. Tryck på ett jobb för att öppna det. Ringer en kund trycker du Kunden ringer.",
    "Klockan startar när du öppnar ett eget nytt jobb för idag. Annars trycker du Påbörja. Pausa stoppar den.",
    "Skanna eller skriv in delarna du använder. De dras från din bil.",
    "Skriv kort vad du har gjort. Ta gärna ett foto.",
    "Tryck Klar – granska och skicka. Kontoret tar det därifrån.",
  ],
};

const OFFICE: HelpGuide = {
  title: "Så jobbar du på kontoret",
  steps: [
    "Arbetsordrar är jobben. Översikten visar dem i ordning, med det som ska faktureras överst.",
    "Ny arbetsorder skapar ett jobb och ger det till en tekniker.",
    "När teknikern är klar hamnar jobbet under Klara för granskning. Öppna det, titta igenom det och tryck Godkänn för fakturering. Sedan ligger det under Klara för fakturering, eller under Godkända men väntar om en legofaktura eller en orderlagd del inte har kommit.",
    "Själva fakturan görs i Pyramid. Fliken Pyramid gör filen som läses in där.",
    "Kunder och maskiner ändras under sina egna flikar. Priser, kampanjer och regler för servicebilen finns under Inställningar, Fakturering.",
  ],
};

const WAREHOUSE: HelpGuide = {
  title: "Så jobbar du i lagret",
  steps: [
    "Översikten visar bara det som behöver göras, till exempel varor som håller på att ta slut.",
    "Ta emot varor när en leverans kommer: skanna varan och välj hylla.",
    "Inventering betyder att räkna det som finns på hyllorna, så att siffrorna i appen stämmer.",
    "Under Lager i menyn ligger allt efter vad du ska göra: inventering, artiklar, lagerflöden och uppföljning.",
  ],
};

const ADMIN: HelpGuide = {
  title: "Så jobbar du som administratör",
  steps: [
    "Du ser allt: Arbetsordrar som kontoret, Mina jobb som teknikern, och Lager.",
    "Användare: lägg upp personalen och välj vad var och en får göra.",
    "Ändringslogg: se vem som har ändrat priser, underlag och användare, och när.",
    "Inventeringar godkänner du under Lager, Inventering. Har du räknat själv skriver du varför du godkänner, och det syns i ändringsloggen.",
  ],
};

const VIEWER: HelpGuide = {
  title: `Så funkar ${APP_NAME}`,
  steps: [
    "Du kan titta på jobben och lagret men inte ändra något.",
    "Arbetsordrar är jobben hos kunderna. Lager visar varorna och hur många som finns.",
  ],
};

export function helpFor(role: UserRole): HelpGuide {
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
    default:
      return VIEWER;
  }
}

// The words a newcomer meets in the app, in alphabetical order.
export const GLOSSARY: readonly [term: string, meaning: string][] = [
  ["Arbetsorder", "Ett jobb hos en kund, med ett eget nummer (till exempel 1001)."],
  ["Arbetsrapport", "Hur stor del av närvaron som är på kundjobb. Alla ser sina egna siffror under Mina tider."],
  ["Artikel", "En vara i lagret, till exempel ett oljefilter."],
  ["Avstämning", "En rättelse av hur många av en vara som finns. En verkmästare eller administratör godkänner den."],
  ["Batch", "Varor av samma sort från samma leverans, med samma bäst före-datum, till exempel en låda olja."],
  ["EAN-kod", "Streckkoden på förpackningen."],
  ["Fakturaunderlag", "Tid, delar och resor för ett jobb, sammanställt så att kontoret kan göra fakturan."],
  ["Framkörning", "En fast avgift för att åka ut till kunden."],
  ["Inventering", "Att räkna allt som finns på hyllorna, så att siffrorna i appen stämmer."],
  ["Kampanj", "En rabatt under en period, till exempel vinterkampanj. Order som bokas då behåller rabatten."],
  ["Legoarbete", "Arbete som ett annat företag gör åt er, till exempel svarvning. Ordern väntar på deras faktura."],
  ["Maskinkort (MK-nummer)", "Kundens maskin med ett eget nummer, så att man ser allt som har gjorts på den."],
  ["Milersättning", "Betalt per kilometer man kör till och från kunden."],
  ["Miniminivå", "När det finns färre än så här av en vara är det dags att beställa mer."],
  ["Orderlagd del", "En del som är beställd hem till ett visst jobb och inte har kommit än."],
  ["Pyramid", `Affärssystemet där fakturan görs. ${APP_NAME} gör underlaget, Pyramid fakturan.`],
  ["Påbörjad kvart", "Tiden avrundas uppåt till närmaste 15 minuter."],
  ["Restid", "Tiden det tar att åka till och från kunden."],
  ["Saldo", "Hur många av en vara som finns."],
  ["Serienummer", "Ett unikt nummer på en enskild del, till exempel en hydraulpump."],
  ["Servicebil", "Teknikerns bil. Nära kunder betalar en fast avgift per dag, längre bort betalar de per kilometer."],
];

// Whether the introduction is over on this device, per user (email). The
// server knows it for every device (is_new of GET /auth/me).
const SEEN_KEY = "faltkoll.help.seen";

export function helpSeen(storage: Pick<Storage, "getItem"> | undefined, who: string): boolean {
  try {
    if (!storage) return true;
    return (storage.getItem(SEEN_KEY) ?? "").split(",").includes(who);
  } catch {
    return true;
  }
}

export function markHelpSeen(storage: Pick<Storage, "getItem" | "setItem"> | undefined, who: string): void {
  try {
    if (!storage || helpSeen(storage, who)) return;
    const seen = (storage.getItem(SEEN_KEY) ?? "").split(",").filter(Boolean);
    storage.setItem(SEEN_KEY, [...seen, who].join(","));
  } catch {
    // No storage: the card shows again next time, which is harmless.
  }
}
