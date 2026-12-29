"""Questions about the app itself: what something is and how it is done.

The answers are written by hand in app_guide.json and never made up. A
question is matched to one by its words, so this works without a language
model; a model, if there is one, only words what is found here. When nothing
fits, the reply says so and where to ask.

frontend/tests/appGuide.test.ts checks the file against the app: every
button named in ”...” exists, every page can be opened by the roles that are
told to, and the words are the ones in the help panel.
"""

import json
import re

from functools import lru_cache
from pathlib import Path

from app.core.config import settings
from app.security.permissions import ROLE_DESCRIPTIONS, Permission, UserRole, has_permission
from app.services.assistant.facts import Source, ToolResult

GUIDE_FILE = Path(__file__).with_name("app_guide.json")

# "Hur många", "hur går det": about the company's numbers, not the app.
_ABOUT_NUMBERS = (r"(många|mycket|länge|långt?|stort?|stora|ofta|höga?|högt|nära|snabbt|gamla?|gammalt|sent|tidigt|bra"
                  r"|går|gick|ligger|mår|är|(ser|har)(?!\s+(jag|man|vi|du)\b))\b")
# Asks how something is done or where it is.
HOW = re.compile(
    rf"\bhur\b(?!\s+{_ABOUT_NUMBERS})"
    r"|\bvar\s+(hittar|gör|ser|ändrar|skriver|trycker|lägger|byter|finner|kan|står)\b"
    r"|\bvad\s+gör\s+(jag|man|vi)\s+(om|när|med)\b"
    r"|\b(förklara|visa\s+(mig\s+)?hur|lär\s+mig|hjälp\s+(mig\s+)?(med|att))\b", re.I)
# May be about the app or about the company's own data.
MAYBE = re.compile(
    r"\bvad\s+(är|betyder|innebär|menas|händer|gör)\b|\bvarför\b|\bskillnad"
    r"|\b(kan|får|ska|måste|behöver)\s+(jag|man|vi|chefen|kontoret|teknikern?)\b|\bvem\s+(kan|får|ser|gör)\b"
    r"|\b(kan|får|ser)\s+(min|våra?|en)?\s*(chef|kund|kolleg|teknik|lagret)\w*"
    r"|\bgår\s+det\s+att\b|\bfinns\s+det\s+(en|ett|någon|något)\b|\bjag\s+(vill|kan\s+inte|hittar\s+inte|har\s+glömt|glömde)\b"
    r"|\b(funkar|fungerar)\b", re.I)
DEFINES = re.compile(r"\bvad\s+(är|betyder|innebär|menas(\s+med)?)\b|\bbetyder\b|\bförklara\b", re.I)

# How much of the question and of a known phrasing must agree (0-1). A bare
# phrase ("byta lösenord") must agree nearly fully, and so must a question
# that names a machine or an order.
SURE_HOW, SURE_MAYBE, SURE_ELSE = 0.5, 0.6, 0.8
# A role is answered with its own way of doing it, unless another role's
# answer fits clearly better: then it is told who does it.
OTHER_ROLE = 0.85
FOLLOW_UPS = 3

_WORD = re.compile(r"[0-9a-zåäöéü]+")
_FILLER = frozenset(
    "hur var vad vem vilka vilken vilket varför när jag man vi du ni mig min mitt mina vår vårt våra er en ett den det de dem"
    " i på av till från för med om och eller att som är var gör göra ska skall kan får vill måste behöver blir så här där"
    " nu då idag igår imorgon bara inte något någon några finns fins hittar använder funkar fungerar appen havra fältkoll visa förklara"
    " betyder innebär menas händer går hjälp jo ju väl också sen sedan snälla tack hej kunna gå min sin sitt ens egentligen"
    " the a to how do i".split())


@lru_cache
def _guide() -> dict:
    """The file with the app's name filled in, and per entry its phrasings
    as word lists."""
    guide = json.loads(GUIDE_FILE.read_text(encoding="utf-8").replace("{app}", settings.APP_NAME))
    entries = []
    for group in guide["groups"]:
        for entry in group["entries"]:
            entry["group"] = group["name"]
            entry["phrasings"] = [words for words in map(_words, [entry["question"], *entry.get("also", [])]) if words]
            entries.append(entry)
    guide["entries"] = entries
    guide["by_id"] = {entry["id"]: entry for entry in entries}
    return guide


def _words(text: str) -> tuple[str, ...]:
    words = _WORD.findall(text.lower())
    # A question of only filler words ("hjälp", "vad kan du") keeps them.
    return tuple(dict.fromkeys(word for word in words if word not in _FILLER)) or tuple(words)


