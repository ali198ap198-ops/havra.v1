"""Importcentret: every import is kept with the stock before and after,
the same file is not saved twice by mistake, rows can be corrected or left
out, and an import can be undone without losing later work."""

import json

from decimal import Decimal

import pytest

from sqlalchemy import select

from conftest import TestingSessionLocal

from app.workshop.models import PartNumberDB, StockLocationDB, StockMovementDB, SupplierDB

from test_billing import audit, ok
from test_jobs import make_machine, make_part
from test_locations import new_shop, receive
from test_setup_import import csv_file, post


MAPPING = {"article_number": "Artnr", "name": "Benämning", "unit_price": "Pris", "purchase_price": "Inpris",
           "quantity": "Saldo"}


@pytest.fixture
def shop(client):
    return new_shop(client)


def stock_list(*rows: str) -> bytes:
    return csv_file("Artnr;Benämning;Pris;Inpris;Saldo", *rows)


def save(as_, content, who="admin", entity="parts", mapping=None, **data):
    return ok(post(as_, "save", content, who=who, entity=entity, mapping=mapping or MAPPING, **data))


def brake_disc(as_) -> None:
    part = make_part(as_, stock=5, price="100.00", number="BR-1")
    ok(as_("admin").patch(f"/workshop/parts/{part['id']}", json={"purchase_price": "60.00"}))


def undo(as_, run_id, who="admin", check=False):
    return as_(who).post(f"/workshop/setup-import/runs/{run_id}/undo{'-check' if check else ''}")


def by_number(as_) -> dict:
    return {part["article_number"]: part for part in as_("admin").get("/workshop/parts").json()}


def test_an_import_is_kept_with_the_stock_before_and_after(shop):
    _, _, as_ = shop
    brake_disc(as_)
    saved = save(as_, stock_list("BR-1;Bromsskiva;120;70;9", "FI-7;Filter;145;50;6"), system="winbas")
    assert saved["control"]["before"] == {"parts": 1, "quantity": "5", "value": "300"}
    # 5 kept at the new price 70, and 6 new at 50.
    assert saved["control"]["after"] == {"parts": 2, "quantity": "11", "value": "650"}
    assert saved["control"]["unexplained"] == {}
    [run] = ok(as_("lager").get("/workshop/setup-import/runs"))
    assert (run["id"], run["system"], run["status"], run["has_skipped"]) == (saved["run_id"], "winbas", "done", False)
    assert run["counts"]["created"] == 1 and run["counts"]["balances_kept"] == 1
    detail = ok(as_("admin").get(f"/workshop/setup-import/runs/{run['id']}"))
    changed = next(change for change in detail["changes"] if not change["created"])
    assert changed["fields"]["unit_price"] == {"from": "100", "to": "120"}
    # The office reads in customers and machines: it does not see articles.
    assert ok(as_("office").get("/workshop/setup-import/runs")) == []
    assert as_("office").get(f"/workshop/setup-import/runs/{run['id']}").status_code == 404
    assert as_("tech").get("/workshop/setup-import/runs").status_code == 403


def test_the_same_file_is_not_saved_twice_by_mistake(shop):
    _, _, as_ = shop
    content = stock_list("FI-7;Filter;145;50;6")
    first = save(as_, content)
    check = ok(post(as_, "check", content, entity="parts", mapping=MAPPING))
    assert check["already_imported"]["run_id"] == first["run_id"]
    refused = post(as_, "save", content, entity="parts", mapping=MAPPING)
    assert refused.status_code == 409 and "already been imported" in refused.json()["detail"]
    assert save(as_, content, again="true")["unchanged"] == 1
    ok(undo(as_, first["run_id"]))


def test_rows_are_corrected_or_left_out_one_by_one(shop):
    _, _, as_ = shop
    content = stock_list("A-1;Filter;12,50;8;3", "A-2;Rem;tolv;1;1", "A-3;=SUMMA(A1);9;1;-4")
    check = ok(post(as_, "check", content, entity="parts", mapping=MAPPING))
    assert check["error_rows"] == [3, 4]
    choices = {"corrections": json.dumps({"3": {"unit_price": "12"}}), "exclude": "[4]"}
    check = ok(post(as_, "check", content, entity="parts", mapping=MAPPING, **choices))
    assert (check["errors"], check["created"], check["skipped"], check["corrected"]) == (0, 2, 1, 1)
    saved = save(as_, content, **choices)
    assert saved["saved"] and set(by_number(as_)) == {"A-1", "A-2"}
    file = as_("admin").get(f"/workshop/setup-import/runs/{saved['run_id']}/skipped.csv")
    assert file.status_code == 200
    # What Excel would run as a formula is text.
    assert file.content.decode("utf-8-sig").splitlines()[1] == "4;A-3;'=SUMMA(A1);9;1;'-4"
    wrong = post(as_, "check", content, entity="parts", mapping=MAPPING, corrections='{"99": {"unit_price": "1"}}')
    assert wrong.status_code == 422


