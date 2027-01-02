"""Who is calling? Nobody is believed without a proof."""
import pytest

from src.live.identity import Codes, Links, six_digits

KEY = "k" * 32


def test_a_link_opens_for_the_customer_it_was_made_for():
    now = [1000.0]
    links = Links(KEY, lambda: now[0])
    t = links.sign("7", minutes=10)
    assert links.read(t) == "7"
    now[0] += 601
    assert links.read(t) is None


def test_a_changed_link_opens_nothing():
    links = Links(KEY)
    t = links.sign("7")
    body, _, mark = t.partition(".")
    other = links.sign("8").partition(".")[0]
    assert [links.read(x) for x in (f"{other}.{mark}", body, body + ".", "", "a.b", "ü.ü", t + "x", Links("z" * 32).sign("7"))] == [None] * 8


def test_without_a_key_no_link_is_accepted():
    assert Links("").read(Links("").sign("7")) is None
    with pytest.raises(ValueError):
        Links("short")


@pytest.mark.parametrize("text,code", [
    ("It's 4 8 2 9 1 0.", "482910"), ("four eight two nine one zero", "482910"), ("482910", "482910"), ("four eighty two, nine ten", "482910"),
    ("four eight two nine one oh", "482910"), ("four double eight two one one", "488211"),
    ("four eight two", ""), ("My order is A81.", ""), ("No, I don't have it.", ""), ("4829101", ""),
])
def test_a_code_is_understood_as_people_say_it(text, code):
    assert six_digits(text) == code


def test_a_code_works_once_for_a_short_time_and_three_tries():
    now = [0.0]
    c = Codes(lambda: now[0])
    code = c.new("call", "K100")
    c.belongs("call", "7")
    assert c.check("call", "000000" if code != "000000" else "1") is None
    assert c.check("call", code) == "7" and c.check("call", code) is None
    code = c.new("call2", "K100")
    c.belongs("call2", "7")
    for _ in range(3):
        c.check("call2", "x")
    assert c.check("call2", code) is None
    code = c.new("call3", "K100")
    c.belongs("call3", "7")
    now[0] += 601
    assert c.check("call3", code) is None


def test_nobody_is_flooded_with_codes():
    now = [0.0]
    c = Codes(lambda: now[0])
    assert [bool(c.new(f"c{i}", "K100")) for i in range(5)] == [True, True, True, False, False]
    assert c.new("other", "K101")
    now[0] += 3601
    assert c.new("later", "K100")


def test_a_code_for_an_order_that_does_not_exist_never_works():
    c = Codes()
    code = c.new("call", "K999")
    assert c.check("call", code) is None
