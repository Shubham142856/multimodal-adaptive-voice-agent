"""Outside services fail. The caller must hear a true sentence when they do."""

import asyncio

import pytest
from src.control.providers import AllProvidersFailed, CircuitBreaker, FallbackChain, ProviderError


class Clock:
    now = 0.0

    def __call__(self):
        return self.now


def model(name, first_s=0.0, tokens=("hi",), fail=None, fail_after=None, log=None):
    async def stream(prompt):
        try:
            await asyncio.sleep(first_s)
            if fail:
                raise fail
            for i, t in enumerate(tokens):
                if fail_after == i:
                    raise ProviderError("unavailable", name)
                yield t
        except (asyncio.CancelledError, GeneratorExit):
            if log is not None:
                log.append(f"{name} stopped")
            raise
    return name, stream


async def read(chain):
    return [t async for t in chain.stream("q")]


def test_first_healthy_provider_answers():
    chain = FallbackChain([model("a", tokens=("x", "y")), model("b")])
    assert asyncio.run(read(chain)) == ["x", "y"]
    assert chain.last_used == "a"


def test_failure_before_the_first_token_moves_on():
    chain = FallbackChain([model("a", fail=ProviderError("rate_limited", "a")), model("b", tokens=("ok",))])
    assert asyncio.run(read(chain)) == ["ok"]
    assert chain.last_used == "b"


def test_slow_first_token_moves_on():
    chain = FallbackChain([model("slow", first_s=5), model("b", tokens=("ok",))], first_token_s=0.02)
    assert asyncio.run(read(chain)) == ["ok"]


def test_failure_in_the_middle_is_not_patched_with_another_models_words():
    chain = FallbackChain([model("a", tokens=("one", "two"), fail_after=1), model("b", tokens=("other",))])

    async def run():
        got = []
        with pytest.raises(ProviderError):
            async for t in chain.stream("q"):
                got.append(t)
        return got
    assert asyncio.run(run()) == ["one"]


def test_when_everything_fails_the_error_says_so_and_no_text_is_invented():
    chain = FallbackChain([model("a", fail=ProviderError("timeout", "a")), model("b", fail=OSError("dns"))])
    with pytest.raises(AllProvidersFailed) as e:
        asyncio.run(read(chain))
    assert [x[0] for x in e.value.attempts] == ["a", "b"]


def test_hedge_starts_the_second_model_when_the_first_is_late_and_stops_the_loser():
    log = []
    chain = FallbackChain([model("a", first_s=1, log=log), model("b", first_s=0.01, tokens=("fast",), log=log)],
                          first_token_s=5, hedge_after_s=0.02)
    assert asyncio.run(read(chain)) == ["fast"]
    assert log == ["a stopped"]


def test_hedge_is_not_used_when_the_first_model_is_quick():
    started = []

    async def b(prompt):
        started.append("b")
        yield "no"
    chain = FallbackChain([model("a", tokens=("quick",)), ("b", b)], hedge_after_s=0.05)
    assert asyncio.run(read(chain)) == ["quick"]
    assert started == []


def test_breaker_opens_after_repeated_failures_and_tries_again_later():
    clock = Clock()
    b = CircuitBreaker(fail_limit=3, reset_s=30, clock=clock)
    for _ in range(3):
        assert b.allow()
        b.failure()
    assert not b.allow()
    clock.now = 31
    assert b.allow()
    assert not b.allow()          # one trial at a time
    b.success()
    assert b.allow() and b.allow()


def test_open_breaker_skips_a_dead_provider_without_waiting_for_it():
    calls = []

    async def dead(prompt):
        calls.append(1)
        raise ProviderError("unavailable", "dead")
        yield

    async def run():
        chain = FallbackChain([("dead", dead), model("b", tokens=("ok",))], fail_limit=2)
        for _ in range(5):
            assert await read(chain) == ["ok"]
    asyncio.run(run())
    assert len(calls) == 2


def test_a_stream_that_goes_quiet_is_an_error_not_an_endless_wait():
    async def stalls(prompt):
        yield "one"
        await asyncio.sleep(5)
        yield "two"

    async def run():
        async for _ in FallbackChain([("s", stalls)], stall_s=0.02).stream("q"):
            pass
    with pytest.raises(ProviderError, match="timeout"):
        asyncio.run(run())


def test_hanging_up_mid_answer_stops_the_provider():
    log = []

    async def run():
        gen = FallbackChain([model("a", tokens=("1", "2", "3"), log=log)]).stream("q")
        assert await gen.__anext__() == "1"
        await gen.aclose()
    asyncio.run(run())
    assert log == ["a stopped"]
