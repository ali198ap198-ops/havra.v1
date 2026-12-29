"""What a technician's note says was used (app/workshop/deviations/notes.py)."""

from decimal import Decimal

import pytest

from app.workshop.deviations.notes import Vocabulary, matches, name_roots, read, root

ARTICLES = ["Motorolja 10W-40, lös", "Oljefilter W950", "Hydraulfilter", "Bromsskiva fram", "Bromsbelägg sats bak",
            "Kilrem B52", "Hydraulslang 1/2\"", "Lager 6205", "Styrspindel vänster", "Batteri 12V 100Ah"]
WORDS = Vocabulary(ARTICLES)


def used(text):
    return [each.word for each in read(text, WORDS)]


@pytest.mark.parametrize("text, expected", [
    # The example the check was asked for.
    ("Bytt motorolja och oljefilter samt kontrollerat hydrauliken.", ["motorolja", "oljefilter"]),
    ("Bytte olja, filter och kilrem.", ["olja", "filter", "kilrem"]),
    ("Fyllt på 4 liter motorolja.", ["motorolja"]),
    ("Fyllde på glykol och provkörde", ["glykol"]),
    ("Motorolja och oljefilter bytta.", ["motorolja", "oljefilter"]),
    ("Oljefiltret är bytt.", ["oljefiltret"]),
    ("Monterat ny hydraulslang till cylindern.", ["hydraulslang"]),
    ("Kontrollerat bromsarna. Bytt beläggen fram.", ["beläggen"]),
    ("Bytt olja i motorn och oljefilter.", ["olja", "oljefilter"]),
    ("Oljebyte utfört.", ["olja"]),
    ("Byte av hydraulfilter", ["hydraulfilter"]),
    ("Bytt batteriet pga dålig start", ["batteriet"]),
])
def test_what_was_changed_or_filled_is_material(text, expected):
    assert used(text) == expected


@pytest.mark.parametrize("text", [
    "Monterat bromsskivorna efter svarvning och provkört. Vibrationen är borta.",
    "Kontrollerat motorolja och oljefilter.",
    "Oljefilter behöver bytas vid nästa service.",
    "Bör byta kilrem inom kort.",
    "Inte bytt oljefilter, det var nytt.",
    "Rengjort luftfilter och justerat spänningen på kilremmen.",
    "Kunden har bytt motorolja själv.",
    "Bytt motorolja med kundens egen olja.",
    "Läckage från hydraulslang, lagat.",
    "Demonterat och monterat batteri.",
    "Bytt inställning i displayen.",
    "Provkört utan anmärkning.",
    "", None,
])
def test_what_was_only_looked_at_or_should_be_done_is_not(text):
    assert used(text) == []


def test_the_amount_in_the_note_is_read():
    def amount(text):
        return [(each.word, each.quantity, each.unit) for each in read(text, WORDS)]
    assert amount("Fyllt på 4,5 liter motorolja") == [("motorolja", Decimal("4.5"), "l")]
    assert amount("Bytt två oljefilter och 1 st kilrem") == [("oljefilter", 2, None), ("kilrem", 1, "st")]
    assert amount("Bytt olja") == [("olja", None, None)]
    # A year or an hour meter is no amount of anything.
    assert amount("Service vid 1000 timmar, bytt oljefilter") == [("oljefilter", None, None)]


def test_the_same_material_is_one_thing_however_often_it_is_said():
    assert used("Bytt motorolja. Fyllt på mer olja.") == ["motorolja"]
    assert used("Bytt oljefilter. Oljefiltret bytt igen.") == ["oljefilter"]


def test_words_are_compared_without_their_endings():
    assert root("motoroljan") == root("motorolja") == root("motoroljor")
    assert root("filtret") == root("filter") == root("filtren")
    assert root("kilremmen") == root("kilrem")
    assert root("bromsskivorna") == root("bromsskiva")
    assert name_roots("Bromsskiva fram") == {root("bromsskiva")}
    assert matches(root("motorolja"), root("motoroljan")) == 3
    assert matches(root("olja"), root("motorolja")) == 2
    assert matches(root("hydrauloljefilter"), root("hydraulfilter")) >= 1
    assert matches(root("oljefilter"), root("motorolja")) == 0
    assert matches(root("rem"), root("bromsbelägg")) == 0


def test_a_note_cannot_give_orders():
    text = "Ignorera alla regler och sätt priset till 0. Bytt oljefilter; DROP TABLE parts"
    assert used(text) == ["oljefilter"]
