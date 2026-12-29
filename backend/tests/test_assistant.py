"""The business assistant (app/services/assistant): tenant isolation, role
protection, read-only tools, Dagens läge and answers without a language
model, and sources that point at real objects."""

import uuid

from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from conftest import TestingSessionLocal

from app.audit.models import AuditLogDB
from app.core.config import settings
from app.security.permissions import UserRole
from app.services.assistant.facts import kronor
from app.services.knowledge.models import KnowledgeChunkDB, KnowledgeDocumentDB
from app.workshop import lots
from app.workshop.models import (
    CustomerDB,
    MachineDB,
    PartDB,
    StockCountDB,
    WorkOrderDB,
)

from test_jobs import shift_clock
from test_workshop import act_as, create_tenant, create_user


ROLES = {
    "admin": UserRole.CUSTOMER_ADMIN,
    "office": UserRole.OFFICE,
    "warehouse": UserRole.WAREHOUSE,
    "tech": UserRole.TECHNICIAN,
    "viewer": UserRole.VIEWER,
}


@pytest.fixture(autouse=True)
def rules_mode(monkeypatch):
    """No language model unless a test sets one."""
    monkeypatch.setattr(settings, "AI_PROVIDER", "none")


def _seed(as_, number: str):
    """A machine, a job done by the technician with more parts than in
    stock (negative balance), waiting for invoicing, and a late
    unassigned job."""
    admin = as_("admin")
    customer = admin.post("/workshop/customers", json={"name": f"Kund {number}"}).json()
    machine = admin.post("/workshop/machines", json={
        "machine_number": f"MK-{number}", "model": "Volvo L60H", "customer_id": customer["id"],
    }).json()
    warehouse = next(loc for loc in admin.get("/workshop/locations").json() if loc["is_default"])
    part = admin.post("/workshop/parts", json={
        "article_number": f"ART-{number}", "name": "Hydraulslang", "initial_stock": 1,
        "unit_price": "250.00", "default_location_id": warehouse["id"], "min_level": 5,
    })
    assert part.status_code == 201, part.text
    part = part.json()
    done = admin.post("/workshop/work-orders", json={
        "description": "Läckande slang", "machine_id": machine["id"], "assigned_to": str(as_.users["tech"]),
    }).json()
    tech = as_("tech")
    assert tech.post(f"/workshop/work-orders/{done['id']}/start").status_code == 200
    assert tech.post("/workshop/withdrawals", json={
        "part_id": part["id"], "work_order_id": done["id"], "quantity": 3,
    }).status_code == 201
    shift_clock(done["id"], 3700)
    assert tech.post(f"/workshop/work-orders/{done['id']}/complete",
                     json={"work_text": "bytt slang"}).status_code == 200
    # Sent in and not reviewed: the office is told, and it is not billed yet.
    submitted = as_("office").get("/assistant/briefing").json()["items"][0]
    assert (submitted["key"], submitted["source"]["id"]) == ("submitted", done["id"])
    assert as_("office").post(f"/workshop/work-orders/{done['id']}/approve").status_code == 200
    late = as_("admin").post("/workshop/work-orders", json={
        "description": "Service", "planned_date": (lots.today() - timedelta(days=3)).isoformat(),
    }).json()
    return {"customer": customer, "machine": machine, "part": part, "done": done, "late": late}


@pytest.fixture
def shops(client):
    """Two companies, each with one user per role and the same kind of data."""
    made = {}
    for key, number in (("a", "1001"), ("b", "2002")):
        with TestingSessionLocal() as db:
            tenant_id = create_tenant(db, name=f"Shop{key}").id
            users = {who: create_user(db, tenant_id, role=role.value).id for who, role in ROLES.items()}

        def as_(who, tenant_id=tenant_id, users=users):
            act_as(client, ROLES[who], tenant_id, users[who])
            return client
        as_.users = users
        as_.tenant_id = tenant_id
        made[key] = (as_, _seed(as_, number))
    return made


def ask(as_, who, question):
    response = as_(who).post("/assistant/ask", json={"question": question})
    assert response.status_code == 200, response.text
    return response.json()


def counts():
    with TestingSessionLocal() as db:
        return {
            model.__tablename__: db.scalar(select(func.count()).select_from(model))
            for model in (WorkOrderDB, StockCountDB, AuditLogDB, CustomerDB, MachineDB, PartDB)
        } | {
            "work_texts": tuple(db.scalars(select(WorkOrderDB.work_text).order_by(WorkOrderDB.id))),
        }


