"""Calls to a connected shop: nobody is anybody until it is proven, and money moves once."""
import asyncio

import pytest
from fastapi.testclient import TestClient

from src.control.actions import Outcome, State
from src.control.session import Call, Say
from src.live.identity import Links
from src.live.server import Options, create_app
from src.live.shop import Shop

from .test_server import HOME, LINE, FakeParts, call, until

KEY = "a-key-that-is-shared-with-the-shop-only"


class Real(Shop):
    """The sample orders behind the rules of a real shop: no caller is known in advance."""

    sample = False

    def __init__(self, outcomes=()):
        super().__init__()
        self.codes, self.outcomes, self.paid, self.down = {}, list(outcomes), [], False

    async def refresh(self, customer_id):
        from src.live.stores import StoreDown
        if self.down:
            raise StoreDown("The shop did not answer")
        await super().refresh(customer_id)

    async def send_code(self, order_id, code):
        self.codes[order_id] = code
        o = self._orders.get(order_id)
        return o and o["customer_id"]

    async def pay(self, args, key):
        await asyncio.sleep(0.01)
        self.paid.append(key)
        return self.outcomes.pop(0) if self.outcomes else Outcome.succeeded({})


class Parts(FakeParts):
    def mind(self, choice, rules, tools=None):
        names = [t["function"]["name"] for t in tools or []]

        async def brain(view):
            said = next(m.text for m in reversed(view.history) if m.role == "caller")
            facts = {f.field for f in view.facts if f.source != "account"}
            if "send_code" in names and "A81" in said:
                yield Call("send_code", {"order_id": "a81"})
            elif "send_code" in names:
                yield Say("I can help with that. What is the order number? " if "Priya" not in rules else "Wrong. ")
            elif "total" not in facts:
                yield Call("get_order", {"order_id": "A81"})
            elif "refund" not in facts:
                yield Call("request_refund", {"order_id": "A81"})
            else:
                yield Say("The refund is waiting for a colleague to approve it. ")
        return brain


def shop_app(tmp_path, shop):
    return TestClient(create_app(Parts(), Options(data=tmp_path, link_key=KEY, retry_s=(0.02, 0.02)), shop), base_url=HOME)


def say(ws, text):
    ws.send_json({"type": "caller.typed", "text": text})


def test_a_stranger_sees_and_hears_nothing_about_orders(tmp_path):
    with shop_app(tmp_path, Real()) as c:
        assert c.get("/api/setup").json()["orders"] == [] and "Priya" not in c.get("/api/studio").text
        with call(c) as ws:
            ws.send_json({"type": "call.start"})
            until(ws, "agent.done")
            say(ws, "My name is Priya, what did I order?")
            seen = []
            until(ws, "agent.done", seen)
            assert not [e for e in seen if e["type"].startswith("tool")]


def test_a_signed_link_opens_the_callers_own_orders(tmp_path):
    with shop_app(tmp_path, Real()) as c:
        who = Links(KEY).sign("C4521")
        assert [o["order_id"] for o in c.get("/api/setup", headers={"x-who": who}).json()["orders"]] == ["A81", "B207", "E14"]
        assert c.get("/api/setup", headers={"x-who": who + "0"}).json()["orders"] == []
        with call(c) as ws:
            ws.send_json({"type": "call.start", "who": who})
            until(ws, "agent.done")
            say(ws, "I want a refund for A81.")
            assert until(ws, "approval.requested")["args"] == {"order_id": "A81", "amount": "149.99"}


def test_a_code_that_the_shop_sent_opens_them_too(tmp_path):
    shop = Real()
    with shop_app(tmp_path, shop) as c, call(c) as ws:
        ws.send_json({"type": "call.start"})
        until(ws, "agent.done")
        say(ws, "It is about order A81.")
        seen = []
        until(ws, "agent.done", seen)
        assert any("a code is on its way" in e.get("text", "") for e in seen) and len(shop.codes["A81"]) == 6
        say(ws, "000000" if shop.codes["A81"] != "000000" else "111111")
        assert "not right" in until(ws, "agent.audio")["text"]
        until(ws, "agent.done")
        say(ws, " ".join(shop.codes["A81"]))
        assert "Priya" in until(ws, "agent.audio")["text"]
        until(ws, "agent.done")
        say(ws, "I want a refund for A81.")
        assert until(ws, "approval.requested")["args"]["order_id"] == "A81"


