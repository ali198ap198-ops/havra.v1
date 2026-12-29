"""The assistant's answers about the app itself (app_guide.json): the right
answer for the role, however it is asked, and never a guess."""

import pytest

from app.core.config import settings
from app.security.permissions import Permission, UserRole, has_permission
from app.services.ai_router.openai_client import openai_client
from app.services.assistant import app_guide

from test_assistant import ask, counts, shops  # noqa: F401 (fixture)

# A platform administrator has no company and gets the document chat instead.
ROLES = [role.value for role in UserRole
         if has_permission(role, Permission.USE_AI) and role != UserRole.PLATFORM_ADMIN]
ENTRIES = app_guide._guide()["entries"]


@pytest.fixture(autouse=True)
def rules_mode(monkeypatch):
    """No language model: everything here works without one."""
    monkeypatch.setattr(settings, "AI_PROVIDER", "none")


def found_id(question, role):
    found = app_guide.find(question, role)
    return found["id"] if isinstance(found, dict) else found and found[0]


# ---------------------------------------------------------------------------
# The file
# ---------------------------------------------------------------------------

def test_the_file_is_whole():
    ids = [entry["id"] for entry in ENTRIES]
    assert len(ids) == len(set(ids))
    for entry in ENTRIES:
        assert set(entry.get("next", [])) <= set(ids) - {entry["id"]}, entry["id"]
        assert entry.get("text") or entry.get("steps") or entry.get("facts"), entry["id"]
        assert entry.get("page") in {None, "@jobs", *app_guide.PAGE_NAMES}, entry["id"]
        assert set(entry.get("roles", [])) <= {role.value for role in UserRole}
        for each in entry.get("can", []):
            Permission(each)
        # Whoever may not do it is told who does.
        if any(not app_guide.may_use(entry, role) for role in ROLES) and "roles" not in entry:
            assert entry.get("who"), entry["id"]


@pytest.mark.parametrize("role", ROLES)
def test_every_known_phrasing_finds_its_own_answer(role):
    for entry in ENTRIES:
        if app_guide.may_use(entry, role):
            for question in (entry["question"], *entry.get("also", [])):
                assert found_id(question, role) == entry["id"], question


def test_every_role_gets_example_questions():
    for role in ROLES:
        assert len(app_guide.starters(role)) >= 5, role
    # The first ones are about the role's own work.
    assert "Hur skapar jag en arbetsorder?" in app_guide.starters("office")[:6]
    assert "Hur tar jag emot en leverans?" in app_guide.starters("warehouse")[:6]
    assert "Hur gör jag klart ett jobb?" in app_guide.starters("technician")[:6]


# ---------------------------------------------------------------------------
# Finding the answer
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("question, role, expected", [
    # Said in other words than in the file.
    ("hur börjar jag jobba på en order", "technician", "start-job"),
    ("jag glömde stämpla ut igår vad gör jag", "technician", "forgot-clock"),
    ("hur tar jag lunch", "technician", "break"),
    ("hur lägger jag in olja på jobbet", "technician", "add-part"),
    ("var skriver jag vad jag gjort", "technician", "work-text"),
    ("vad gör jag om en del är slut", "technician", "order-part"),
    ("kan min chef se när jag är inloggad", "technician", "watched"),
    ("jag har glömt lösenordet", "technician", "password"),
    ("hur tar jag bort en kund", "customer_admin", "customer"),
    ("hur byter jag logga", "customer_admin", "company"),
    ("hur ändrar jag timpriset", "office", "prices"),
    ("hur flyttar jag ett jobb till en annan dag", "office", "schedule"),
    ("hur lägger jag upp en leverantör", "warehouse", "supplier"),
    ("hur skapar jag en offert", "office", "not-in-app"),
    ("vad kostar appen", "technician", "cost"),
    # Typing errors.
    ("hur stämplr jag in", "technician", "clock-in"),
    ("hur gör jag texten störe", "technician", "size"),
    ("hur gör jag en inventring", "warehouse", "count"),
    # Words of the trade.
    ("vad är saldo?", "technician", "Saldo"),
    ("vad är MK-nummer", "technician", "Maskinkort (MK-nummer)"),
    ("Vad betyder miniminivå?", "warehouse", "Miniminivå"),
    # Not about the app, or not known: no answer rather than a wrong one.
    ("hur bakar jag bröd", "technician", None),
    ("hur byter jag olja på en traktor", "technician", None),
    ("vad kostar mjölken", "customer_admin", None),
    ("hur många filter har vi kvar", "warehouse", None),
    ("hur går det idag", "office", None),
    ("hur mycket är ofakturerat", "office", None),
    ("vilka jobb är sena", "office", None),
])
def test_finds_the_answer_in_other_words(question, role, expected):
    assert found_id(question, role) == expected


# ---------------------------------------------------------------------------
# Through the assistant
# ---------------------------------------------------------------------------