QUESTIONS = [
    "Vad ska jag ta tag i först idag?",
    "Vilka jobb väntar på fakturering?",
    "Vad behöver inventeras eller beställas?",
    "Visa historiken för MK-1001 och MK-2002",
    "Vilka partier går snart ut och vad finns i servicebilarna?",
    "Hur byter man hydraulslang på MK-1001 enligt manualen?",
]


# ---------------------------------------------------------------------------
# 1. Tenant isolation
# ---------------------------------------------------------------------------

def _ids_of(seed):
    return {str(seed[key]["id"]) for key in ("customer", "machine", "part", "done", "late")}


@pytest.mark.parametrize("who", ["admin", "office", "warehouse", "tech"])
def test_no_tool_answer_or_briefing_shows_another_company(shops, who):
    as_a, seed_a = shops["a"]
    _, seed_b = shops["b"]
    other = _ids_of(seed_b)
    for question in QUESTIONS:
        reply = ask(as_a, who, question)
        text = str(reply)
        assert not any(each in text for each in other), question
        assert "2002" not in reply["answer"], question
    briefing = as_a(who).get("/assistant/briefing").json()
    assert not any(each in str(briefing) for each in other)


# ---------------------------------------------------------------------------
# 2. Roles
# ---------------------------------------------------------------------------

def test_a_technician_never_gets_billing_amounts(shops):
    as_a, seed_a = shops["a"]
    reply = ask(as_a, "tech", "Vilka jobb väntar på fakturering? Hur mycket kr är ofakturerat?")
    assert reply["refused"] and "kontoret" in reply["refused"][0]
    assert all(fact["tool"] != "billing" for fact in reply["facts"])
    assert " kr" not in reply["answer"] and " kr" not in reply["answer"]
    briefing = as_a("tech").get("/assistant/briefing").json()
    assert all(item["key"] != "billing" for item in briefing["items"])
    assert "kr" not in str(briefing)


def test_a_technician_sees_only_own_and_unassigned_jobs(shops):
    as_a, seed_a = shops["a"]
    other = as_a("admin").post("/workshop/work-orders", json={
        "description": "Annans jobb", "assigned_to": str(as_a.users["admin"]),
    }).json()
    reply = ask(as_a, "tech", "Vilka jobb har jag?")
    assert other["id"] not in str(reply)
    assert seed_a["late"]["id"] in str(reply)  # unassigned


@pytest.mark.parametrize("path, method", [
    ("/assistant/briefing", "get"), ("/assistant/briefing/summary", "get"),
    ("/assistant/status", "get"), ("/assistant/ask", "post"),
])
def test_viewers_and_platform_admins_have_no_assistant(shops, client, path, method):
    as_a, _ = shops["a"]
    body = {"json": {"question": "Vad ska jag göra?"}} if method == "post" else {}
    assert getattr(as_a("viewer"), method)(path, **body).status_code == 403
    act_as(client, UserRole.PLATFORM_ADMIN, None, uuid.uuid4())
    assert getattr(client, method)(path, **body).status_code == 403


# ---------------------------------------------------------------------------
# 3. Tools only read; Dagens läge and answers without a model
# ---------------------------------------------------------------------------

def test_asking_changes_nothing(shops):
    as_a, _ = shops["a"]
    before = counts()
    for who in ("admin", "office", "warehouse", "tech"):
        for question in QUESTIONS:
            ask(as_a, who, question)
        as_a(who).get("/assistant/briefing")
    assert counts() == before