def _one_typo(a: str, b: str) -> bool:
    """One letter wrong, missing, extra or two swapped."""
    if abs(len(a) - len(b)) > 1:
        return False
    start = 0
    while start < min(len(a), len(b)) and a[start] == b[start]:
        start += 1
    rest_a, rest_b = a[start:], b[start:]
    return (rest_a[1:] == rest_b[1:] or rest_a[1:] == rest_b or rest_a == rest_b[1:]
            or (rest_a[:2] == rest_b[:2][::-1] and rest_a[2:] == rest_b[2:]))


# Endings of the same verb or noun: byta/byter/bytte, kampanj/kampanjer.
_ENDINGS = frozenset(["", "a", "r", "ar", "er", "t", "n", "en", "de", "te", "ade", "at", "s"])


@lru_cache(maxsize=50_000)
def _alike(a: str, b: str) -> float:
    """1 for the same word, less for another ending ("rasten", "rast") or
    a typing error, 0 for different words."""
    if a == b:
        return 1.0
    shorter, longer = sorted((a, b), key=len)
    same = 0
    while same < len(shorter) and a[same] == b[same]:
        same += 1
    if same >= 3 and same == len(shorter) and len(longer) - same <= 2:
        return 0.95
    if same >= 4 and len(longer) - same <= 3:
        return 0.85
    if (same >= 3 and shorter[same:] in _ENDINGS and longer[same:] in _ENDINGS) or longer == shorter + "r":
        return 0.85
    if len(shorter) >= 6 and _one_typo(a, b):
        return 0.85
    return 0.0


@lru_cache(maxsize=5_000)
def _weight(word: str) -> float:
    """A word that is in few answers says more about which one is meant."""
    entries = _guide()["entries"]
    found = sum(any(_alike(word, each) for words in entry["phrasings"] for each in words) for entry in entries)
    return 1.0 if found <= 2 else 0.75 if found <= 8 else 0.45


def _agreement(asked: tuple[str, ...], phrasing: tuple[str, ...]) -> float:
    def covered(words: tuple[str, ...], by: tuple[str, ...]) -> float:
        total = sum(map(_weight, words))
        return sum(_weight(word) * max(_alike(word, each) for each in by) for word in words) / total

    of_question, of_phrasing = covered(asked, phrasing), covered(phrasing, asked)
    if not of_question or not of_phrasing:
        return 0.0
    return 2 * of_question * of_phrasing / (of_question + of_phrasing)


def may_use(entry: dict, role: str) -> bool:
    if "roles" in entry:
        return role in entry["roles"]
    return "can" not in entry or any(has_permission(role, Permission(each)) for each in entry["can"])


def ranked(question: str, role: str) -> list[tuple[float, dict]]:
    """Every answer that has something in common with the question, the
    best first."""
    asked = _words(question)
    if not asked:
        return []
    scored = []
    for entry in _guide()["entries"]:
        score = max(_agreement(asked, phrasing) for phrasing in entry["phrasings"])
        if not may_use(entry, role):
            # Another role's version of the same answer is not for this one.
            score = 0.0 if "roles" in entry else score * OTHER_ROLE
        if score:
            scored.append((score, entry))
    return sorted(scored, key=lambda each: -each[0])


def _word_meaning(question: str) -> tuple[str, str] | None:
    """The word a question asks the meaning of: "vad är en batch?"."""
    if not DEFINES.search(question):
        return None
    asked = _words(question)
    best, found = 0.0, None
    for term, meaning in _guide()["words"]:
        # "Maskinkort (MK-nummer)" is found by either name.
        for name in re.split(r"[()]", term):
            words = _words(name) if name.strip() else ()
            score = _agreement(asked, words) if words else 0.0
            if score > best:
                best, found = score, (term, meaning)
    return found if best >= SURE_ELSE else None


def asks_how(question: str) -> bool:
    return HOW.search(question) is not None


def find(question: str, role: str, names_object: bool = False) -> dict | tuple[str, str] | None:
    """The answer (an entry, or a word and its meaning) the question is
    about, or None. `names_object`: it names a machine or an order, so it is
    probably about that and not about the app."""
    word = _word_meaning(question)
    if word is not None and not names_object:
        return word
    sure = SURE_HOW if asks_how(question) else SURE_MAYBE if MAYBE.search(question) else SURE_ELSE
    # "Vad kostar appen?" has one word to go by, which is not enough when
    # the answer is about what something else costs.
    if names_object or (sure == SURE_MAYBE and len(_words(question)) == 1):
        sure = SURE_ELSE
    best = next(iter(ranked(question, role)), None)
    return best[1] if best and best[0] >= sure else None


def _in_field(role: str) -> bool:
    return has_permission(role, Permission.WORK_ON_JOBS) and not has_permission(role, Permission.MANAGE_WORK_ORDERS)


