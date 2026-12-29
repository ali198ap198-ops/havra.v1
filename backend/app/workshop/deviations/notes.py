"""What a technician's note says was used, read by rules.

"Bytt motorolja och oljefilter samt kontrollerat hydrauliken." says that
motor oil and an oil filter were used, and that the hydraulics only were
looked at. A word counts as material when a verb says it was put in or
changed, nothing in the sentence says that it was not, and the word is one
the company's own articles have, or one of a few consumables every workshop
uses. The words are matched, never guessed at: a sentence the rules do not
understand gives nothing. No language model is asked, and the note is only
data here.
"""

import re

from dataclasses import dataclass
from decimal import Decimal


_TOKEN = re.compile(r"[a-zåäöéü]+(?:-[a-zåäöéü]+)*|\d+(?:[.,]\d+)?|[,;]", re.IGNORECASE)
_SENTENCE = re.compile(r"(?<!\d)[.!?](?!\d)|[\n:•]| - ")

# Put in or changed, as done: "bytt", "fyllt på", "ersatte". Not "byta" or
# "bytas", which is what should be done.
USED = {
    "bytt", "bytta", "bytte", "bytts", "byttes", "byte", "utbytt", "utbytta", "bytat", "bytade", "ersatt", "ersatta",
    "ersatte", "ersatts", "fyllt", "fyllde", "fyllts", "påfyllt", "påfylld", "påfyllda", "påfyllning", "installerat",
    "installerade", "installerats", "oljebyte", "filterbyte",
}
# These count only when what follows is said to be new: "monterat ny slang".
USED_IF_NEW = {"monterat", "monterade", "monterats", "satt", "satte", "lagt", "lade", "dragit", "drog"}
# Done, but nothing was used: ends what the verb before it covers.
OTHER_WORK = {
    "kontrollerat", "kontrollerade", "kontrollerats", "kollat", "kollade", "mätt", "mätte", "provkört", "provkörde",
    "provkörd", "testat", "testade", "justerat", "justerade", "rengjort", "rengjorde", "rengjord", "rengjorda", "tvättat", "tvättade",
    "smort", "smorde", "svarvat", "svarvade", "svetsat", "svetsade", "lagat", "lagade", "reparerat", "reparerade",
    "demonterat", "demonterade", "monterat", "monterade", "satt", "satte", "lagt", "lade", "dragit", "drog", "åtdragit",
    "efterdragit", "lossat", "lossade", "tömt", "tömde", "tappat", "tappade", "sökt", "felsökt", "felsökte", "undersökt", "undersökte",
    "hittat", "hittade", "sett", "såg", "lämnat", "lämnade", "beställt", "beställde", "återställt", "luftat", "luftade", "kalibrerat",
    "inspekterat", "inspekterade", "besiktat", "besiktigat", "noterat", "noterade", "sköljt", "blåst", "är", "var", "läcker",
    "läckte", "saknas", "saknades", "behöver", "behövde", "bör", "ska", "skall", "måste", "rekommenderar", "rekommenderas",
    "fungerar", "fungerade", "ser", "håller", "höll", "kontroll", "provkörning", "rengöring", "smörjning", "justering", "mätning",
}
NOT = {"inte", "ej", "aldrig", "utan", "inga", "inget", "ingen"}
# What comes after these says where or why, not what.
_ABOUT = {"i", "till", "från", "för", "vid", "under", "enligt", "mot", "hos", "efter", "innan", "pga", "grund", "eftersom",
          "som", "på", "av", "genom", "mellan", "då", "när", "om"}
_AGAIN = {"och", "samt", "plus", ",", ";", "inkl", "inklusive", "med"}
_NEW = {"ny", "nya", "nytt"}
_UNITS = {"l": "l", "liter": "l", "litrar": "l", "lit": "l", "ltr": "l", "st": "st", "styck": "st", "stycken": "st",
          "m": "m", "meter": "m", "kg": "kg", "kilo": "kg", "dl": "dl"}
