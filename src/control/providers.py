"""Speech and language services behind one rule: a failure is an error, never a sentence.

The moment a failed call returns plausible text, every layer above it treats
that text as an answer. So the chain below either streams a provider's real
words or raises. What to tell the caller is decided in one place, the session.

A second provider may take over only before the first token has been used. Half
a sentence from one model and half from another is worse than an honest pause.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any, AsyncIterator, Callable

Stream = Callable[[Any], AsyncIterator[Any]]


class ProviderError(Exception):
    """kind: timeout | unavailable | rate_limited | bad_response"""

    def __init__(self, kind: str, provider: str, detail: str = "") -> None:
        super().__init__(f"{provider}: {kind} {detail}".strip())
        self.kind, self.provider = kind, provider


class AllProvidersFailed(Exception):
    def __init__(self, attempts: list[tuple[str, str]]) -> None:
        super().__init__("; ".join(f"{n}: {why}" for n, why in attempts))
        self.attempts = attempts


class CircuitBreaker:
    """Stops asking a service that keeps failing, then lets one request test it."""

    def __init__(self, fail_limit: int = 3, reset_s: float = 30, clock: Callable[[], float] = time.monotonic) -> None:
        self._limit, self._reset, self._clock = fail_limit, reset_s, clock
        self._fails, self._opened_at, self._trial = 0, None, False

    def allow(self) -> bool:
        if self._opened_at is None:
            return True
        if self._trial or self._clock() - self._opened_at < self._reset:
            return False
        self._trial = True
        return True

    def success(self) -> None:
        self._fails, self._opened_at, self._trial = 0, None, False

    def failure(self) -> None:
        self._fails += 1
        if self._trial or self._fails >= self._limit:
            self._opened_at = self._clock()
        self._trial = False

    def undecided(self) -> None:
        """The request was called off before it could prove anything."""
        self._trial = False


class _Attempt:
    def __init__(self, name: str, stream: Stream, prompt: Any, now: float) -> None:
        self.name, self.started = name, now
        self.gen = stream(prompt)
        self.first = asyncio.ensure_future(self.gen.__anext__())

    async def stop(self) -> None:
        self.first.cancel()
        await asyncio.gather(self.first, return_exceptions=True)
        await self.gen.aclose()


class FallbackChain:
    def __init__(self, providers: list[tuple[str, Stream]], first_token_s: float = 2.5, stall_s: float = 4.0,
                 hedge_after_s: float | None = None, fail_limit: int = 3, reset_s: float = 30) -> None:
        self._providers = providers
        self._first, self._stall, self._hedge = first_token_s, stall_s, hedge_after_s
        self._breakers = {n: CircuitBreaker(fail_limit, reset_s) for n, _ in providers}
        self.last_used: str | None = None

    async def stream(self, prompt: Any) -> AsyncIterator[Any]:
        winner, token = await self._race(prompt)
        breaker = self._breakers[winner.name]
        self.last_used = winner.name
        try:
            while True:
                yield token
                try:
                    token = await asyncio.wait_for(winner.gen.__anext__(), self._stall)
                except StopAsyncIteration:
                    breaker.success()
                    return
                except asyncio.TimeoutError:
                    breaker.failure()
                    raise ProviderError("timeout", winner.name, "stream went quiet") from None
                except ProviderError:
                    breaker.failure()
                    raise
                except Exception as e:
                    breaker.failure()
                    raise ProviderError("unavailable", winner.name, repr(e)) from e
        finally:
            breaker.undecided()
            await winner.gen.aclose()

    async def _race(self, prompt: Any) -> tuple[_Attempt, Any]:
        """First provider to produce a token wins; the others are stopped."""
        now = asyncio.get_running_loop().time
        waiting, running, attempts = list(self._providers), [], []

        def start_next() -> bool:
            while waiting:
                name, stream = waiting.pop(0)
                if self._breakers[name].allow():
                    running.append(_Attempt(name, stream, prompt, now()))
                    return True
                attempts.append((name, "skipped, circuit open"))
            return False

        def lost(a: _Attempt, why: str) -> None:
            running.remove(a)
            attempts.append((a.name, why))
            self._breakers[a.name].failure()

        try:
            while True:
                if not running and not start_next():
                    raise AllProvidersFailed(attempts)
                wake = [a.started + self._first for a in running]
                if self._hedge is not None and waiting and len(running) == 1:
                    wake.append(running[0].started + self._hedge)
                await asyncio.wait([a.first for a in running], timeout=max(0.0, min(wake) - now()),
                                   return_when=asyncio.FIRST_COMPLETED)
                for a in list(running):
                    if a.first.done():
                        try:
                            token = a.first.result()
                        except StopAsyncIteration:
                            lost(a, "bad_response: empty")
                        except Exception as e:
                            lost(a, str(e) or repr(e))
                        else:
                            running.remove(a)
                            return a, token
                    elif now() - a.started >= self._first:
                        lost(a, "timeout: no first token")
                        await a.stop()
                if (self._hedge is not None and waiting and len(running) == 1
                        and now() - running[0].started >= self._hedge):
                    start_next()
        finally:
            for a in running:
                self._breakers[a.name].undecided()
                await a.stop()