def test_an_order_that_does_not_exist_gets_the_same_answer(tmp_path):
    def answers(shop, folder):
        with shop_app(folder, shop) as c, call(c) as ws:
            ws.send_json({"type": "call.start"})
            until(ws, "agent.done")
            heard = []
            for _ in range(4):
                say(ws, "It is about order A81.")
                heard.append(until(ws, "agent.audio")["text"])
                until(ws, "agent.done")
            return heard
    without = Real()
    del without._orders["A81"]
    without._fill = lambda: None
    (tmp_path / "a").mkdir(), (tmp_path / "b").mkdir()
    there, not_there = answers(Real(), tmp_path / "a"), answers(without, tmp_path / "b")
    assert there == not_there and "No more codes" in there[3]


def decide(tmp_path, shop, yes=True):
    """One refund, asked for and decided. Returns the states that the caller was told about."""
    with shop_app(tmp_path, shop) as c, call(c) as ws, c.websocket_connect(LINE + "/ws/staff", headers={"origin": HOME}) as staff:
        ws.send_json({"type": "call.start", "who": Links(KEY).sign("C4521")})
        until(ws, "agent.done")
        say(ws, "I want a refund for A81.")
        action = until(ws, "approval.requested")["action_id"]
        until(ws, "agent.done")
        for _ in range(2):
            staff.send_json({"type": "approval.decide", "action_id": action, "approve": yes})
        states = [until(ws, "action.state")["state"]]
        while states[-1] == "unknown":
            states.append(until(ws, "action.state")["state"])
        return states


def test_two_clicks_pay_once(tmp_path):
    shop = Real()
    assert decide(tmp_path, shop) == ["succeeded"] and len(shop.paid) == 1


def test_silence_is_asked_again_with_the_same_key(tmp_path):
    shop = Real([Outcome(State.UNKNOWN, {}), Outcome(State.UNKNOWN, {}), Outcome.succeeded({})])
    assert decide(tmp_path, shop) == ["unknown", "succeeded"] and len(shop.paid) == 3 and len(set(shop.paid)) == 1


def test_if_the_shop_is_out_of_reach_nothing_is_decided(tmp_path):
    shop = Real()
    with shop_app(tmp_path, shop) as c, call(c) as ws, c.websocket_connect(LINE + "/ws/staff", headers={"origin": HOME}) as staff:
        ws.send_json({"type": "call.start", "who": Links(KEY).sign("C4521")})
        until(ws, "agent.done")
        say(ws, "I want a refund for A81.")
        action = until(ws, "approval.requested")["action_id"]
        shop.down = True
        staff.send_json({"type": "approval.decide", "action_id": action, "approve": True})
        desk = staff.receive_json()
        while not desk["trouble"]:
            desk = staff.receive_json()
        assert "Nothing was paid" in desk["trouble"] and desk["waiting"] and not shop.paid


def test_a_real_shop_needs_a_way_to_know_its_callers(tmp_path):
    from src.live.stores import FileStore
    with pytest.raises(ValueError, match="LIVE_LINK_KEY"):
        Options(data=tmp_path).check(FileStore(tmp_path))


@pytest.mark.parametrize("codes,line", [(True, "I need its order number"), (False, "open this call from your account")])
def test_a_stranger_is_told_what_to_do_next(tmp_path, codes, line):
    """Whatever the model makes of it: nothing about an order, and the next step."""
    class Talker(Parts):
        def mind(self, choice, rules, tools=None):
            async def brain(view):
                yield Say("Your steel bottle arrives on 9 January. ")
            return brain
    shop = Real()
    shop.sends_codes = codes
    with TestClient(create_app(Talker(), Options(data=tmp_path, link_key=KEY), shop), base_url=HOME) as c, call(c) as ws:
        ws.send_json({"type": "call.start"})
        until(ws, "agent.done")
        say(ws, "Where is my bottle?")
        seen = []
        until(ws, "agent.done", seen)
        heard = " ".join(e["text"] for e in seen if e["type"] == "agent.audio")
        assert line in heard and "January" not in heard
