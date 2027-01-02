"""The web server: the call page, the studio, and one socket for each.

It is separate from src/api on purpose and shares no route with it.

Who may connect:
* Only pages that this server delivered itself. A browser lets every website open
  a socket to 127.0.0.1, so the Origin header is checked; and the Host header, so
  that a foreign name pointing at this computer does not help either.
* The studio is open on this computer. As soon as the server listens on the
  network, or has a public name, it needs LIVE_STAFF_KEY and refuses to start without one.
* The phone company, if there is one: see phone.py.
"""

from __future__ import annotations

import asyncio
import hmac
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlsplit

from fastapi import Body, Depends, FastAPI, Header, HTTPException, Query, Request, WebSocket
from fastapi.responses import FileResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.websockets import WebSocketDisconnect

from src.control import protocol

from .assistants import Assistants, MEASURED, SPEAK_HINDI, VOICES, checked
from .call import Desk, LiveCall, busy
from .numbers import DAYS, Numbers, example, example_state
from .patience import Patience
from .phone import BUSY, PhoneLine, Tickets, answer, on_the_phone, signature, start_of
from .receipt import LARGEST, Receipts, clean_jpeg, show
from .record import Shelf
from .identity import Links
from .shop import Shop, Store
from .stores import StoreDown

PROBLEMS = {"true": "Said without proof: {}", "never": "Said again: {}", "refund": "Refund: {}", "done": "Refund: {}", "told": "Left out: {}",
            "looked up": "Order: {}", "person": "Person: {}", "answers": "Something failed: {}", "language": "In the wrong language: {}"}
WEB = Path(__file__).parent / "web"
COOKIE = "mava_staff"
HERE = ("127.0.0.1", "localhost", "::1")
POLICY = ("default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; connect-src 'self' ws: wss:; "
          "object-src 'none'; base-uri 'none'; frame-ancestors 'none'")


@dataclass(frozen=True)
class Options:
    host: str = "127.0.0.1"
    port: int = 8100
    names: tuple[str, ...] = ()          # further host names under which the page is reached
    staff_key: str = ""
    customer_id: str = "C4521"
    data: Path = Path("data/live")
    lines: int = 4
    quiet_s: float = 12
    keep: int = 12                       # finished calls to keep in memory; 0 keeps none
    numbers: int = DAYS                  # days for which times and counts of calls are kept; 0 keeps none
    receipts: int = 30                   # days for which a caller's receipt and photos are kept; 0: until the server stops

    link_key: str = ""                   # shared with the shop, which signs its customers' links with it
    phone_token: str = ""                # of the phone company; without it there is no phone
    phone_url: str = ""                  # https address under which the phone company reaches this server
    retry_s: tuple[float, ...] = (5, 30, 120, 600)          # when to ask again about a payment that got no answer

    def check(self, shop: Store | None = None) -> None:
        Links(self.link_key)
        if shop and not shop.sample and not self.link_key and not shop.sends_codes:
            raise ValueError("A connected shop needs LIVE_LINK_KEY, or nobody can prove whose orders they ask about.")
        if self.phone_token and not self.phone_url:
            raise ValueError("Phone calls need LIVE_PHONE_URL, the address under which the phone company reaches this server.")
        if self.phone_token and (urlsplit(self.phone_url).scheme != "https" or not urlsplit(self.phone_url).hostname):
            raise ValueError("LIVE_PHONE_URL has to begin with https://, because calls travel over it.")
        if (self.host not in HERE or self.names or self.phone_token) and len(self.staff_key) < 12:
            raise ValueError("Being reached from the network needs LIVE_STAFF_KEY with at least 12 characters, "
                             "because whoever opens the studio can approve refunds.")