def test_what_looks_odd_is_pointed_out(shop):
    _, _, as_ = shop
    make_part(as_, price="100.00", number="00123")
    make_part(as_, price="100.00", number="B-1")
    check = ok(post(as_, "check", stock_list("123;Filter;10;20;1", "B-1;Olja;10000;;", "C-1;FÃ¶rgasare;5;;"),
                    entity="parts", mapping=MAPPING))
    assert check["errors"] == 0
    assert [(each["row"], each["code"]) for each in check["warnings"]] == [
        (2, "similar_number"), (2, "cost_over_price"), (3, "price_jump"), (4, "broken_letters")]


def test_supplier_shelf_levels_barcode_and_earlier_number(shop):
    tenant_id, _, as_ = shop
    content = csv_file(
        "Artnr;Benämning;Saldo;Min;Max;Hylla;Leverantör;Lev art;Ledtid;EAN;Gammalt",
        "A-1;Filter;12;2;20;a1-03;Mekano AB;HF-123;5;7310865004703;GML-1",
        "A-2;Rem;3;;;A1-03;mekano ab;;;;")
    mapping = {"article_number": "Artnr", "name": "Benämning", "quantity": "Saldo", "min_level": "Min",
               "max_level": "Max", "location": "Hylla", "supplier_name": "Leverantör",
               "supplier_article_number": "Lev art", "lead_time_days": "Ledtid", "barcode": "EAN",
               "old_number": "Gammalt"}
    check = ok(post(as_, "check", content, who="lager", entity="parts", mapping=mapping))
    assert (check["new_suppliers"], check["new_locations"], check["errors"]) == (["Mekano AB"], ["A1-03"], 0)
    saved = save(as_, content, who="lager", mapping=mapping)
    part = by_number(as_)["A-1"]
    assert (part["lead_time_days"], part["supplier_article_number"]) == (5, "HF-123")
    assert Decimal(str(part["max_level"])) == 20
    with TestingSessionLocal() as db:
        shelf = db.scalar(select(StockLocationDB).where(StockLocationDB.tenant_id == tenant_id,
                                                        StockLocationDB.code == "A1-03"))
        assert set(db.scalars(select(StockMovementDB.location_id))) == {shelf.id}
        assert db.scalars(select(SupplierDB.name).where(SupplierDB.tenant_id == tenant_id)).all() == ["Mekano AB"]
    # The same list once more changes nothing.
    again = ok(post(as_, "check", content, who="lager", entity="parts", mapping=mapping))
    assert (again["unchanged"], again["errors"]) == (2, 0)
    # A code that belongs to another article is refused.
    taken = csv_file("Artnr;Benämning;EAN;Gammalt", "B-1;Slang;7310865004703;", "B-2;Slang;;A-2")
    problems = ok(post(as_, "check", taken, entity="parts", mapping={
        "article_number": "Artnr", "name": "Benämning", "barcode": "EAN", "old_number": "Gammalt"}))["problems"]
    assert [each["code"] for each in problems] == ["barcode_taken", "number_taken"]

    report = ok(undo(as_, saved["run_id"], who="lager"))
    assert (report["zeroed"], report["after"]["quantity"]) == (2, "0")
    with TestingSessionLocal() as db:
        assert db.scalar(select(StockLocationDB).where(StockLocationDB.code == "A1-03")).archived_at is not None
        assert db.scalar(select(PartNumberDB).where(PartNumberDB.number == "GML-1")).retired_at is not None


def test_undo_puts_back_and_removes_what_the_import_made(shop):
    tenant_id, _, as_ = shop
    brake_disc(as_)
    content = stock_list("BR-1;Bromsskiva;120;70;", "FI-7;Filter;145;50;6", "SK-1;Skruv;2;1;")
    saved = save(as_, content)
    check = ok(undo(as_, saved["run_id"], check=True))
    assert (check["undone"], check["zeroed"], check["kept"], check["saved"]) == (2, 1, 0, False)
    assert set(by_number(as_)) == {"BR-1", "FI-7", "SK-1"}

    report = ok(undo(as_, saved["run_id"]))
    assert report["after"] == {"parts": 2, "quantity": "5", "value": "300"}
    parts = by_number(as_)
    # The ledger is only added to, so the article with stock stays, empty.
    assert set(parts) == {"BR-1", "FI-7"}
    assert Decimal(str(parts["BR-1"]["unit_price"])) == 100 and Decimal(str(parts["BR-1"]["purchase_price"])) == 60
    with TestingSessionLocal() as db:
        assert db.scalars(select(StockMovementDB.kind).where(
            StockMovementDB.tenant_id == tenant_id).order_by(StockMovementDB.sequence)).all() == [
                "opening_balance", "opening_balance", "opening_reversal"]
    assert undo(as_, saved["run_id"]).status_code == 409
    [entry] = audit(as_, "setup_import.undone")
    assert entry["details"]["zeroed"] == 1
    # Read in again, the article gets its opening balance once more.
    again = save(as_, content)
    assert (again["created"], again["opening_balances"]) == (1, 1)
    assert again["control"]["unexplained"] == {} and again["control"]["after"]["quantity"] == "11"


