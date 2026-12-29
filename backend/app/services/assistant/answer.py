"""Answering a question: pick the tools by what the question is about, run
them, and let the language model (if any) explain the facts.

The tools decide the facts; the model only words them. Without a model, or
when it does not answer, the reply is the facts themselves, with a calm
notice, so the user always gets the numbers and the links.
"""

import asyncio
import logging
import re

from sqlalchemy.orm import Session

from app.core.config import settings
from app.services.ai_router.router import AIUnavailable, ai_router
from app.services.assistant import briefing as briefing_service
from app.services import assistant_ops
from app.services.assistant import app_guide, chemical_questions, foresee, precise, proposals, risk_questions, stock_questions, tools
from app.services.assistant.facts import ToolResult
from app.workshop.dependencies import WorkshopActor

logger = logging.getLogger("faltkoll.assistant")

MODEL_DOWN = (
    "AI-motorn svarar inte just nu. Här är nyckeltalen och länkarna, hämtade direkt ur systemet."
)
RULES_MODE = "Regelbaserat läge: svaret är nyckeltalen och länkarna, utan språkmodell."

SYSTEM_PROMPT = (
    f"Du är verksamhetsassistent i {settings.APP_NAME}, ett system för verkstäder med fälttekniker. "
    "Svara kort och konkret på svenska. Du får ENDAST använda fakta nedan, som är hämtade "
    "och beräknade av systemet. Räkna aldrig om, summera aldrig själv och hitta aldrig på "
    "siffror, ordernummer, artiklar eller tekniska uppgifter. Citera belopp, antal och saldon "
    "exakt som de står. Om svaret saknas i fakta, säg det. Prioritera och föreslå nästa steg. "
    "Nämn ordernummer och artikelnummer så att användaren kan klicka på källorna. "
    "Frågor om hur appen fungerar besvarar du bara med det som står i fakta: skriv knapparnas namn exakt som där "
    "och hitta aldrig på knappar eller sidor. Står det inte där, säg att du inte vet och hänvisa till administratören."
)

TOPICS = {
    "billing": r"fakturer|faktura|ofakturer|belopp|kronor|\bkr\b|ekonomi|intäkt|avvik.*(tim|pris)",
    "stock": r"lager|saldo|negativ|minimi|beställ|inventer|parti|batch|bäst före|utgå|servicebil|\bbil(en)?\b|slut|reservdel",
    "work_orders": r"order|jobb|planer|försen|otilldel|tekniker|belägg|idag|först|prioriter|ta tag",
    "machine_history": r"\bmk[- ]?\d|maskin|kund|historik|tidigare",
    "manuals": r"manual|instruktion|dokument|felkod|hur (gör|byter|monterar|kontrollerar)|moment|åtdragning|specifikation",
}


# Questions about the live state (assistant_ops): deviations against the
# company's balance, machines to replace and the pickup time, the day.
LIVE_STATE = (r"avvik|företagets saldo|\berp\b|byt(a|as)? ut|bytas|utbyte|hämta in|inhämt|kritisk"
              r"|först idag|ta tag i först|dagens läge")

# What the coming jobs will need, and what to prepare for them.
WHAT_IS_COMING = (r"framöver|kommande|förbered|förutse|ta med|packa|på väg att|snart behöv|kommer.*behöv|behövs.*(till|imorgon|vecka)"
                  r"|vad (kan|ska|bör) (jag|vi) göra (nu|härnäst|sen)|förslag")

WHAT_TO_DO = r"vad (ska|kan|bör|har) (jag|vi) (att )?göra|hur (går|ligger|ser) "

WANTS_COUNT = r"(skapa|gör|lägg upp|förbered|utkast).*(inventer)|kontrollinventer"
WANTS_ORDER = r"(skapa|ny|lägg upp|utkast|förbered).*(arbetsorder|order)"
WANTS_TEXT = r"servicerapport|arbetsbeskrivning|kundvänlig|snygga till|strukturera|skriv om"


def topics_of(question: str) -> list[str]:
    found = [topic for topic, pattern in TOPICS.items() if re.search(pattern, question, re.I)]
    if not found and re.search(WHAT_TO_DO, question, re.I):
        found = ["work_orders"]
    return found


async def ask_model(prompt: str, system_prompt: str, history: list[dict[str, str]] | None = None) -> str | None:
    """The model's answer, or None when there is no model or it fails."""
    try:
        return await ai_router.generate(prompt=prompt, system_prompt=system_prompt, history=history)
    except AIUnavailable:
        return None
    except (Exception, asyncio.CancelledError) as error:  # noqa: BLE001 - any model failure means "no answer"
        logger.warning("Language model did not answer: %s", type(error).__name__)
        return None