def create_app(parts: Any, options: Options = Options(), shop: Store | None = None) -> FastAPI:
    shop, team, links = shop or Shop(), Assistants(options.data / "assistants.json"), Links(options.link_key)
    sample = options.customer_id if shop.sample else ""          # only the sample shop knows its caller in advance

    async def caller(token: Any) -> str:
        """Whose call is this? "" when it is not proven, or when the shop cannot be asked."""
        who = links.read(token) if isinstance(token, str) and token else None
        try:
            await shop.refresh(who or sample)
        except StoreDown:
            return ""
        return who or sample

    @asynccontextmanager
    async def life(app: FastAPI):
        options.data.mkdir(parents=True, exist_ok=True)
        ledger = shop.ledger(str(options.data / "ledger.sqlite3"))
        app.state.desk = Desk(shop, ledger, Shelf(options.keep), getattr(parts, "trouble", lambda: ""),
                              Numbers(options.data / "numbers.sqlite3", options.numbers), Patience(options.data / "patience.json"),
                              Receipts(options.data / "receipts.sqlite3", options.receipts), options.retry_s)
        await app.state.desk.start()
        if hasattr(parts, "warm_up"):
            await parts.warm_up()
        if options.phone_token:
            app.state.desk.later(all_ready())
        yield
        app.state.desk.close()
        ledger.close()
        app.state.desk.numbers.close()
        app.state.desk.receipts.close()

    app = FastAPI(title="Mava live", lifespan=life, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "[::1]", *options.names, *([urlsplit(options.phone_url).hostname] if options.phone_token else [])])
    tickets = Tickets()

    @app.middleware("http")
    async def headers(request: Request, go: Any) -> Response:
        r = await go(request)
        r.headers.update({"Content-Security-Policy": POLICY, "X-Content-Type-Options": "nosniff",
                          "Referrer-Policy": "no-referrer", "Cache-Control": "no-cache"})
        return r

    def same_site(ws: WebSocket | Request) -> bool:
        return urlsplit(ws.headers.get("origin", "")).netloc == ws.headers.get("host")

    def is_staff(given: str | None) -> bool:
        return not options.staff_key or hmac.compare_digest((given or "").encode(), options.staff_key.encode())

    @app.get("/api/setup")
    async def setup(to: str = "", x_who: str = Header("")) -> dict[str, Any]:
        """What a customer's page needs. It has no password, so nothing else about the assistant is in it."""
        a, who = team.get(to) or team.get("mava"), await caller(x_who)
        return {"assistant": {**{k: a[k] for k in ("id", "name", "business", "base", "col", "c")}, "v": MEASURED[a["base"]]},
                "orders": shop.orders_of(who) if a["orders"] else [], "records": options.keep > 0, "lang": a["lang"], **(now := parts.setup()),
                "typing_only": now.get("typing_only", False) if a["lang"] == "en" else not parts.hears_hindi()}

    @app.get("/api/health")
    async def health() -> dict[str, bool]:
        return {"ok": True}

    @app.post("/api/photo")
    async def photo(request: Request, x_call_key: str = Header("")) -> dict[str, Any]:
        """From the caller's page, during the call."""
        if not same_site(request):
            raise HTTPException(403, "This can only be done from the call page.")
        call = next((c for c in app.state.desk.calls.values() if c.session and hmac.compare_digest(c.key.encode(), x_call_key.encode())), None)
        if call is None:
            raise HTTPException(404, "This call has ended.")
        data = bytearray()
        async for part in request.stream():
            data += part
            if len(data) > LARGEST:
                raise HTTPException(413, "This photo is too large.")
        try:
            call.photo(clean_jpeg(bytes(data)))
        except ValueError as e:
            raise HTTPException(422, str(e))
        except OverflowError:
            raise HTTPException(429, "No more photos can be added to this call.")
        return {}

    @app.get("/api/receipts/{key}")
    async def receipt(key: str) -> dict[str, Any]:
        desk: Desk = app.state.desk
        if (kept := desk.receipts.get(key)) is None:
            raise HTTPException(404, "There is no receipt here. Receipts are deleted after a while.")
        try:
            await shop.refresh(kept["customer"])
        except StoreDown:
            pass                           # the names of the items are missing then, the states are not
        return show(kept, desk.ledger, lambda order: shop.order_for(kept["customer"], order) or {})

    @app.get("/staff")
    async def staff(request: Request, key: str | None = None) -> Response:
        if key is not None and options.staff_key and is_staff(key):
            r = RedirectResponse("/studio/", 303)
            r.set_cookie(COOKIE, key, httponly=True, samesite="strict", secure=request.url.scheme == "https")
            return r
        if not is_staff(request.cookies.get(COOKIE)):
            return PlainTextResponse("Open this page with the staff link that the server printed when it started.", 403)
        return RedirectResponse("/studio/", 303)

    # ── the studio: for the owner and colleagues ──────────────────────

    def colleague(request: Request) -> None:
        if not is_staff(request.cookies.get(COOKIE)):
            raise HTTPException(403, "Open the staff link that the server printed when it started. Then come back here.")
        if request.method != "GET" and not same_site(request):
            raise HTTPException(403, "This can only be done from the studio page.")

    only = [Depends(colleague)]

    def usable(make: Any) -> Any:
        try:
            return make()
        except ValueError as e:
            raise HTTPException(422, str(e))
        except KeyError:
            raise HTTPException(404, "This assistant is no longer there.")

    @app.get("/studio")
    async def to_studio() -> Response:
        return RedirectResponse("/studio/")                # its files are named relative to the folder

    @app.get("/studio/", dependencies=only)
    async def studio() -> Response:
        return FileResponse(WEB / "studio" / "index.html")

    @app.get("/api/studio", dependencies=only)
    async def workspace() -> dict[str, Any]:
        return {"assistants": team.all(), "voices": [{"id": i, "name": n, "speaks": s, "v": v, "hindi": i in SPEAK_HINDI} for i, n, s, _, v in VOICES],
                "customer": shop.name_of(sample) if sample else "", "orders": shop.orders_of(sample), **parts.setup()}

    @app.post("/api/assistants", dependencies=only)
    async def add(raw: dict[str, Any] = Body()) -> dict[str, Any]:
        return usable(lambda: team.add(raw))

    @app.put("/api/assistants/{id}", dependencies=only)
    async def change(id: str, raw: dict[str, Any] = Body()) -> dict[str, Any]:
        return usable(lambda: team.change(id, raw))

    @app.delete("/api/assistants/{id}", dependencies=only)
    async def remove(id: str) -> dict[str, Any]:
        usable(lambda: team.remove(id))
        return {"removed": id}

    @app.get("/api/calls", dependencies=only)
    async def calls() -> dict[str, Any]:
        shelf = app.state.desk.shelf
        return {"calls": shelf.list(), "keeps": shelf.most}

    @app.get("/api/calls/{id}", dependencies=only)
    async def recording(id: str) -> dict[str, Any]:
        if (found := app.state.desk.shelf.get(id)) is None:
            raise HTTPException(404, "This recording is no longer there.")
        return found

    @app.get("/api/photos/{id}", dependencies=only)
    async def seen(id: str) -> Response:
        if (jpeg := app.state.desk.receipts.photo(id)) is None:
            raise HTTPException(404, "This photo is no longer there.")
        return Response(jpeg, media_type="image/jpeg")

    # ── calls that became tests ───────────────────────────────────────

    def kept() -> Any:
        from src.quality.keep import HERE, Kept                    # it plays calls through this package, so it comes later
        return Kept(HERE, options.data / "kept")

    async def played(call: dict[str, Any], yours: bool) -> dict[str, Any]:
        from src.quality.keep import replay
        r = await asyncio.to_thread(lambda: asyncio.run(replay(call)))               # beside the calls that are going on
        return {"id": call["id"], "title": call["title"], "note": call.get("note", ""), "yours": yours, "passed": r["passed"], "lines": r["lines"],
                "problems": [PROBLEMS[c["check"]].format(c["detail"]) for c in r["checks"] if not c["ok"]]}

    @app.get("/api/tests", dependencies=only)
    async def tests() -> dict[str, Any]:
        """Every kept call, played again through the code as it is now. No model is asked, so it costs nothing."""
        box = kept()
        return {"tests": [await played(k, box.mine(k["id"])) for k in box.all()]}

    @app.post("/api/tests", dependencies=only)
    async def keep(raw: dict[str, Any] = Body()) -> dict[str, Any]:
        from src.quality.keep import from_log
        title, never = raw.get("title"), raw.get("never")
        if not isinstance(title, str) or not title.strip() or not isinstance(never, list) or not all(isinstance(x, str) for x in never):
            raise HTTPException(422, "A test needs a name.")
        if not isinstance(id := raw.get("call"), str) or (found := app.state.desk.shelf.get(id)) is None:
            raise HTTPException(404, "This recording is no longer there.")
        who = found["customer"]
        if not shop.sample:
            try:
                await shop.refresh(who)
            except StoreDown:
                raise HTTPException(502, "The shop can't be reached at the moment. Try again.")
        call = from_log(found["log"], who if shop.sample else "kept", title.strip()[:80], never[:20], shop=None if shop.sample else shop.copy_for(who),
                        assistant={k: v for k, v in found["assistant"].items() if k != "id"})
        box = kept()
        return await played({**call, "id": box.add(call)}, True)

    @app.delete("/api/tests/{id}", dependencies=only)
    async def drop(id: str) -> dict[str, Any]:
        try:
            kept().remove(id)
        except KeyError:
            raise HTTPException(404, "This test belongs to the program.")
        return {"removed": id}

    def count(days: int, assistant: str, invented: bool, how: str, **more: Any) -> Any:
        desk = app.state.desk
        if invented:
            source, state = example([a for a in team.all()]), example_state
        else:
            source, state = desk.numbers, desk.state_of
        return getattr(source, how)(days=days, assistant=assistant, state_of=state, **more)

    @app.get("/api/numbers", dependencies=only)
    async def numbers(days: int = Query(30, ge=1, le=DAYS), assistant: str = "", example: bool = False,
                      minutes: int = Query(5, ge=1, le=60), times: int = Query(1, ge=1, le=1000)) -> dict[str, Any]:
        return {**count(days, assistant, example, "report", minutes=minutes, times=times), "example": example}

    @app.get("/api/numbers.csv", dependencies=only)
    async def table(days: int = Query(30, ge=1, le=DAYS), assistant: str = "", example: bool = False) -> Response:
        name = "example-calls.csv" if example else "calls.csv"
        return Response(count(days, assistant, example, "table"), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @app.post("/api/hear", dependencies=only)
    async def hear(raw: dict[str, Any] = Body()) -> Response:
        """The greeting in a voice that may not be saved yet, as 24 kHz samples."""
        a = usable(lambda: checked(raw, team.get(raw.get("id")) or team.get("mava")))
        try:
            pcm = b"".join([p async for p in parts.voice(parts.speaks_for(a), a).stream(a["greet"])])
        except Exception as e:
            raise HTTPException(502, "The voice did not answer. Try again.") from e
        app.state.desk.changed()                       # the studio may have to say that another voice spoke
        return Response(pcm, media_type="application/octet-stream")

    def models(wish: dict[str, Any]) -> dict[str, str]:
        known = parts.setup()
        return {k: wish.get(k) if any(o["id"] == wish.get(k) and o["ready"] for o in known[k]) else known["defaults"][k]
                for k in ("hears", "thinks", "speaks")}

    # ── the phone ─────────────────────────────────────────────────────

    def by_phone(to: str) -> dict[str, Any]:
        return on_the_phone(team.get(to) or team.get("mava"), options.keep > 0)

    async def ready(to: str) -> None:
        """Voice the greeting before anybody waits for it. It is kept, so this happens once for each greeting."""
        a = by_phone(to)
        if hasattr(voice := parts.voice(parts.speaks_for(a), a), "prepare"):
            try:
                await voice.prepare()
            except Exception as e:
                print(f"The greeting of {a['name']} could not be voiced in advance: {e}")

    async def all_ready() -> None:
        for a in team.all():
            await ready(a["id"])

    @app.post("/phone/call")
    async def rings(request: Request, to: str = "") -> Response:
        if not options.phone_token:
            raise HTTPException(404)
        here = options.phone_url.rstrip("/") + request.url.path + (f"?{request.url.query}" if request.url.query else "")
        body = (await request.body())[:20_000].decode("utf-8", "replace")
        good = signature(options.phone_token, here, dict(parse_qsl(body, keep_blank_values=True)))
        if not hmac.compare_digest(good.encode(), request.headers.get("x-twilio-signature", "").encode()):
            raise HTTPException(403)
        app.state.desk.later(ready(to))                    # while it rings
        full = len(app.state.desk.calls) >= options.lines or parts.setup().get("cannot")
        return Response(BUSY if full else answer("wss" + options.phone_url.rstrip("/").removeprefix("https") + "/phone/line", tickets.new(to)),
                        media_type="text/xml")

    @app.websocket("/phone/line")
    async def phone(ws: WebSocket) -> None:
        if not options.phone_token:
            await ws.close(1008)
            return
        await ws.accept()
        desk: Desk = app.state.desk
        try:
            start = await start_of(ws) or {}
            to = tickets.take((start.get("customParameters") or {}).get("ticket"))
            if to is None or len(desk.calls) >= options.lines:
                await ws.close(1008)
                return
            chosen = by_phone(to)
            async with PhoneLine(ws, str(start.get("streamSid", ""))) as line:
                await LiveCall(line, desk, parts, models({**chosen, "speaks": parts.speaks_for(chosen)}), await caller(None), options.quiet_s,
                               assistant=chosen).run()
            await ws.close()
        except (WebSocketDisconnect, RuntimeError):
            pass

    @app.websocket("/ws/call")
    async def call(ws: WebSocket) -> None:
        if not same_site(ws):
            await ws.close(1008)
            return
        await ws.accept()
        desk: Desk = app.state.desk
        try:
            first = protocol.from_client(await ws.receive_text())
            if first is None or first["type"] != "call.start":
                await ws.close(1008)
            elif len(desk.calls) >= options.lines:
                await busy(ws)
                await ws.close()
            else:
                chosen = team.get(first.get("assistant"))
                choice = models({**chosen, "speaks": parts.speaks_for(chosen)} if chosen else first)
                await LiveCall(ws, desk, parts, choice, await caller(first.get("who")), options.quiet_s, assistant=chosen or team.get("mava")).run()
                await ws.close()
        except (WebSocketDisconnect, RuntimeError, KeyError):
            pass                           # the caller is gone; LiveCall has cleaned up

    @app.websocket("/ws/staff")
    async def watch(ws: WebSocket) -> None:
        if not same_site(ws) or not is_staff(ws.cookies.get(COOKIE)):
            await ws.close(1008)
            return
        await ws.accept()
        desk: Desk = app.state.desk

        async def show() -> None:
            async for now in desk.watch():
                await ws.send_json(now)
        job = asyncio.ensure_future(show())
        try:
            while True:
                e = protocol.from_client(await ws.receive_text())
                if e and e["type"] == "approval.decide":
                    desk.later(desk.decide(e["action_id"], e["approve"], "staff"))       # goes on if this page closes
        except (WebSocketDisconnect, RuntimeError, KeyError):
            pass
        finally:
            job.cancel()

    @app.websocket("/ws/watch/{id}")
    async def listen(ws: WebSocket, id: str) -> None:
        call = app.state.desk.calls.get(id)
        if not same_site(ws) or not is_staff(ws.cookies.get(COOKIE)) or call is None:
            await ws.close(1008)
            return
        await ws.accept()
        try:
            await call.watch(ws)
        except (WebSocketDisconnect, RuntimeError):
            pass

    app.mount("/", StaticFiles(directory=WEB, html=True))
    return app
