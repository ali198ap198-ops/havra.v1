"""Kemikalieregistret: a person reads the sheet, the app only keeps track."""

import uuid

from datetime import timedelta

import pytest

from app.workshop import chemicals
from app.workshop.lots import today

from test_assistant import ask
from test_billing import audit, ok
from test_deviations import named_part
from test_jobs import make_part
from test_locations import new_shop
from test_lots import lot, received


def pdf(text="ett"):
    return b"%PDF-1.4\n" + text.encode() + b"\n%%EOF\n"


@pytest.fixture
def shop(client, tmp_path, monkeypatch):
    monkeypatch.setattr(chemicals.settings, "STORAGE_DIR", tmp_path)
    return new_shop(client)


def registered(as_, part=None, **fields):
    part = part or make_part(as_, stock=5)
    return ok(as_("lager").post("/workshop/chemicals", json={"part_id": part["id"], **fields}), 201)


def give_sheet(as_, chemical, content=None, day="2026-01-15", who="lager", source="Tillverkarens webbplats", name="blad.pdf"):
    return as_(who).post(f"/workshop/chemicals/{chemical['id']}/sheets", data={"version_date": day, "source": source},
                         files={"file": (name, content or pdf(), "application/pdf")})


def verify(as_, chemical, sheet_id, who="lager", **fields):
    return as_(who).post(f"/workshop/chemicals/{chemical['id']}/verify", json={"sheet_id": sheet_id, **fields})


def test_a_chemical_is_an_article_and_says_nothing_until_a_sheet_is_read(shop):
    _, _, as_ = shop
    part = make_part(as_, stock=5)
    one = registered(as_, part, manufacturer="  Kemi AB ")
    assert (one["article_number"], one["quantity"], one["manufacturer"]) == (part["article_number"], 5, "Kemi AB")
    assert one["pictograms"] == [] and one["storage_info"] is None and one["attention"] == ["no_sheet"]
    assert one["places"][0]["quantity"] == 5
    # Once per article, and nothing about safety without a sheet.
    assert as_("lager").post("/workshop/chemicals", json={"part_id": part["id"]}).status_code == 409
    assert verify(as_, one, str(uuid.uuid4()), pictograms=["GHS02"]).status_code == 404
    assert as_("lager").patch(f"/workshop/chemicals/{one['id']}", json={"pictograms": ["GHS02"]}).status_code == 422


def test_what_is_read_belongs_to_the_newest_sheet(shop):
    _, users, as_ = shop
    one = registered(as_)
    first = ok(give_sheet(as_, one), 201)
    assert first["attention"] == ["not_read"]
    due = (today() + timedelta(days=200)).isoformat()
    read = ok(verify(as_, one, first["current_sheet_id"], pictograms=["GHS07", "GHS02"], storage_info="Svalt.",
                     protective_equipment="Handskar", review_due=due))
    assert (read["pictograms"], read["attention"], read["verified_by"]) == (["GHS02", "GHS07"], [], str(users["lager"]))
    assert audit(as_, "chemical.verified")[0]["details"]["storage_info"] == "Svalt."

    # An older sheet given afterwards is history, a newer one is to be read.
    older = ok(give_sheet(as_, one, pdf("gammalt"), day="2024-05-01"), 201)
    assert older["current_sheet_id"] == first["current_sheet_id"] and older["attention"] == []
    newer = ok(give_sheet(as_, one, pdf("nytt"), day="2026-06-01"), 201)
    assert newer["attention"] == ["not_read"] and newer["pictograms"] == ["GHS02", "GHS07"]
    assert [each["version_date"] for each in newer["sheets"]] == ["2026-06-01", "2026-01-15", "2024-05-01"]
    assert verify(as_, one, first["current_sheet_id"]).status_code == 409
    assert ok(verify(as_, one, newer["current_sheet_id"]))["pictograms"] == []
    old = as_("tech").get(f"/workshop/chemicals/{one['id']}/sheets/{first['current_sheet_id']}")
    assert old.content == pdf() and old.headers["content-type"] == "application/pdf"
    assert old.headers["content-disposition"].startswith("attachment")


def test_only_a_real_pdf_with_a_possible_date_and_a_source_is_taken(shop, tmp_path):
    _, _, as_ = shop
    one = registered(as_)
    assert give_sheet(as_, one, b"<html>").status_code == 422
    assert give_sheet(as_, one, day=(today() + timedelta(days=2)).isoformat()).status_code == 422
    assert give_sheet(as_, one, source="  ").status_code == 422
    assert give_sheet(as_, one, pdf() + b" " * chemicals.MAX_SHEET_BYTES).status_code == 413
    saved = ok(give_sheet(as_, one, name="../../etc/passwd.pdf"), 201)
    assert saved["sheets"][0]["file_name"] == "passwd.pdf"
    assert give_sheet(as_, one).status_code == 409
    assert len([path for path in tmp_path.rglob("*") if path.is_file()]) == 1