PAGE_NAMES = {
    "/jobb": "Mina jobb", "/arbetsordrar": "Arbetsordrar", "/arbetsordrar/ny": "Ny arbetsorder", "/samtal": "Kunden ringer",
    "/mina-tider": "Mina tider", "/tidrapport": "Tidrapport", "/schema": "Schema", "/kunder": "Kunder", "/pyramid": "Pyramid",
    "/lager": "Lager", "/lager/artiklar": "Artiklar", "/lager/inleverans": "Ta emot varor", "/lager/inkop": "Inköp",
    "/lager/inventering": "Inventering", "/lager/rapporter": "Rapporter", "/lager/avstamning": "Avstämning", "/lager/pafyllning": "Fyll på bilar",
    "/lager/flytt": "Flytta varor", "/lager/uttag": "Uttag till jobb", "/lager/platser": "Platser", "/lager/kemikalier": "Kemikalier",
    "/lagg-upp": "Import och integrationer", "/lagg-upp/historik": "Importhistorik", "/lagg-upp/fortnox": "Fortnox", "/meddelanden": "Meddelanden", "/dokumentation": "Dokumentation", "/anvandare": "Användare",
    "/andringslogg": "Ändringslogg", "/installningar": "Inställningar", "/installningar/priser": "Priser och kampanjer",
    "/installningar/foretaget": "Företaget",
    "/installningar/servicemallar": "Servicemallar", "/avvikelser": "Avvikelser",
}


def _page(entry: dict, role: str) -> list[Source]:
    path = entry.get("page")
    if path == "@jobs":
        path = "/jobb" if _in_field(role) else "/arbetsordrar"
    return [Source("page", path, f"Öppna {PAGE_NAMES[path]}")] if path else []


def _questions(ids, role: str) -> list[str]:
    entries = _guide()["by_id"]
    return [entries[each]["question"] for each in ids if may_use(entries[each], role)][:FOLLOW_UPS]


def as_result(found: dict | tuple[str, str], role: str) -> tuple[ToolResult, list[str]]:
    """The answer as a result, and questions that often come next."""
    if isinstance(found, tuple):
        term, meaning = found
        related = next((entry for score, entry in ranked(term, role) if score >= SURE_HOW and may_use(entry, role)), None)
        return ToolResult("app_guide", term, lead=meaning), [related["question"]] if related else []
    result = ToolResult("app_guide", found["question"], numbered="steps" in found)
    if not may_use(found, role):
        result.numbered = False
        result.lead = f"Din roll, {ROLE_DESCRIPTIONS[UserRole(role)].lower()}, gör inte det här i {settings.APP_NAME}. {found['who']}"
        return result, _questions(found.get("next", []), role)
    result.lead = found.get("text", "")
    result.add_all(found.get("steps") or found.get("facts") or [], _page(found, role))
    return result, _questions(found.get("next", []), role)


def unknown(question: str, role: str) -> tuple[ToolResult, list[str]]:
    """Said when nothing fits: never a guess, and where to ask instead."""
    ask = ("Fråga den som är administratör hos er" if role != UserRole.CUSTOMER_ADMIN.value
           else "Titta under frågetecknet högst upp")
    result = ToolResult("app_guide_unknown", "Det vet jag inte", lead=(
        "Jag hittar inget säkert svar på det, och jag vill inte gissa. Prova att skriva frågan på ett annat sätt. "
        f"{ask}, eller tryck ”Rapportera ett problem” längst ned i menyn så får utvecklaren frågan."))
    near = [entry["question"] for score, entry in ranked(question, role) if score >= 0.3 and may_use(entry, role)]
    return result, list(dict.fromkeys(near + starters(role)))[:FOLLOW_UPS]


def starters(role: str) -> list[str]:
    """Good first questions for someone new, those about the role's own
    work first."""
    own = ("Lager",) if role == UserRole.WAREHOUSE.value else (
        ("Planering och kunder", "Fakturering och priser") if has_permission(role, Permission.MANAGE_WORK_ORDERS) else ())
    first = [entry for entry in _guide()["entries"] if entry.get("start") and may_use(entry, role)]
    first.sort(key=lambda entry: entry["group"] != "Kom igång" and entry["group"] not in own)
    return [entry["question"] for entry in first]


def catalogue(role: str) -> list[dict]:
    """Every question about the app this role gets an answer to, in groups."""
    groups = []
    for group in _guide()["groups"]:
        questions = [entry["question"] for entry in group["entries"] if may_use(entry, role)]
        if questions:
            groups.append({"name": group["name"], "questions": questions})
    return groups


def context(question: str, role: str, most: int = 6) -> str:
    """The nearest answers, for a model to word when the question is put in
    a way the matching does not catch."""
    near = [entry for score, entry in ranked(question, role) if score >= 0.2 and may_use(entry, role)][:most]
    return "\n\n".join(as_result(entry, role)[0].as_text() for entry in near)
