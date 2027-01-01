"""The web server: the call page, the staff page, and one socket for each.

It is separate from src/api on purpose and shares no route with it.

Who may connect:
* Only pages that this server delivered itself. A browser lets every website open
  a socket to 127.0.0.1, so the Origin header is checked; and the Host header, so
  that a foreign name pointing at this computer does not help either.
* The staff page is open on this computer. As soon as the server listens on the
  network it needs LIVE_STAFF_KEY, and refuses to start without one.
"""

from __future__ import annotations

import hmac
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from fastapi import FastAPI, Request, WebSocket
from fastapi.responses import FileResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.websockets import WebSocketDisconnect

from src.control import protocol

from .call import Desk, LiveCall, busy
from .shop import CUSTOMERS, Shop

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

    def check(self) -> None:
        if self.host not in HERE and len(self.staff_key) < 12:
            raise ValueError("Listening on the network needs LIVE_STAFF_KEY with at least 12 characters, "
                             "because whoever opens the staff page can approve refunds.")


def create_app(parts: Any, options: Options = Options()) -> FastAPI:
    shop = Shop()

    @asynccontextmanager
    async def life(app: FastAPI):
        options.data.mkdir(parents=True, exist_ok=True)
        ledger = shop.ledger(str(options.data / "ledger.sqlite3"))
        app.state.desk = Desk(shop, ledger)
        if hasattr(parts, "warm_up"):
            await parts.warm_up()
        yield
        ledger.close()

    app = FastAPI(title="Mava live", lifespan=life, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "[::1]", *options.names])

    @app.middleware("http")
    async def headers(request: Request, go: Any) -> Response:
        r = await go(request)
        r.headers.update({"Content-Security-Policy": POLICY, "X-Content-Type-Options": "nosniff",
                          "Referrer-Policy": "no-referrer", "Cache-Control": "no-cache"})
        return r

    def same_site(ws: WebSocket) -> bool:
        return urlsplit(ws.headers.get("origin", "")).netloc == ws.headers.get("host")

    def is_staff(given: str | None) -> bool:
        return not options.staff_key or hmac.compare_digest((given or "").encode(), options.staff_key.encode())

    @app.get("/api/setup")
    async def setup() -> dict[str, Any]:
        return {"name": CUSTOMERS[options.customer_id], "orders": shop.orders_of(options.customer_id), **parts.setup()}

    @app.get("/staff")
    async def staff(request: Request, key: str | None = None) -> Response:
        if key is not None and options.staff_key and is_staff(key):
            r = RedirectResponse("/staff", 303)
            r.set_cookie(COOKIE, key, httponly=True, samesite="strict", secure=request.url.scheme == "https")
            return r
        if not is_staff(request.cookies.get(COOKIE)):
            return PlainTextResponse("Open this page with the staff link that the server printed when it started.", 403)
        return FileResponse(WEB / "staff.html")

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
                choice = {k: first.get(k) if any(o["id"] == first.get(k) and o["ready"] for o in known[k]) else default[k]
                          for k in ("hears", "thinks", "speaks")}
                await LiveCall(ws, desk, parts, choice, options.customer_id, options.quiet_s).run()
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
                    desk.decide(e["action_id"], e["approve"], "staff")
        except (WebSocketDisconnect, RuntimeError, KeyError):
            pass
        finally:
            job.cancel()

    app.mount("/", StaticFiles(directory=WEB, html=True))
    return app
