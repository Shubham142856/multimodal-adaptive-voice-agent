"""The web server: the call page, the studio, and one socket for each.

It is separate from src/api on purpose and shares no route with it.

Who may connect:
* Only pages that this server delivered itself. A browser lets every website open
  a socket to 127.0.0.1, so the Origin header is checked; and the Host header, so
  that a foreign name pointing at this computer does not help either.
* The studio is open on this computer. As soon as the server listens on the
  network it needs LIVE_STAFF_KEY, and refuses to start without one.
"""

from __future__ import annotations

import hmac
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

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
from .receipt import LARGEST, Receipts, clean_jpeg, show
from .record import Shelf
from .identity import Links
from .shop import Shop, Store
from .stores import StoreDown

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
    retry_s: tuple[float, ...] = (5, 30, 120, 600)          # when to ask again about a payment that got no answer

    def check(self, shop: Store | None = None) -> None:
        Links(self.link_key)
        if shop and not shop.sample and not self.link_key and not shop.sends_codes:
            raise ValueError("A connected shop needs LIVE_LINK_KEY, or nobody can prove whose orders they ask about.")
        if self.host not in HERE and len(self.staff_key) < 12:
            raise ValueError("Listening on the network needs LIVE_STAFF_KEY with at least 12 characters, "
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
        yield
        app.state.desk.close()
        ledger.close()
        app.state.desk.numbers.close()
        app.state.desk.receipts.close()

    app = FastAPI(title="Mava live", lifespan=life, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "[::1]", *options.names])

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

    def count(days: int, assistant: str, invented: bool, how: str) -> Any:
        desk = app.state.desk
        if invented:
            source, state = example([a for a in team.all()]), example_state
        else:
            source, state = desk.numbers, desk.state_of
        return getattr(source, how)(days=days, assistant=assistant, state_of=state)

    @app.get("/api/numbers", dependencies=only)
    async def numbers(days: int = Query(30, ge=1, le=DAYS), assistant: str = "", example: bool = False) -> dict[str, Any]:
        return {**count(days, assistant, example, "report"), "example": example}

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
                known, default = parts.setup(), parts.setup()["defaults"]
                chosen = team.get(first.get("assistant"))
                wish = {**chosen, "speaks": parts.speaks_for(chosen)} if chosen else first
                choice = {k: wish.get(k) if any(o["id"] == wish.get(k) and o["ready"] for o in known[k]) else default[k]
                          for k in ("hears", "thinks", "speaks")}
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
        import asyncio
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