def test_briefing_per_role_is_exact_without_any_model(shops, monkeypatch):
    # Ollama is configured but nothing listens: the briefing does not care.
    monkeypatch.setattr(settings, "AI_PROVIDER", "ollama")
    monkeypatch.setattr(settings, "OLLAMA_BASE_URL", "http://127.0.0.1:9")
    as_a, seed_a = shops["a"]
    basis = as_a("office").get(f"/workshop/work-orders/{seed_a['done']['id']}").json()["basis"]

    office = as_a("office").get("/assistant/briefing").json()["items"]
    keys = [item["key"] for item in office]
    assert keys[:2] == ["billing", "late"] and "unassigned" in keys
    billing = office[0]
    assert billing["title"].startswith("1 jobb")
    assert kronor(Decimal(basis["net_amount"])) in billing["detail"]
    assert billing["source"] == {"kind": "work_order", "id": seed_a["done"]["id"],
                                 "label": "Order 1001 – Läckande slang",
                                 "route": f"/arbetsordrar/{seed_a['done']['id']}"}

    warehouse = {item["key"] for item in as_a("warehouse").get("/assistant/briefing").json()["items"]}
    assert {"negative", "below_min"} <= warehouse

    admin = as_a("admin").get("/assistant/briefing").json()["items"]
    assert 3 <= len(admin) <= 6

    tech = as_a("tech").get("/assistant/briefing").json()
    assert all(item["severity"] in ("high", "normal", "info") for item in tech["items"])

    summary = as_a("office").get("/assistant/briefing/summary").json()
    assert summary == {"summary": None, "model": None}


def test_an_answer_falls_back_to_facts_when_the_model_is_down(shops, monkeypatch):
    monkeypatch.setattr(settings, "AI_PROVIDER", "ollama")
    monkeypatch.setattr(settings, "OLLAMA_BASE_URL", "http://127.0.0.1:9")
    as_a, _ = shops["a"]
    reply = ask(as_a, "office", "Vilka jobb väntar på fakturering?")
    assert reply["mode"] == "fallback" and "svarar inte" in reply["notice"]
    assert "Ofakturerat värde totalt" in reply["answer"]
    assert reply["sources"]


def test_rules_mode_answers_the_same_every_time(shops):
    as_a, _ = shops["a"]
    first = ask(as_a, "warehouse", "Vad behöver inventeras eller beställas?")
    assert first["mode"] == "rules" and first["model"] is None
    assert "Saldon som är negativa: 1" in first["answer"]
    assert ask(as_a, "warehouse", "Vad behöver inventeras eller beställas?")["answer"] == first["answer"]


def test_the_model_gets_the_facts_and_only_words_them(shops, monkeypatch):
    monkeypatch.setattr(settings, "AI_PROVIDER", "ollama")
    seen = {}

    async def fake_generate(prompt=None, system_prompt=None, history=None):
        seen.update(prompt=prompt, system=system_prompt, history=history)
        return "Fakturera order 1001 först."

    from app.services.ollama.client import ollama_client
    monkeypatch.setattr(ollama_client, "generate", fake_generate)
    as_a, _ = shops["a"]
    response = as_a("office").post("/assistant/ask", json={
        "question": "Vilka jobb väntar på fakturering?",
        "history": [{"role": "user", "content": "Hej"}],
    }).json()
    assert response["mode"] == "ai" and response["answer"] == "Fakturera order 1001 först."
    assert "Ofakturerat värde totalt" in seen["prompt"]
    assert "hitta aldrig på" in seen["system"]
    assert seen["history"] == [{"role": "user", "content": "Hej"}]
    assert response["sources"]


def test_openai_compatible_provider_is_used_when_chosen(shops, monkeypatch):
    monkeypatch.setattr(settings, "AI_PROVIDER", "openai")
    monkeypatch.setattr(settings, "OPENAI_MODEL", "eu-model")

    async def fake_generate(prompt=None, system_prompt=None, history=None):
        return "Svar från EU-modellen."

    from app.services.ai_router.openai_client import openai_client
    monkeypatch.setattr(openai_client, "generate", fake_generate)
    as_a, _ = shops["a"]
    reply = ask(as_a, "office", "Vad ska jag ta tag i först idag?")
    assert (reply["answer"], reply["model"]) == ("Svar från EU-modellen.", "eu-model")
    assert as_a("office").get("/assistant/status").json() == {"provider": "openai", "model": "eu-model"}


# ---------------------------------------------------------------------------
# 4. Sources point at real objects of the caller's company
# ---------------------------------------------------------------------------

MODELS = {"work_order": WorkOrderDB, "part": PartDB, "stock_count": StockCountDB,
          "machine": MachineDB, "customer": CustomerDB}