_COUNTS = {"en": 1, "ett": 1, "två": 2, "tre": 3, "fyra": 4, "fem": 5, "sex": 6, "sju": 7, "åtta": 8, "nio": 9, "tio": 10,
           "båda": 2, "bägge": 2}

# Words in article names that are no article by themselves.
_NO_ARTICLE = {
    "fram", "bak", "främre", "bakre", "vänster", "höger", "inre", "yttre", "övre", "undre", "liten", "stor", "lös", "lösa",
    "sats", "komplett", "original", "motor", "motorn", "maskin", "service", "standard", "universal", "med", "utan", "för", "till", "och",
    "svart", "vit", "röd", "blå", "grön", "gul", "kort", "lång", "extra", "typ", "modell", "arbete", "hydraulik", "broms",
    "bromsar", "kyl", "bränsle", "luft", "vatten", "växel", "flaska", "burk", "fat", "dunk", "rulle", "påse", "mm", "cm", "tum",
}

# Used in every workshop, also when it is not among the articles. The last
# word decides, so "motorolja" is an oil.
CONSUMABLES = (
    "olja", "filter", "glykol", "kylarvätska", "bromsvätska", "spolarvätska", "vätska", "fett", "packning", "slang", "rem",
    "bromsbelägg", "bromsskiva", "batteri", "tändstift", "lampa", "glödlampa", "säkring", "köldmedium", "adblue",
)

_ENDINGS = ("orna", "arna", "erna", "ret", "ren", "or", "ar", "er", "an", "en", "et", "na", "n", "a", "e")


def root(word: str) -> str:
    """The word without its ending: "oljan", "oljor" and "olja" are all
    "olj"; "filtret" and "filter" both "filt"."""
    for ending in _ENDINGS:
        if word.endswith(ending) and len(word) - len(ending) >= 3:
            word = word[:-len(ending)]
            break
    # "kilremmen" and "kilrem".
    if len(word) > 3 and word[-1] == word[-2]:
        word = word[:-1]
    return word


_CONSUMABLE_ROOTS = {root(word): word for word in CONSUMABLES}


def name_roots(name: str) -> set[str]:
    """The words of an article's name that say what it is."""
    return {root(word) for word in re.findall(r"[a-zåäöéü]+", name.lower())
            if len(word) >= 3 and word not in _NO_ARTICLE}


def is_consumable(name: str) -> bool:
    """Whether an article's name says it is one of CONSUMABLES."""
    return any(matches(each, known) for each in name_roots(name) for known in _CONSUMABLE_ROOTS)


def matches(said: str, named: str) -> int:
    """How well a word in a note fits a word in an article's name, as
    roots: 3 the same, 2 one ends with the other ("olja" and "motorolja"),
    1 they start and end alike ("hydrauloljefilter" and "hydraulfilter"),
    0 not at all."""
    if said == named:
        return 3
    short, long = sorted((said, named), key=len)
    if len(short) >= 3 and long.endswith(short) and len(long) - len(short) >= 2:
        return 2
    if len(short) >= 8 and said[:5] == named[:5] and said[-4:] == named[-4:]:
        return 1
    return 0


@dataclass(frozen=True)
class Mention:
    """Material a note says was used."""

    word: str
    root: str
    # The sentence it stands in, as written.
    quote: str
    # The amount in the note, when it gives one, and its unit.
    quantity: Decimal | None = None
    unit: str | None = None


class Vocabulary:
    """The words that mean material in one company's notes."""

    def __init__(self, names):
        self.roots: set[str] = set()
        for name in names:
            self.roots |= name_roots(name)
        self._known: dict[str, bool] = {}

    def knows(self, word: str) -> bool:
        """Whether the word is an article's, or a common consumable."""
        if word in _NO_ARTICLE or len(word) < 3:
            return False
        found = root(word)
        if found not in self._known:
            self._known[found] = found in self.roots or any(
                found == each or (found.endswith(each) and len(found) - len(each) >= 3)
                for each in _CONSUMABLE_ROOTS) or (
                # "beläggen" are the "bromsbelägg".
                len(found) >= 4 and any(each.endswith(found) and len(each) - len(found) >= 3
                                        for each in (*self.roots, *_CONSUMABLE_ROOTS)))
        return self._known[found]


