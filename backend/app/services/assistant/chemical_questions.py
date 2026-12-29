"""Questions about how dangerous a product is, how it is stored and what to
wear. Answered only with what a person has written in from the product's
safety data sheet, word for word, and never by the language model: a
made-up safety requirement can hurt somebody. Without a sheet that has
been read, the answer is that it is missing."""

import re

from sqlalchemy.orm import Session

from app.services.assistant.facts import Source, ToolResult, number
from app.workshop import chemicals
from app.workshop.dependencies import WorkshopActor


# Always about safety.
SAFETY = re.compile(
    r"skyddsutrustning|skyddshandsk\w*|\bhandskar\b|andningsskydd|skyddsglasögon|faropiktogram|faromärk\w*|säkerhetsdatablad\w*"
    r"|\b(giftig\w*|frätande|brandfarlig\w*|hälsofarlig\w*|miljöfarlig\w*|explosiv\w*|cancerframkallande|allergiframkallande)\b"
    r"|\bkemikalie\w*|\bkemisk\w*", re.I)
# About safety when a product in the register is named.
MAYBE = re.compile(r"\bfarlig\w*|\bförvar\w*|\bskydd\w*|\bandas\b|\bångor\w*|\bhudkontakt|\bögon\w*|\bspill\w*|\bhantera\w*", re.I)
# How the register is filled in is a question about the app.
FILLING_IN = re.compile(r"\b(lägg\w*|ladda\w*|registrer\w*|skriv\w*\s+in|uppdatera\w*)\b", re.I)

PAGE = Source("page", "/lager/kemikalier", "Kemikalier")
NAMES = {
    "GHS01": "Explosiv", "GHS02": "Brandfarlig", "GHS03": "Oxiderande", "GHS04": "Gas under tryck", "GHS05": "Frätande",
    "GHS06": "Giftig", "GHS07": "Skadlig", "GHS08": "Hälsofarlig", "GHS09": "Miljöfarlig",
}
MAX_NAMED, MAX_LISTED = 3, 10
READ_THE_SHEET = "Läs alltid säkerhetsdatabladet innan du hanterar produkten. Appen lägger inte till något eget om faror eller skydd."


def _named(question: str, found: list[dict]) -> list[dict]:
    """The chemicals the question names: by number, or by a word of the
    name ("bromsvätskan" names "Bromsvätska DOT4 1 l")."""
    text = question.lower()
    words = re.findall(r"[a-zåäöé]{4,}", text)
    hits = []
    for each in found:
        parts = re.findall(r"[a-zåäöé]{4,}", each["name"].lower())
        if each["article_number"].lower() in text or any(word.startswith(part[:max(4, len(part) - 1)]) for part in parts for word in words):
            hits.append(each)
    return hits


def _about(chemical: dict) -> list[str]:
    label = f"{chemical['article_number']} {chemical['name']}"
    sheet = next((each for each in chemical["sheets"] if each.id == chemical["verified_sheet_id"]), None)
    if chemical["current_sheet_id"] is None:
        return [f"{label}: säkerhetsdatablad saknas i registret, så jag kan inte säga något om faror, skydd eller förvaring. "
                "Hämta bladet från tillverkaren eller leverantören."]
    if sheet is None:
        return [f"{label}: säkerhetsdatabladet finns men ingen har skrivit in vad det säger. Öppna bladet och läs där."]
    lines = [f"{label}, enligt säkerhetsdatabladet {sheet.version_date.isoformat()}:"]
    if sheet.id != chemical["current_sheet_id"]:
        lines[0] = f"{label}: det finns ett nyare säkerhetsdatablad som ingen har läst in. Det här är från det äldre, {sheet.version_date.isoformat()}:"
    lines.append("Faropiktogram: " + (", ".join(NAMES[code] for code in chemical["pictograms"]) or "inga angivna"))
    lines.append(f"Skyddsutrustning: {chemical['protective_equipment'] or 'inte angivet'}")
    lines.append(f"Förvaring: {chemical['storage_info'] or 'inte angivet'}")
    return lines


def answer(db: Session, actor: WorkshopActor, question: str) -> ToolResult | None:
    """None when the question is not about chemical safety."""
    sure = bool(SAFETY.search(question))
    if FILLING_IN.search(question) or not (sure or MAYBE.search(question)):
        return None
    found = chemicals.listed(db, actor.tenant_id)
    named = _named(question, found)
    if not named and not sure:
        return None
    result = ToolResult("chemicals", "Kemikalier")
    if named:
        for each in named[:MAX_NAMED]:
            for line in _about(each):
                result.add(line, PAGE)
        result.add(READ_THE_SHEET)
        return result
    if re.search(r"\bsakna\w*|\butan\b|\bgranska\w*|\bgått ut|\butgång\w*|\båtgärd\w*|\bvilka\b", question, re.I) and found:
        for code, text in (("no_sheet", "Saknar säkerhetsdatablad"), ("not_read", "Har ett blad som ingen har läst in"),
                           ("review_due", "Bladet ska granskas nu"), ("expired", "Har en utgången batch")):
            hits = [each for each in found if code in each["attention"]]
            if hits:
                names = ", ".join(f"{each['article_number']} {each['name']}" for each in hits[:MAX_LISTED])
                result.add(f"{text}: {names}" + (f" och {len(hits) - MAX_LISTED} till" if len(hits) > MAX_LISTED else ""), PAGE)
        if not result.facts:
            result.add(f"Alla {number(len(found))} kemikalier i registret har ett läst säkerhetsdatablad.", PAGE)
        return result
    result.add("Jag hittar ingen sådan produkt i kemikalieregistret, och jag gissar inte om faror, skydd eller förvaring. "
               "Läs produktens säkerhetsdatablad och etikett, eller fråga den som ansvarar för kemikalierna.", PAGE)
    return result