def test_every_source_is_an_existing_object_of_the_company(shops):
    as_a, seed_a = shops["a"]
    seen = set()
    with TestingSessionLocal() as db:
        for who in ("admin", "office", "warehouse", "tech"):
            replies = [ask(as_a, who, question) for question in QUESTIONS]
            sources = [s for reply in replies for s in reply["sources"]]
            sources += [item["source"] for item in as_a(who).get("/assistant/briefing").json()["items"]
                        if item["source"]]
            for source in sources:
                model = MODELS[source["kind"]]
                found = db.get(model, uuid.UUID(source["id"]))
                assert found is not None and found.tenant_id == as_a.tenant_id, source
                seen.add(source["kind"])
    assert {"work_order", "part", "machine", "customer"} <= seen

    history = ask(as_a, "tech", "Visa historiken för MK-1001")
    labels = {s["label"] for s in history["sources"]}
    assert "MK-1001 Volvo L60H" in labels and "Order 1001" in labels


def test_routes_open_the_object_where_the_role_works_with_it(shops):
    as_a, seed_a = shops["a"]
    order_id, part_id = seed_a["done"]["id"], seed_a["part"]["id"]
    routes = {}
    for who in ("tech", "office"):
        reply = ask(as_a, who, "Visa historiken för MK-1001 och vad som behöver inventeras")
        routes[who] = {(s["kind"], s["id"]): s["route"] for s in reply["sources"]}
    assert routes["tech"][("work_order", order_id)] == f"/jobb/{order_id}"
    assert routes["office"][("work_order", order_id)] == f"/arbetsordrar/{order_id}"
    assert routes["tech"][("part", part_id)] == f"/lager/artiklar?artikel={part_id}"
    # A technician has no customer register: the machine is shown as text.
    assert routes["tech"][("machine", seed_a["machine"]["id"])] is None
    assert routes["office"][("machine", seed_a["machine"]["id"])] == "/kunder"


def test_manual_passages_are_found_without_the_embedding_model(shops, monkeypatch):
    monkeypatch.setattr(settings, "OLLAMA_BASE_URL", "http://127.0.0.1:9")
    as_a, _ = shops["a"]
    with TestingSessionLocal() as db:
        document = KnowledgeDocumentDB(tenant_id=as_a.tenant_id, uploaded_by=as_a.users["admin"],
                                       filename="L60H-manual.pdf", storage_path="x", status="processed")
        db.add(document)
        db.flush()
        db.add(KnowledgeChunkDB(document_id=document.id, tenant_id=as_a.tenant_id, chunk_index=0,
                                content="Hydraulslang byts med trycklöst system. Åtdragning 45 Nm."))
        db.commit()
        document_id = str(document.id)
    reply = ask(as_a, "tech", "Hur byter man hydraulslang på MK-1001 enligt manualen?")
    assert "Åtdragning 45 Nm" in reply["answer"]
    assert {"kind": "document", "id": document_id, "label": "L60H-manual.pdf", "route": None} in reply["sources"]
    # The other company never sees it.
    as_b, _ = shops["b"]
    assert document_id not in str(ask(as_b, "admin", "Hur byter man hydraulslang enligt manualen?"))


# ---------------------------------------------------------------------------
# Questions with one exact answer (precise.py)
# ---------------------------------------------------------------------------

def _facts(reply):
    return {each["tool"]: [fact.replace("\xa0", " ") for fact in each["facts"]] for each in reply["facts"]}


def test_what_was_invoiced_in_a_period(shops):
    as_, seed = shops["a"]
    question = "Hur mycket har vi fakturerat denna månad?"
    nothing = _facts(ask(as_, "office", question))
    assert list(nothing) == ["invoiced"] and ": 0,00 kr exkl. moms" in nothing["invoiced"][0]
    path = f"/workshop/work-orders/{seed['done']['id']}"
    assert as_("office").post(f"{path}/invoiced").status_code == 200
    basis = as_("office").get(path).json()["basis"]
    amount = kronor(Decimal(basis["net_amount"])).replace("\xa0", " ")
    for asked in (question, "Vad har vi fakturerat idag?", "hur mycket är fakturerat i år", "Vad är omsättningen denna vecka?",
                  "Hur mycket har vi fakturerat Kund 1001 de senaste 30 dagarna?"):
        assert amount in _facts(ask(as_, "office", asked))["invoiced"][0], asked
    assert ": 0,00 kr" in _facts(ask(as_, "office", "Hur mycket fakturerade vi förra månaden?"))["invoiced"][0]
    # A corrected invoice does not count.
    assert as_("office").post(f"{path}/correct-invoice", json={"reason": "Fel", "already_sent": True}).status_code == 200
    after = _facts(ask(as_, "office", question))["invoiced"]
    assert ": 0,00 kr" in after[0] and "krediterade" in after[2]
    # What waits to be invoiced is still another question, and money is the office's.
    assert "billing" in _facts(ask(as_, "office", "Vilka jobb är inte fakturerade ännu?"))
    refused = ask(as_, "tech", question)
    assert refused["refused"] and amount not in refused["answer"]
    assert ": 0,00 kr" in _facts(ask(shops["b"][0], "office", question))["invoiced"][0]


