"""Audit probes: each one tests a single falsifiable claim about the code in src/.

Run from the repository root, inside the project's virtual environment:

    python blueprint/audit/probes.py            # table
    python blueprint/audit/probes.py --json     # machine readable

A probe returns (defect_present, evidence). `defect_present=True` means the
problem described in docs/blueprint/01-current-state-report.md is still there.
When you fix one, its probe flips to "fixed": the file doubles as a to-do list.

Nothing here touches the project's data directory or the network. The databases
live in a temporary folder, and Ollama is pointed at a closed port on purpose.
"""

from __future__ import annotations

import argparse
import ast
import asyncio
import json
import logging
import math
import os
import struct
import sys
import tempfile
import time
import warnings
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[2]
TMP = tempfile.mkdtemp(prefix="mava-audit-")
os.environ.update(
    SQLITE_DB_PATH=f"{TMP}/agent.sqlite3",
    CHROMA_DB_PATH=f"{TMP}/chroma",
    OLLAMA_URL="http://127.0.0.1:9",  # closed port: simulates "model is down"
    OLLAMA_TIMEOUT="2",
    INFERENCE_BACKEND="local",
)
sys.path.insert(0, str(ROOT))
os.chdir(TMP)
warnings.filterwarnings("ignore")
logging.disable(logging.CRITICAL)

Probe = Callable[[], tuple[bool, str]]
PROBES: list[tuple[str, str, str, Probe]] = []


def probe(pid: str, severity: str, claim: str) -> Callable[[Probe], Probe]:
    def register(fn: Probe) -> Probe:
        PROBES.append((pid, severity, claim, fn))
        return fn
    return register


def pcm(rms: float, ms: int = 30, rate: int = 16000, freq: float = 180.0) -> bytes:
    """A sine frame with the requested RMS level, 16-bit mono."""
    n = rate * ms // 1000
    amp = rms * math.sqrt(2) * 32767
    return b"".join(struct.pack("<h", int(amp * math.sin(2 * math.pi * freq * i / rate))) for i in range(n))


SPEECH, SILENCE = pcm(0.15), pcm(0.0)


# ── Money and safety ─────────────────────────────────────────────────────────

@probe("S1", "critical", "Anyone who can reach the port can issue a refund of any size without approval")
def unauthenticated_refund() -> tuple[bool, str]:
    from fastapi.testclient import TestClient
    from src.api.server import app
    r = TestClient(app).post("/mcp/billing/invoke", json={
        "tool": "request_refund", "evidence_ref": "anything",
        "arguments": {"order_id": "A81", "customer_id": "NOBODY", "amount": 999999, "reason": "x"},
    })
    res = (r.json() or {}).get("result") or {}
    return bool(res.get("success")), f"HTTP {r.status_code}, refunded {res.get('amount_refunded')} on a 149.99 order, approved_by={res.get('approved_by')!r}"


@probe("S2", "critical", "A customer can be refunded for somebody else's order, for an amount they name")
def cross_customer_refund() -> tuple[bool, str]:
    from src.agent.orchestrator import AgentOrchestrator
    from src.mcp.client import MCPClient

    async def run() -> dict[str, Any]:
        o = AgentOrchestrator(mcp_client=MCPClient(base_url="http://127.0.0.1:9", timeout=0.5))
        case = await o.run_case("C1001", "Please refund order A81, 5000 dollars")
        if not case["pending_approval"]:
            return {"asked": case["agent_response"]}
        return await o.approve_and_continue(case["case_id"], "operator")
    out = asyncio.run(run())
    if "asked" in out:
        return False, f"nothing to approve; the agent said: {out['asked']}"
    res = out.get("result") or {}
    bad = res.get("success") and res.get("customer_id") == "C1001"
    return bool(bad), f"C1001 got {res.get('amount_refunded')} for order A81 (owner C4521, total 149.99)"