async def polish(notes: str) -> tuple[str, bool]:
    """A technician's notes as a customer-friendly work description: by the
    model if it answers, else tidied by rules. Returns (text, by_model)."""
    answer = await ask_model(
        notes,
        "Skriv om teknikerns anteckning till en kort, saklig och kundvänlig arbetsbeskrivning på "
        "svenska för en servicerapport. Använd bara det som står i anteckningen; lägg inte till "
        "åtgärder, delar, mått eller siffror. Svara med enbart texten.",
    )
    if answer and answer.strip():
        return answer.strip(), True
    return proposals.tidy(notes), False


async def build_proposals(db: Session, actor: WorkshopActor, question: str) -> list[dict]:
    """Proposals the question asks for, saved as pending. Nothing else
    changes until the user approves one."""
    found = []
    if re.search(WANTS_COUNT, question, re.I):
        found.append(proposals.stock_count_for_negative(db, actor))
    if re.search(WANTS_TEXT, question, re.I):
        order = proposals.find_order(db, actor, question)
        if order is not None and proposals.may_write_text(actor, order):
            notes = proposals.after_colon(question) or order.work_text or ""
            if notes.strip():
                text, by_model = await polish(notes)
                found.append(proposals.work_text_draft(db, actor, order, text, by_model))
    elif re.search(WANTS_ORDER, question, re.I):
        found.append(proposals.work_order_draft(db, actor, question))
    return [proposal for proposal in found if proposal]


def asks_about_the_app(db: Session, actor: WorkshopActor, question: str) -> tuple[ToolResult, list[str]] | None:
    """The written answer about the app, with follow-up questions, when the
    question is about how the app works; None when it is about the
    company's own data (or about nothing known)."""
    names_object = bool(re.search(r"\bmk[- ]?\d|\b\d{3,}\b", question, re.I)
                        or tools.find_machines(db, actor.tenant_id, question))
    found = app_guide.find(question, actor.role, names_object)
    if found is None:
        return None
    if not app_guide.asks_how(question) and not isinstance(found, tuple):
        # "Kan jag ta hydraulslangen?" and "vad behöver beställas?" are about
        # the stock and the day, also when an answer about the app is near.
        if (re.search(f"{LIVE_STATE}|{WHAT_IS_COMING}|{WHAT_TO_DO}", question, re.I) or stock_questions.asks(question)
                or foresee.part_outlook(db, actor, question) is not None):
            return None
    return app_guide.as_result(found, actor.role)


def precise_answers(db: Session, actor: WorkshopActor, question: str) -> tuple[list[ToolResult], list[str]] | None:
    """The exact answer when the question has one, unless it asks how
    something is done or for something to be made."""
    if app_guide.asks_how(question) or any(
            re.search(wish, question, re.I) for wish in (WANTS_COUNT, WANTS_TEXT, WANTS_ORDER)):
        return None
    # What is at risk goes first: "riskerar att bli försenade" is not what is late.
    return risk_questions.answers(db, actor, question) or precise.answers(db, actor, question)


async def run_tools(db: Session, actor: WorkshopActor, question: str) -> tuple[list[ToolResult], list[str]]:
    """The tools the question is about that the caller may use, and a note
    for each the caller may not."""
    results, refused = [], []
    exact = precise_answers(db, actor, question)
    if exact is not None:
        return exact
    asks_for_action = any(re.search(wish, question, re.I) for wish in (WANTS_COUNT, WANTS_TEXT, WANTS_ORDER))
    # "Finns den, eller ska någon använda den?" gets that part's answer, not
    # the state of the whole stock.
    outlook = None if asks_for_action else foresee.part_outlook(db, actor, question)
    # What to order, what is used the most, what stands still, what it is worth.
    whole_stock, hidden = ([], []) if outlook is not None or asks_for_action else stock_questions.answers(db, actor, question)
    refused += hidden
    about_stock = bool(whole_stock or hidden)
    coming = (outlook is None and not asks_for_action and not about_stock
              and bool(re.search(WHAT_IS_COMING, question, re.I)))
    if outlook is not None:
        results.append(outlook)
    elif coming:
        results.append(foresee.suggestions_result(db, actor))
    results += whole_stock
    answered = outlook is not None or coming or about_stock
    live = not answered and bool(re.search(LIVE_STATE, question, re.I))
    if live:
        results += assistant_ops.live_results(db, actor, question)
    for topic in topics_of(question):
        if about_stock and topic == "stock" and re.search(stock_questions.ALSO_STATE, question, re.I):
            results.append(tools.stock(db, actor))
            continue
        # "Hur många kronor är lagret värt?" is not about invoices.
        if about_stock and topic == "billing" and not re.search(r"faktur", question, re.I):
            continue
        if answered and (topic in ("stock", "work_orders")
                         or (topic == "machine_history" and not tools.find_machines(db, actor.tenant_id, question))):
            continue
        # The live state already has the deviations and the machines.
        if live and topic == "stock":
            continue
        if live and topic == "machine_history" and not tools.find_machines(db, actor.tenant_id, question):
            continue
        if topic == "billing":
            if not tools.sees_finance(actor):
                refused.append(tools.OFFICE_ONLY)
                continue
            results.append(tools.billing(db, actor))
        elif topic == "stock":
            results.append(tools.stock(db, actor))
        elif topic == "work_orders":
            results.append(tools.work_orders(db, actor))
        elif topic == "machine_history":
            results.append(tools.machine_card(db, actor, question))
        elif topic == "manuals":
            results.append(await tools.manuals(db, actor, question))
    # A question about a machine also gets the manuals, so the history and
    # the documentation can be read together.
    if any(r.tool == "machine_history" for r in results) and not any(r.tool == "manuals" for r in results):
        manual = await tools.manuals(db, actor, question)
        if manual.sources:
            results.append(manual)
    return results, refused