def test_undo_keeps_what_has_been_used_or_changed_since(shop):
    _, _, as_ = shop
    brake_disc(as_)
    saved = save(as_, stock_list("BR-1;Bromsskiva;120;70;", "FI-7;Filter;145;50;6", "SK-1;Skruv;2;1;"))
    parts = by_number(as_)
    ok(as_("admin").patch(f"/workshop/parts/{parts['BR-1']['id']}", json={"unit_price": "130.00"}))
    ok(as_("admin").patch(f"/workshop/parts/{parts['SK-1']['id']}", json={"name": "Skruv M8"}))
    assert receive(as_, parts["FI-7"], 2).status_code == 201
    report = ok(undo(as_, saved["run_id"]))
    assert {each["label"].split()[0]: each["reason"] for each in report["examples"]} == {
        "BR-1": "changed_since", "FI-7": "stock_moved", "SK-1": "changed_since"}
    after = by_number(as_)
    assert Decimal(str(after["BR-1"]["unit_price"])) == 130
    # What nobody has touched since does go back.
    assert Decimal(str(after["BR-1"]["purchase_price"])) == 60
    assert report["after"]["quantity"] == "13"
    detail = ok(as_("admin").get(f"/workshop/setup-import/runs/{saved['run_id']}", params={"outcome": "kept"}))
    assert detail["status"] == "partly_undone" and len(detail["changes"]) == 3


def test_undo_of_machines_and_their_new_owners(shop):
    _, _, as_ = shop
    make_machine(as_)  # MK-1042 Volvo L60H, Ekholms Åkeri AB
    content = csv_file("Kund;Modell;Regnr", "Ekholms Åkeri AB;Volvo L60H;ABC123", "Lindqvist Gräv;JCB 3CX;XYZ789",
                       "Berg Schakt;Case CX130;")
    mapping = {"customer_name": "Kund", "model": "Modell", "registration_number": "Regnr"}
    saved = save(as_, content, who="office", entity="machines", mapping=mapping)
    assert saved["control"]["after"] == {"customers": 3, "machines": 3} and saved["control"]["unexplained"] == {}
    machines = {machine["model"]: machine for machine in as_("office").get("/workshop/machines").json()}
    ok(as_("office").post("/workshop/work-orders", json={
        "customer_id": machines["JCB 3CX"]["customer_id"], "machine_id": machines["JCB 3CX"]["id"],
        "description": "Oljebyte"}), 201)
    report = ok(undo(as_, saved["run_id"], who="office"))
    # The machine with a job stays, and so does its owner.
    assert sorted(each["reason"] for each in report["examples"]) == ["in_use", "in_use"]
    assert report["after"] == {"customers": 2, "machines": 2}
    assert next(machine for machine in as_("office").get("/workshop/machines").json()
                if machine["model"] == "Volvo L60H")["registration_number"] is None


def test_another_company_has_its_own_imports(client):
    _, _, first = new_shop(client)
    saved = save(first, stock_list("FI-7;Filter;145;50;6"))
    _, _, second = new_shop(client)
    assert ok(second("admin").get("/workshop/setup-import/runs")) == []
    assert undo(second, saved["run_id"]).status_code == 404
    # The same file is new to the other company.
    assert save(second, stock_list("FI-7;Filter;145;50;6"))["created"] == 1


def test_the_lists_taken_out_can_be_read_in_again(shop):
    _, _, as_ = shop
    save(as_, stock_list("FI-7;Filter;145;50;6", "OL-1;Olja;89,50;55;2"))
    make_machine(as_)
    for entity, who in (("parts", "lager"), ("customers", "office"), ("machines", "office")):
        for file_format in ("csv", "xlsx"):
            file = as_(who).get(f"/workshop/setup-import/export/{entity}.{file_format}")
            assert file.status_code == 200
            read = ok(post(as_, "read", file.content, who=who))
            assert read["entity"] == entity
            check = ok(post(as_, "check", file.content, who=who, entity=entity, mapping=read["suggestions"][entity]))
            assert (check["created"], check["updated"], check["errors"]) == (0, 0, 0), (entity, check)
    assert as_("office").get("/workshop/setup-import/export/parts.csv").status_code == 403