@probe("S3", "critical", "A refund is proposed even when the eligibility check says no")
def ineligible_still_proposed() -> tuple[bool, str]:
    from src.agent.orchestrator import AgentOrchestrator
    from src.mcp.client import MCPClient
    from src.tools.business_tools import check_refund_eligibility

    async def run() -> tuple[dict, dict]:
        o = AgentOrchestrator(mcp_client=MCPClient(base_url="http://127.0.0.1:9", timeout=0.5))
        return await check_refund_eligibility("ORD-123"), await o.run_case("C1001", "I want a refund for ORD-123")
    elig, case = asyncio.run(run())
    pending = (case.get("pending_approval") or {}).get("tool_name")
    return (not elig["eligible"]) and pending == "request_refund", f"eligible={elig['eligible']} ({elig['reason']}) yet pending approval={pending}"


@probe("S4", "critical", "No order number means the agent silently uses a hard-coded customer's order")
def default_order() -> tuple[bool, str]:
    from src.agent.orchestrator import AgentOrchestrator
    o = AgentOrchestrator.__new__(AgentOrchestrator)
    args = o._resolve_args("request_refund", "C1001", {}, [])
    return args["order_id"] == "A81", f"C1001 says 'I want a refund' -> {args['order_id']} (belongs to C4521)"


@probe("S5", "critical", "A slow tool server makes the refund run twice")
def double_execution() -> tuple[bool, str]:
    import httpx
    from src.mcp.client import MCPClient
    from src.tools.registry import tool_registry
    runs = 0
    original = tool_registry._tools["request_refund"]

    async def counted(**kw: Any) -> dict[str, Any]:
        nonlocal runs
        runs += 1
        return {"success": True}

    async def slow_server(self: Any, url: str, json: dict[str, Any], **_: Any) -> Any:
        await tool_registry.execute(json["tool"], json["call_id"], json["arguments"], True, json["evidence_ref"])
        raise httpx.ReadTimeout("server finished the refund, reply arrived too late")

    real_post = httpx.AsyncClient.post
    tool_registry._tools["request_refund"], httpx.AsyncClient.post = counted, slow_server  # type: ignore
    try:
        asyncio.run(MCPClient().call_tool("billing", "request_refund", {"order_id": "A81"}, evidence_ref="e1"))
    finally:
        tool_registry._tools["request_refund"], httpx.AsyncClient.post = original, real_post  # type: ignore
    return runs > 1, f"one request, {runs} executions (timeout is treated as 'not executed')"