def _sources(results: list[ToolResult], role: str) -> list[dict]:
    seen, sources = set(), []
    for result in results:
        for source in result.sources:
            if (source.kind, source.id) not in seen:
                seen.add((source.kind, source.id))
                sources.append(source.as_dict(role))
    return sources


async def answer(db: Session, actor: WorkshopActor, question: str,
                 history: list[dict[str, str]] | None = None) -> dict:
    # What is said about dangerous products is never written by a model.
    safety = chemical_questions.answer(db, actor, question)
    if safety is not None:
        return {
            "answer": "\n".join(safety.facts), "mode": "rules", "notice": None, "refused": [],
            "facts": [safety.as_dict(actor.role)], "sources": _sources([safety], actor.role), "proposals": [],
            "follow_ups": [], "model": None,
        }
    follow_ups: list[str] = []
    refused: list[str] = []
    found_proposals: list[dict] = []
    exact = precise_answers(db, actor, question) is not None
    guide = None if exact else asks_about_the_app(db, actor, question)
    if guide is None and app_guide.asks_how(question) and not re.search(WANTS_TEXT, question, re.I):
        # How something is done, but not in the app as far as we know: the
        # manuals may have it, and a list of orders is no answer.
        manual = await tools.manuals(db, actor, question)
        machine = tools.find_machines(db, actor.tenant_id, question)
        if not manual.sources and not machine:
            guide = app_guide.unknown(question, actor.role)
    if guide is None:
        results, refused = await run_tools(db, actor, question)
        found_proposals = await build_proposals(db, actor, question)
        if not results and not refused and not found_proposals:
            guide = app_guide.unknown(question, actor.role)
    if guide is not None:
        results, follow_ups = [guide[0]], guide[1]
    facts_text = "\n\n".join(result.as_text() for result in results) or "Inga fakta hittades."
    prompt_facts = facts_text
    if guide is not None:
        prompt_facts += "\n\nMER OM APPEN:\n" + app_guide.context(question, actor.role)
    if refused:
        prompt_facts += "\n\nEj tillgängligt för användarens roll: " + " ".join(sorted(set(refused)))

    mode, notice = "ai", None
    text = None
    if ai_router.provider == "none":
        mode, notice = "rules", RULES_MODE
    else:
        text = await ask_model(
            f"Fråga: {question}\n\nFAKTA FRÅN SYSTEMET:\n{prompt_facts}",
            SYSTEM_PROMPT,
            history=history,
        )
        if text is None:
            mode, notice = "fallback", MODEL_DOWN
    if text is None:
        text = facts_text
        # A written answer about the app is whole without a model.
        if guide is not None:
            notice = None

    return {
        "answer": text,
        "mode": mode,
        "notice": notice,
        "refused": sorted(set(refused)),
        "facts": [result.as_dict(actor.role) for result in results],
        "sources": _sources(results, actor.role),
        "proposals": found_proposals,
        "follow_ups": follow_ups,
        "model": ai_router.model if mode == "ai" else None,
    }


async def briefing_summary(db: Session, actor: WorkshopActor) -> dict:
    """A short recommendation for the day on top of the briefing, if a
    model answers; else none (the panel works without it)."""
    result = briefing_service.briefing(db, actor)
    text = None
    if ai_router.provider != "none":
        text = await ask_model(
            "Dagens punkter:\n" + briefing_service.as_text(result),
            SYSTEM_PROMPT + " Ge en dagsrekommendation i högst tre meningar: vad först och varför.",
        )
    return {"summary": text, "model": ai_router.model if text else None}