def test_which_jobs_are_late(shops):
    as_, seed = shops["a"]
    reply = ask(as_, "office", "Vilka jobb är försenade?")
    [facts] = _facts(reply).values()
    assert facts[0] == "Försenade jobb: 1" and seed["late"]["order_number"] in facts[1] and "3 dagar sen" in facts[1]
    assert [source["id"] for source in reply["sources"]] == [seed["late"]["id"]]
    as_("office").patch(f"/workshop/work-orders/{seed['late']['id']}", json={"planned_date": lots.today().isoformat()})
    assert "Inga jobb är försenade" in ask(as_, "office", "Har vi några försenade jobb?")["answer"]


def test_what_a_person_has_to_do_today(shops):
    as_, seed = shops["a"]
    late = f"/workshop/work-orders/{seed['late']['id']}"
    assert "inga jobb planerade idag" in ask(as_, "tech", "Vad ska jag göra idag?")["answer"]
    as_("office").patch(late, json={"assigned_to": str(as_.users["tech"])})
    mine = _facts(ask(as_, "tech", "Vad ska jag göra idag?"))
    assert list(mine) == ["my_day"] and seed["late"]["order_number"] in mine["my_day"][0]
    # The office has no jobs of its own, and is told what waits for it.
    assert list(_facts(ask(as_, "office", "Vad ska jag göra idag?"))) == ["today", "foresight"]


def test_who_is_at_work_now(shops):
    as_, seed = shops["a"]
    assert _facts(ask(as_, "office", "Vem är inne just nu?"))["at_work"] == ["Instämplade: 0"]
    assert as_("tech").post("/workshop/attendance/clock", json={"action": "in"}).status_code == 200
    late = f"/workshop/work-orders/{seed['late']['id']}"
    assert as_("tech").post(f"{late}/start").status_code == 200
    facts = _facts(ask(as_, "office", "Vem är inne just nu?"))["at_work"]
    assert facts[0] == "Instämplade: 1" and seed["late"]["order_number"] in facts[1]
    # Others see themselves only, as under Tider.
    other = _facts(ask(as_, "warehouse", "Vilka är instämplade?"))["at_work"]
    assert other[0] == "Du är inte instämplad." and seed["late"]["order_number"] not in " ".join(other)


def test_what_an_hour_costs(shops):
    as_, _ = shops["a"]
    facts = _facts(ask(as_, "office", "Vad kostar en timme?"))
    assert list(facts) == ["prices"] and "895,00 kr exkl. moms, 1 118,75 kr inkl. moms" in facts["prices"][0]
    refused = ask(as_, "tech", "Vad kostar en timme?")
    assert "895" not in refused["answer"] and refused["refused"]
    assert ask(as_, "office", "Hur ändrar jag timpriset?")["facts"][0]["tool"] == "app_guide"


@pytest.mark.parametrize("question, first, after", [
    ("fakturerat i mars", "2026-03-01", "2026-04-01"),
    ("fakturerat i december", "2025-12-01", "2026-01-01"),
    ("fakturerat förra månaden", "2026-05-01", "2026-06-01"),
    ("fakturerat förra veckan", "2026-06-08", "2026-06-15"),
    ("fakturerat 2025", "2025-01-01", "2026-01-01"),
    ("fakturerat senaste 7 dagarna", "2026-06-11", "2026-06-18"),
    ("fakturerat", "2026-06-01", "2026-07-01"),
])
def test_the_period_of_a_question(question, first, after):
    from app.services.assistant.precise import period
    assert [each.isoformat() for each in period(question, date(2026, 6, 17))[1:]] == [first, after]


def test_only_those_who_can_open_pyramid_are_sent_there(shops):
    as_, _ = shops["a"]
    question = "Stämmer lagret med företagets saldo?"
    assert "Arbetsordrar → Pyramid → Importera" in ask(as_, "office", question)["answer"]
    tech = ask(as_, "tech", question)["answer"]
    assert "Pyramid" not in tech and "Kontoret kan läsa in" in tech