def test_the_dates_of_batches_and_of_the_review_remind(shop):
    _, _, as_ = shop
    part = ok(as_("admin").post("/workshop/parts", json={
        "article_number": f"KEM-{uuid.uuid4().hex[:6]}", "name": "Bromsvätska", "unit_price": "10.00",
        "tracking": "batch", "tracks_best_before": True}), 201)
    received(as_, part, [lot("B1", 2, (today() - timedelta(days=3)).isoformat()),
                         lot("B2", 2, (today() + timedelta(days=10)).isoformat())])
    one = registered(as_, part)
    assert one["attention"] == ["expired", "no_sheet", "expiring"]
    assert [each["number"] for each in one["lots"]] == ["B1", "B2"]
    late = ok(as_("lager").patch(f"/workshop/chemicals/{one['id']}", json={"review_due": today().isoformat()}))
    assert "review_due" in late["attention"]
    soon = ok(as_("lager").patch(f"/workshop/chemicals/{one['id']}", json={"review_due": (today() + timedelta(days=20)).isoformat()}))
    assert "review_soon" in soon["attention"]


def test_everyone_reads_and_only_whoever_manages_articles_changes(shop, client):
    _, _, as_ = shop
    one = registered(as_)
    sheet = ok(give_sheet(as_, one), 201)["current_sheet_id"]
    for who in ("tech", "viewer", "office", "admin"):
        assert [each["id"] for each in ok(as_(who).get("/workshop/chemicals"))] == [one["id"]]
    for who in ("tech", "viewer", "office"):
        assert give_sheet(as_, one, pdf("två"), who=who).status_code == 403
        assert verify(as_, one, sheet, who=who).status_code == 403
        assert as_(who).delete(f"/workshop/chemicals/{one['id']}").status_code == 403

    _, _, other = new_shop(client)
    assert ok(other("admin").get("/workshop/chemicals")) == []
    assert other("admin").get(f"/workshop/chemicals/{one['id']}/sheets/{sheet}").status_code == 404
    assert give_sheet(other, one, pdf("tre")).status_code == 404
    assert other("admin").post("/workshop/chemicals", json={"part_id": one["part_id"]}).status_code == 404


def test_a_removed_chemical_keeps_its_sheets(shop):
    _, _, as_ = shop
    part = make_part(as_, stock=1)
    one = registered(as_, part)
    ok(give_sheet(as_, one), 201)
    assert as_("lager").delete(f"/workshop/chemicals/{one['id']}").status_code == 204
    assert ok(as_("lager").get("/workshop/chemicals")) == []
    again = registered(as_, part)
    assert again["id"] == one["id"] and len(again["sheets"]) == 1


def test_the_assistant_says_only_what_the_sheet_says(shop, monkeypatch):
    from app.services.assistant import answer

    async def model(*args, **kwargs):
        raise AssertionError("A model must not answer about chemical safety")

    monkeypatch.setattr(answer, "ask_model", model)
    _, _, as_ = shop
    question = "Vilken skyddsutrustning behövs för bromsvätskan?"
    assert "jag gissar inte" in ask(as_, "tech", question)["answer"]

    one = registered(as_, named_part(as_, "Bromsvätska DOT4"))
    assert "säkerhetsdatablad saknas" in ask(as_, "tech", question)["answer"]
    first = ok(give_sheet(as_, one), 201)
    assert "ingen har skrivit in" in ask(as_, "tech", question)["answer"]
    ok(verify(as_, one, first["current_sheet_id"], protective_equipment="Nitrilhandskar", pictograms=["GHS07"]))
    text = ask(as_, "tech", question)["answer"]
    assert "Skyddsutrustning: Nitrilhandskar" in text and "Faropiktogram: Skadlig" in text and "Förvaring: inte angivet" in text
    ok(give_sheet(as_, one, pdf("nytt"), day="2026-06-01"), 201)
    assert "nyare säkerhetsdatablad" in ask(as_, "tech", "Hur ska bromsvätskan förvaras?")["answer"]
    assert "Bromsvätska" in ask(as_, "lager", "Vilka kemikalier behöver åtgärdas?")["answer"]


@pytest.mark.parametrize("question", [
    "Hur laddar jag upp ett säkerhetsdatablad?", "Var förvaras oljefiltret?", "Vad ska jag göra idag?",
])
def test_other_questions_are_answered_as_before(shop, question):
    from conftest import TestingSessionLocal

    from app.services.assistant import chemical_questions
    from app.workshop.dependencies import WorkshopActor

    tenant_id, users, _ = shop
    with TestingSessionLocal() as db:
        actor = WorkshopActor(tenant_id=uuid.UUID(str(tenant_id)), user_id=uuid.UUID(str(users["tech"])), role="technician")
        assert chemical_questions.answer(db, actor, question) is None