def _amount(tokens: list[str], index: int) -> tuple[Decimal | None, str | None]:
    """The number just before the word, past its unit and "ny": "4 liter
    ny motorolja"."""
    unit = None
    for token in reversed(tokens[max(0, index - 4):index]):
        if token in _UNITS and unit is None:
            unit = _UNITS[token]
        elif token in _COUNTS and token not in ("en", "ett"):
            return Decimal(_COUNTS[token]), unit
        elif token[0].isdigit():
            return Decimal(token.replace(",", ".")), unit
        elif token not in _NEW and token not in ("av", "original"):
            break
    return None, None


def _verb(tokens: list[str], index: int) -> str | None:
    """"used", "other", or None for a word that is no verb."""
    token = tokens[index]
    if token in USED:
        # "byte" before "behövs", and "olja byte" are both the noun.
        return "used"
    if token in USED_IF_NEW:
        for later in tokens[index + 1:index + 7]:
            if later in _NEW:
                return "used"
            if later in USED or later in OTHER_WORK:
                break
        return "other"
    return "other" if token in OTHER_WORK else None


def read(text: str | None, vocabulary: Vocabulary) -> list[Mention]:
    """The material the note says was used, each kind once."""
    found: dict[str, Mention] = {}
    for sentence in _SENTENCE.split(text or ""):
        tokens = [token.lower() for token in _TOKEN.findall(sentence)]
        if not tokens or "kundens" in tokens:
            # "med kundens egen olja": it was not ours.
            continue
        # "Filtret är bytt": "är" is a part of what follows it.
        verbs = [(index, kind) for index in range(len(tokens)) if (kind := _verb(tokens, index))
                 and not (tokens[index] in ("är", "var", "blev") and tokens[index + 1:index + 2]
                          and tokens[index + 1] in USED)]
        for position, (index, kind) in enumerate(verbs):
            if kind != "used":
                continue
            end = verbs[position + 1][0] if position + 1 < len(verbs) else len(tokens)
            start = verbs[position - 1][0] + 1 if position else 0
            around = tokens[max(start, index - 3):index] + tokens[index + 1:min(index + 3, end)]
            if NOT & set(around) or "kunden" in tokens[start:index]:
                continue
            words = _objects(tokens, index + 1, end, vocabulary)
            # "Motorolja och oljefilter bytta": what was changed comes first.
            if not words:
                words = _objects(tokens, start, index, vocabulary)
            # "Oljebyte": the word itself says it.
            if not words and tokens[index] in ("oljebyte", "filterbyte"):
                words = [(index, "olja" if tokens[index] == "oljebyte" else "filter")]
            for at, word in words:
                if root(word) in found:
                    continue
                quantity, unit = _amount(tokens, at)
                found[root(word)] = Mention(word, root(word), " ".join(sentence.split()), quantity, unit)
    # "Bytt motorolja och filter. Fyllt på olja.": the oil is the same one.
    return [each for each in found.values()
            if not any(other is not each and matches(each.root, other.root) == 2 and len(each.root) < len(other.root)
                       for other in found.values())]


def _objects(tokens: list[str], start: int, end: int, vocabulary: Vocabulary) -> list[tuple[int, str]]:
    """The material words among the tokens, leaving out what a preposition
    says is only where or why."""
    words, aside = [], False
    for index in range(start, end):
        token = tokens[index]
        if token in _AGAIN:
            aside = False
        elif token in _ABOUT:
            # "fyllt på olja", and "byte av olja".
            aside = not (index == start and token in ("på", "i", "av"))
        elif not aside and vocabulary.knows(token):
            words.append((index, token))
    return words
