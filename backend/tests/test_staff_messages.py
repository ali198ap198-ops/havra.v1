"""Meddelanden: who sees which message, and what is unread."""

import uuid

from conftest import TestingSessionLocal

from app.security.models import UserDB

from test_billing import ok
from test_workshop_wishes import new_shop


BASE = "/workshop/staff-messages"


def thread(as_, who, key):
    return next(each for each in ok(as_(who).get(BASE)) if each["key"] == str(key))


def test_everyone_sees_the_workshops_messages_and_reading_clears_the_count(client):
    _, users, as_ = new_shop(client)
    sent = ok(as_("office").post(f"{BASE}/alla", json={"text": "  Möte 14.00 i dag. "}), 201)
    assert (sent["text"], sent["mine"]) == ("Möte 14.00 i dag.", True)
    assert thread(as_, "office", "alla")["unread"] == 0
    for who in ("tech", "lager", "admin"):
        entry = thread(as_, who, "alla")
        assert (entry["unread"], entry["last"]["text"], entry["last"]["mine"]) == (1, "Möte 14.00 i dag.", False)
    [message] = ok(as_("tech").get(f"{BASE}/alla"))
    # Loading the messages is not reading them; opening the thread is.
    assert thread(as_, "tech", "alla")["unread"] == 1
    assert as_("tech").post(f"{BASE}/alla/read", json={"up_to": message["created_at"]}).status_code == 204
    assert thread(as_, "tech", "alla")["unread"] == 0
    assert thread(as_, "lager", "alla")["unread"] == 1
    # A message that came after the last one shown is still unread.
    ok(as_("office").post(f"{BASE}/alla", json={"text": "Flyttat till 15."}), 201)
    as_("tech").post(f"{BASE}/alla/read", json={"up_to": message["created_at"]})
    assert thread(as_, "tech", "alla")["unread"] == 1


def test_a_private_message_is_seen_by_the_two_only(client):
    _, users, as_ = new_shop(client)
    ok(as_("tech").post(f"{BASE}/{users['office']}", json={"text": "Jag är sjuk i morgon."}), 201)
    assert thread(as_, "office", users["tech"])["unread"] == 1
    assert [each["text"] for each in ok(as_("office").get(f"{BASE}/{users['tech']}"))] == ["Jag är sjuk i morgon."]
    for who in ("admin", "lager"):
        assert ok(as_(who).get(f"{BASE}/{users['tech']}")) == []
        assert "sjuk" not in as_(who).get(BASE).text
        assert ok(as_(who).get(f"{BASE}/alla")) == []


def test_viewers_outsiders_and_bad_texts_are_refused(client):
    _, users, as_ = new_shop(client)
    assert as_("viewer").get(BASE).status_code == 403
    assert as_("viewer").post(f"{BASE}/alla", json={"text": "x"}).status_code == 403
    assert str(users["viewer"]) not in {each["key"] for each in ok(as_("tech").get(BASE))}
    assert as_("tech").post(f"{BASE}/{users['viewer']}", json={"text": "x"}).status_code == 404
    assert as_("tech").post(f"{BASE}/{users['tech']}", json={"text": "x"}).status_code == 422
    for body in ({"text": "   "}, {"text": "x" * 2001}, {}):
        assert as_("tech").post(f"{BASE}/alla", json=body).status_code == 422
    _, others, theirs = new_shop(client)
    for key in (users["tech"], uuid.uuid4(), "nagot"):
        assert theirs("office").get(f"{BASE}/{key}").status_code == 404
        assert theirs("office").post(f"{BASE}/{key}", json={"text": "x"}).status_code == 404
    ok(as_("tech").post(f"{BASE}/alla", json={"text": "Bara vi"}), 201)
    assert ok(theirs("office").get(f"{BASE}/alla")) == []
    assert thread(theirs, "office", "alla")["unread"] == 0


def test_a_deactivated_colleague_can_be_read_but_not_written_to(client):
    _, users, as_ = new_shop(client)
    ok(as_("tech").post(f"{BASE}/{users['office']}", json={"text": "Hej"}), 201)
    with TestingSessionLocal() as db:
        db.get(UserDB, users["tech"]).is_active = False
        db.get(UserDB, users["lager"]).is_active = False
        db.commit()
    assert thread(as_, "office", users["tech"])["active"] is False
    assert as_("office").post(f"{BASE}/{users['tech']}", json={"text": "Hej!"}).status_code == 409
    # Someone deactivated and never written to is not listed.
    assert str(users["lager"]) not in {each["key"] for each in ok(as_("office").get(BASE))}