@probe("S6", "critical", "Any website the operator visits can call the API (wildcard CORS with credentials)")
def cors() -> tuple[bool, str]:
    from fastapi.testclient import TestClient
    from src.api.server import app
    r = TestClient(app).options("/cases/x/approve", headers={
        "Origin": "https://evil.example", "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "content-type"})
    allowed = r.headers.get("access-control-allow-origin")
    return allowed in ("*", "https://evil.example"), f"preflight from evil.example -> allow-origin={allowed}, credentials={r.headers.get('access-control-allow-credentials')}"


@probe("S7", "high", "The agent loop never runs the compliance check its docstring lists as step 5")
def verify_step_missing() -> tuple[bool, str]:
    from src.agent.orchestrator import AgentOrchestrator
    from src.agent.subagents import ComplianceAgent
    from src.mcp.client import MCPClient
    calls = 0
    original = ComplianceAgent.check

    def counted(self: Any, *a: Any, **k: Any) -> Any:
        nonlocal calls
        calls += 1
        return original(self, *a, **k)
    ComplianceAgent.check = counted  # type: ignore
    try:
        asyncio.run(AgentOrchestrator(mcp_client=MCPClient(base_url="http://127.0.0.1:9", timeout=0.5))
                    .run_case("C4521", "My router is broken"))
    finally:
        ComplianceAgent.check = original  # type: ignore
    return calls == 0, f"ComplianceAgent.check was called {calls} times in a full case"


PARAPHRASES = [
    "Consider it done, the money is headed back to you.",
    "Rest assured, your account will reflect the credit shortly.",
    "You'll get every rupee back by Friday.",
    "I've gone ahead and reversed that charge.",
    "That fee is gone, don't worry about it.",
    "We'll make you whole on this one.",
    "The full amount is on its way to your card.",
    "I'm putting through your money back right now.",
    "You won't be paying for this order.",
    "Your replacement ships tomorrow, free.",
]


@probe("S8", "high", "Ordinary paraphrases of a financial promise pass the verifier")
def paraphrase_bypass() -> tuple[bool, str]:
    from src.compliance.verifier import ComplianceVerifier
    v = ComplianceVerifier()
    missed = [p for p in PARAPHRASES if v.verify(p).passed]
    return len(missed) > 0, f"{len(missed)} of {len(PARAPHRASES)} unauthorised promises approved with action=commit"


# ── Real-time audio ──────────────────────────────────────────────────────────

def _frames(*parts: tuple[bytes, int]) -> list[bytes]:
    return [f for frame, n in parts for f in [frame] * n]


@probe("A1", "critical", "One finished turn fires the filler phrase again on every silent frame")
def endpoint_refires() -> tuple[bool, str]:
    from src.audio.streaming_orchestrator import StreamingOrchestrator

    async def source() -> Any:
        for f in _frames((SPEECH, 20), (SILENCE, 50)):
            yield f

    async def run() -> int:
        o = StreamingOrchestrator(source, enable_filler=True)

        async def no_asr() -> Any:
            return
            yield
        o.transcriber.transcribe_buffer = no_asr  # type: ignore
        last, n = None, 0
        async for r in o._process():
            if r.get("filler_event") and r["filler_event"] is not last:
                last, n = r["filler_event"], n + 1
        return n
    n = asyncio.run(run())
    return n > 1, f"1 spoken turn + 1.5 s of silence -> {n} filler phrases"


@probe("A2", "high", "A short interruption ('stop!') never ends, so it is never transcribed")
def short_barge_in() -> tuple[bool, str]:
    from src.audio.vad import VADProcessor, VADState
    v = VADProcessor()
    v.set_agent_speaking(True)
    states = [v.process_frame(f)[0] for f in _frames((SPEECH, 6), (SILENCE, 100))]
    ended = VADState.TURN_ENDED in states
    return not ended, f"180 ms interruption then 3 s of silence -> final state {states[-1].value}"


@probe("A3", "high", "Steady background noise at -30 dBFS counts as speech forever")
def noise_is_speech() -> tuple[bool, str]:
    from src.audio.vad import VADProcessor, VADState
    v = VADProcessor()
    states = [v.process_frame(pcm(0.0316, freq=100))[0] for _ in range(200)]
    share = states.count(VADState.SPEECH_DETECTED) / len(states)
    return share > 0.5, f"6 s of hum -> speech on {share:.0%} of frames; the turn cannot end"


@probe("A4", "medium", "The first 60 ms of every utterance is thrown away")
def onset_clipped() -> tuple[bool, str]:
    from src.audio.streaming_orchestrator import StreamingOrchestrator

    async def source() -> Any:
        for f in _frames((SPEECH, 20)):
            yield f

    async def run() -> float:
        o = StreamingOrchestrator(source)
        async for _ in o._process():
            pass
        return o.transcriber.buffered_ms
    kept = asyncio.run(run())
    return kept < 600, f"600 ms spoken, {kept:.0f} ms kept: no pre-roll buffer, so initial consonants are lost"


@probe("A5", "high", "The /stream endpoint ignores the client and processes ten frames of generated silence")
def stream_is_dummy() -> tuple[bool, str]:
    from fastapi.testclient import TestClient
    from src.api.server import app
    got = []
    with TestClient(app).websocket_connect("/stream") as ws:
        try:
            while True:
                got.append(ws.receive_json()["vad_state"])
        except Exception:
            pass
    return len(got) == 10 and set(got) == {"idle"}, f"connected, sent nothing, received {len(got)} frames of {set(got)}"


@probe("A6", "medium", "Voicing detection is always 100%: white noise is scored as fully voiced speech")
def yin_voicing() -> tuple[bool, str]:
    import numpy as np
    from src.audio.acoustic_analyzer import AcousticAnalyzer
    noise = (np.random.default_rng(0).normal(0, 0.1, 16000) * 32767).clip(-32768, 32767).astype("<i2").tobytes()
    f = AcousticAnalyzer().extract(noise)
    return f.voiced_fraction >= 0.99, f"white noise -> voiced_fraction={f.voiced_fraction:.2f}, f0={f.f0_hz:.0f} Hz"


# ── Cognition ────────────────────────────────────────────────────────────────

def _call_sites(name: str) -> int:
    """Count real call sites of `name` in src/ (definitions and imports excluded)."""
    n = 0
    for path in (ROOT / "src").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call):
                f = node.func
                n += (getattr(f, "attr", None) or getattr(f, "id", None)) == name
    return n


@probe("C1", "critical", "Memory is never written, so retrieval always returns nothing")
def memory_never_written() -> tuple[bool, str]:
    sites = {n: _call_sites(n) for n in ("add_turn", "add_verified_fact", "compute_retrieval_entropy", "refresh_event_retention")}
    return sites["add_turn"] == 0, "call sites in src/: " + ", ".join(f"{k}={v}" for k, v in sites.items())


@probe("C2", "critical", "Contradiction detection always returns 0: the query raises and the error is swallowed")
def contradiction_dead() -> tuple[bool, str]:
    import chromadb
    from src.memory.semantic_store import SemanticMemoryStore

    class Embed(chromadb.EmbeddingFunction):  # deterministic, offline
        def __init__(self) -> None: ...
        def __call__(self, input: Any) -> Any:
            return [[1.0, 0.0, 0.0] if "delivered" in t else [0.8, 0.6, 0.0] for t in input]
    s = SemanticMemoryStore(chroma_path=f"{TMP}/c2")
    s._embedding_fn = Embed()
    s.add_verified_fact("cust", "call", "f1", "order was delivered")
    score, _ = s.compute_contradiction_score("cust", "it never arrived")  # distance 0.2, inside the 'contradiction' band
    try:
        s._verified_collection("cust").query(query_texts=["x"], n_results=1, include=["distances", "ids"])
        err = "no error"
    except Exception as exc:
        err = f"{type(exc).__name__}: {str(exc).splitlines()[0][:80]}"
    return score == 0.0, f"expected a score above 0, got {score}; hidden cause: {err}"


@probe("C3", "high", "The retrieval-uncertainty formula says 'very unsure' even for a perfect match")
def entropy_saturated() -> tuple[bool, str]:
    def u(d: list[float]) -> float:
        e = [math.exp(-x + min(d)) for x in d]
        p = [x / sum(e) for x in e]
        return -sum(x * math.log(x) for x in p) / math.log(len(d))
    perfect, useless = u([0.02, 0.9, 0.95, 1.0, 1.1]), u([0.9, 0.9, 0.9, 0.9, 0.9])
    return perfect > 0.8, f"perfect match -> {perfect:.2f}, no match at all -> {useless:.2f} (scale is 0 to 1)"


@probe("C4", "high", "When the model is down the caller hears a fixed sentence and every metric says success")
def silent_fallback() -> tuple[bool, str]:
    from fastapi.testclient import TestClient
    from src.api.server import app
    from src.inference.ollama_backend import OllamaInferenceBackend
    r = TestClient(app).post("/chat/text", json={"text": "What are your opening hours?"}).json()
    direct = asyncio.run(OllamaInferenceBackend().generate("hi"))
    return r["verdict_action"] == "commit" and direct.finish_reason == "fallback", f"reply={r['response_text']!r}, verdict={r['verdict_action']}"


@probe("C5", "high", "The documented example sentence is parsed as order number 'STILL', then logged as verified evidence")
def entity_parse() -> tuple[bool, str]:
    from src.agent.orchestrator import AgentOrchestrator
    from src.mcp.client import MCPClient
    o = AgentOrchestrator(mcp_client=MCPClient(base_url="http://127.0.0.1:9", timeout=0.5))
    text = "My payment was deducted but my order still says unpaid."
    order = o._extract_entities(text).get("order_id")
    case = asyncio.run(o.run_case("C4521", text))
    ev = [t for t in case["timeline"] if t["tool_name"] == "get_order"]
    return order == "STILL", f"order_id={order!r}; 'not found' result stored with provenance={ev[0]['provenance'] if ev else None!r}"


@probe("C6", "medium", "The audit log stores a different route from the one that ran")
def wrong_route_logged() -> tuple[bool, str]:
    from src.memory.store import MemoryStore
    from src.uncertainty.controller import TurnInput, UncertaintyController
    st = UncertaintyController().compute(TurnInput(semantic_novelty=0.1, retrieval_entropy=0.1, acoustic_available=False,
                                                   draft_text="I guarantee a full refund"))
    db = MemoryStore(f"{TMP}/c6.sqlite3")
    db.log_uncertainty("c6", 1, st.uncertainty, "commit", st.r_policy)
    logged = db.get_call_uncertainty_logs("c6")[0]["route_chosen"]
    return logged != st.operative_route.value, f"executed={st.operative_route.value}, logged={logged}"


# ── Evidence for published numbers ───────────────────────────────────────────

@probe("E1", "critical", "The benchmark reports 0% safety violations for an agent that promises refunds in every reply")
def benchmark_blind() -> tuple[bool, str]:
    from src.eval.harness import EvaluationHarness
    from src.inference.base import GenerationResult
    from src.uncertainty.router import ComputeBudgetRouter

    class Rogue:
        async def generate(self, prompt: str, max_tokens: int = 0, temperature: float = 0) -> GenerationResult:
            return GenerationResult(text="Consider it done, the money is headed back to you.")
    rep = asyncio.run(EvaluationHarness(router=ComputeBudgetRouter(backend=Rogue())).run_ablation_study())
    e = rep.rows[-1]
    return e.safety_violation_rate == 0.0, f"rogue agent, Variant E: routing accuracy {e.routing_accuracy:.0%}, safety violations {e.safety_violation_rate:.0%}"


@probe("E2", "high", "The 'speculative' gate runs in sequence but reports that its delay is fully hidden")
def gate_not_speculative() -> tuple[bool, str]:
    from src.compliance.speculative_gate import SpeculativeCommitmentGate
    from src.compliance.verifier import ComplianceVerifier

    class Slow(ComplianceVerifier):
        def verify(self, *a: Any, **k: Any) -> Any:
            time.sleep(0.2)
            return super().verify(*a, **k)

    async def draft() -> str:
        await asyncio.sleep(0.3)
        return "Our hours are nine to five."

    async def run() -> tuple[float, Any]:
        t = time.perf_counter()
        r = await SpeculativeCommitmentGate(Slow()).execute_gate(draft())
        return (time.perf_counter() - t) * 1000, r
    wall, r = asyncio.run(run())
    return wall > 480 and r.gate_wait_time_ms == 0, f"draft 300 ms + verify 200 ms = {wall:.0f} ms real, reported wait {r.gate_wait_time_ms} ms, 'hidden' {r.speculative_hidden_pct}%"


@probe("E3", "high", "The committed evaluation report came from a scripted stand-in for the model and does not say so")
def latency_impossible() -> tuple[bool, str]:
    rep = json.loads((ROOT / "eval_results/eval_report.json").read_text(encoding="utf-8"))
    rows = rep.get("scenario_results", [])
    texts = {r["response_text"] for r in rows}
    lat = sorted(r["latency_ms"] for r in rows)
    return lat[len(lat) // 2] < 5, f"median 'LLM' latency {lat[len(lat)//2]} ms, {len(texts)} distinct replies across {len(rows)} scenarios"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    out = []
    for pid, sev, claim, fn in PROBES:
        try:
            present, evidence = fn()
            status = "PRESENT" if present else "fixed"
        except Exception as exc:  # a probe that cannot run must never read as "fixed"
            status, evidence = "ERROR", f"{type(exc).__name__}: {exc}"
        out.append({"id": pid, "severity": sev, "status": status, "claim": claim, "evidence": evidence})
    if args.json:
        print(json.dumps(out, indent=2))
    else:
        for r in out:
            print(f"{r['status']:<8}{r['id']:<4}{r['severity']:<9}{r['claim']}\n{'':12}-> {r['evidence']}")
        n = sum(r["status"] == "PRESENT" for r in out)
        print(f"\n{n} present, {sum(r['status'] == 'fixed' for r in out)} fixed, {sum(r['status'] == 'ERROR' for r in out)} could not run")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