def test_a_how_question_gets_steps_a_page_and_what_to_ask_next(shops):  # noqa: F811
    as_a, _ = shops["a"]
    reply = ask(as_a, "tech", "Hur gör jag klart ett jobb?")
    assert [each["tool"] for each in reply["facts"]] == ["app_guide"]
    assert reply["answer"].startswith("## Hur gör jag klart ett jobb?\n1. ")
    assert "”Skicka till kontoret”" in reply["answer"]
    assert [(each["kind"], each["route"]) for each in reply["sources"]] == [("page", "/jobb")]
    assert "Varför har jag fått tillbaka ett jobb?" in reply["follow_ups"]
    # A whole answer without a model: no word about the model missing.
    assert reply["notice"] is None and reply["proposals"] == [] and reply["refused"] == []


def test_the_page_is_the_roles_own(shops):  # noqa: F811
    as_a, _ = shops["a"]
    question = "Hur tar jag ett foto på jobbet?"
    assert ask(as_a, "tech", question)["sources"][0]["route"] == "/jobb"
    assert ask(as_a, "office", question)["sources"][0]["route"] == "/arbetsordrar"


def test_a_role_that_may_not_is_told_who_does_it(shops):  # noqa: F811
    as_a, _ = shops["a"]
    reply = ask(as_a, "tech", "Hur lägger jag till en användare?")
    assert "Din roll, tekniker, gör inte det här" in reply["answer"]
    assert "Administratören eller verkmästaren" in reply["answer"]
    assert "Inaktivera" not in reply["answer"] and reply["sources"] == []


def test_asking_how_never_prepares_an_action(shops):  # noqa: F811
    as_a, _ = shops["a"]
    before = counts()
    for question in ("Hur skapar jag en arbetsorder?", "Hur gör jag en inventering?", "Hur skriver jag vad jag har gjort?"):
        reply = ask(as_a, "admin", question)
        assert [each["tool"] for each in reply["facts"]] == ["app_guide"], question
        assert reply["proposals"] == [], question
    assert counts() == before


def test_says_plainly_when_it_does_not_know(shops):  # noqa: F811
    as_a, _ = shops["a"]
    for question in ("Hur bakar jag bröd?", "Hur lång är en giraff?", "blå banan"):
        reply = ask(as_a, "tech", question)
        assert [each["tool"] for each in reply["facts"]] == ["app_guide_unknown"], question
        assert "vill inte gissa" in reply["answer"] and "Rapportera ett problem" in reply["answer"]
        assert reply["follow_ups"] and reply["sources"] == []


def test_questions_about_the_companys_data_are_answered_as_before(shops):  # noqa: F811
    as_a, _ = shops["a"]
    for question, tool in (
        ("Vad ska jag göra idag?", "work_orders"),
        ("Vilka jobb är sena?", "work_orders"),
        ("Vad behöver beställas?", "to_order"),
        ("Vad är det för fel på MK-1001?", "machine_history"),
    ):
        used = [each["tool"] for each in ask(as_a, "admin", question)["facts"]]
        assert tool in used and not any(each.startswith("app_guide") for each in used), (question, used)


def test_the_guide_lists_only_what_the_role_can_do(shops):  # noqa: F811
    as_a, _ = shops["a"]
    tech = as_a("tech").get("/assistant/guide").json()
    admin = as_a("admin").get("/assistant/guide").json()
    assert "Hur stämplar jag in och ut?" in tech["start"]
    asked = [question for group in tech["groups"] for question in group["questions"]]
    assert set(tech["start"]) <= set(asked) and len(asked) == len(set(asked))
    assert "Hur fakturerar jag ett jobb?" not in asked
    assert any("Hur fakturerar jag ett jobb?" in group["questions"] for group in admin["groups"])


def test_a_model_words_the_answer_from_the_guide(shops, monkeypatch):  # noqa: F811
    seen = []

    async def fake_generate(prompt, system_prompt=None, history=None):
        seen.append(prompt)
        return "Tryck på Klar och sedan Skicka till kontoret."

    monkeypatch.setattr(settings, "AI_PROVIDER", "openai")
    monkeypatch.setattr(settings, "OPENAI_MODEL", "eu-model")
    monkeypatch.setattr(openai_client, "generate", fake_generate)
    as_a, _ = shops["a"]
    reply = ask(as_a, "tech", "Hur gör jag klart ett jobb?")
    assert reply["mode"] == "ai" and reply["answer"].startswith("Tryck på Klar")
    assert reply["follow_ups"] and reply["sources"][0]["kind"] == "page"
    assert "1. Öppna jobbet och tryck ”Klar – granska och skicka”." in seen[0]
    # The nearest other answers come along; other roles' ways do not.
    assert "MER OM APPEN" in seen[0] and "Godkänn för fakturering" not in seen[0]
