"""FastAPI backend server for health checks, tool calls, memory exploration, and agent case loop."""

import base64
import io
import time
import tempfile
import os
import logging

import httpx
from typing import Any, Dict, List, Optional
from fastapi import Depends, FastAPI, HTTPException, WebSocket, UploadFile, File
from pydantic import BaseModel, Field

from src.api.access import staff_only
from src.config import settings
from src.memory.store import MemoryStore
from src.memory.semantic_store import SemanticMemoryStore
from src.tools.registry import tool_registry
from src.audio.streaming_orchestrator import StreamingOrchestrator
from src.audio.acoustic_analyzer import AcousticAnalyzer
from src.uncertainty import UncertaintyController, TurnInput, ComputeBudgetRouter
from src.agent import AgentOrchestrator, CaseManager
from src.mcp.customer_server import router as customer_mcp_router
from src.mcp.ticket_server import router as ticket_mcp_router
from src.mcp.billing_server import router as billing_mcp_router
from src.mcp.knowledge_server import router as knowledge_mcp_router

from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

logger = logging.getLogger(__name__)

app = FastAPI(
    title="MAVA — Autonomous Customer Support Operations Agent API",
    version="2.0.0",
    description="Autonomous customer-support agent with case lifecycle, MCP tools, and approval gates.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.allowed_origins.split(",") if o.strip()],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount MCP server sub-routers
app.include_router(customer_mcp_router)
app.include_router(ticket_mcp_router)
app.include_router(billing_mcp_router)
app.include_router(knowledge_mcp_router)

# Initialize persistent stores and cognitive routing components
memory_store = MemoryStore(settings.sqlite_db_path)
semantic_store = SemanticMemoryStore()
uncertainty_controller = UncertaintyController()
compute_router = ComputeBudgetRouter(semantic_store=semantic_store)
acoustic_analyzer = AcousticAnalyzer()

# Agent orchestrator (Phase 3+)
agent_orchestrator = AgentOrchestrator(memory_store=memory_store)
case_manager = CaseManager(memory_store=memory_store)


class TextChatRequest(BaseModel):
    text: str
    caller_id: str = "caller_default"
    call_id: Optional[str] = None


class TextChatResponse(BaseModel):
    response_text: str
    processing_time_ms: float
    caller_id: str
    call_id: str
    route_taken: Optional[str] = None
    composite_risk: Optional[float] = None
    r_policy: Optional[float] = None
    verdict_action: Optional[str] = "none"
    clarification_needed: Optional[bool] = False
    uncertainty_u: Optional[float] = 0.0
    gate_wait_time_ms: Optional[float] = 0.0


class OrderLookupRequest(BaseModel):
    order_id: str
    caller_id: Optional[str] = "caller_default"
    call_id: Optional[str] = "call_default"


class TicketRequest(BaseModel):
    caller_id: str
    title: str
    severity: str = "medium"
    call_id: Optional[str] = "call_default"


@app.get("/")
async def root() -> Dict[str, Any]:
    """Root metadata."""
    return {
        "name": "Multimodal Adaptive Voice Support Agent",
        "version": "2.0.0",
        "status": "running",
        "mode": "fully_local",
    }


@app.get("/health")
async def health_check() -> Dict[str, Any]:
    """System health check verifying local components."""
    ollama_status = "unreachable"
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            resp = await client.get(f"{settings.ollama_url}/api/tags")
            if resp.status_code == 200:
                ollama_status = "healthy"
    except Exception:
        ollama_status = "unreachable"

    return {
        "status": "healthy",
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "components": {
            "fastapi": "healthy",
            "sqlite_memory": "healthy",
            "ollama_llm": ollama_status,
            "whisper_model": settings.whisper_model,
            "tts_voice": settings.tts_voice,
        },
    }


@app.post("/chat/text", response_model=TextChatResponse)
async def chat_text(req: TextChatRequest) -> TextChatResponse:
    """Text-based chat endpoint with cognitive uncertainty routing."""
    start_time = time.perf_counter()
    call_id = req.call_id or f"call_{int(time.time())}"

    # 1. Compute uncertainty & cognitive state
    novelty = semantic_store.compute_novelty(req.caller_id, req.text)
    contra_score, _ = semantic_store.compute_contradiction_score(req.caller_id, req.text)

    turn_inp = TurnInput(
        asr_token_confidence=1.0,
        asr_endpoint_confidence=1.0,
        semantic_novelty=novelty,
        acoustic_available=False,  # Text modality: acoustic channel absent
        acoustic_anomaly=None,
        retrieval_entropy=0.0,     # Pre-retrieval text baseline
        contradiction_score=contra_score,
        draft_text=req.text,
        caller_id=req.caller_id,
        call_id=call_id,
    )
    cog_state = uncertainty_controller.compute(turn_inp)

    # 2. Route execution via ComputeBudgetRouter
    route_res = await compute_router.route(req.text, cog_state)

    # 3. Log audit trail to memory store
    memory_store.log_uncertainty(
        call_id=call_id,
        turn_index=1,
        u=cog_state.uncertainty,
        verdict_action=route_res.verdict.action if route_res.verdict else "commit",
        r_policy=cog_state.r_policy,
    )

    elapsed_ms = (time.perf_counter() - start_time) * 1000

    return TextChatResponse(
        response_text=route_res.response_text,
        processing_time_ms=round(elapsed_ms, 2),
        caller_id=req.caller_id,
        call_id=call_id,
        route_taken=route_res.route_taken.value,
        composite_risk=cog_state.uncertainty.composite_risk,
        r_policy=cog_state.r_policy,
        verdict_action=route_res.verdict.action if route_res.verdict else "commit",
        clarification_needed=route_res.clarification_needed,
        uncertainty_u=cog_state.uncertainty.composite_risk,
        gate_wait_time_ms=0.0,
    )


@app.get("/console")
@app.get("/ui")
async def serve_stitch_console():
    """Serve the dynamic Stitch frontend console."""
    repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    stitch_path = os.path.join(repo_root, "stitch_frontend.html")
    if os.path.exists(stitch_path):
        return FileResponse(stitch_path, media_type="text/html")
    raise HTTPException(status_code=404, detail="Stitch frontend file not found")


@app.get("/api/eval/metrics")
async def get_eval_metrics() -> Dict[str, Any]:
    """Return latest benchmark and ablation evaluation results."""
    repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    eval_json = os.path.join(repo_root, "eval_results", "eval_report.json")
    ablation_json = os.path.join(repo_root, "eval_results", "ablation_report.json")
    res: Dict[str, Any] = {}
    import json
    if os.path.exists(eval_json):
        try:
            with open(eval_json, "r", encoding="utf-8") as f:
                res["eval_report"] = json.load(f)
        except Exception as e:
            res["eval_error"] = str(e)
    if os.path.exists(ablation_json):
        try:
            with open(ablation_json, "r", encoding="utf-8") as f:
                res["ablation_report"] = json.load(f)
        except Exception as e:
            res["ablation_error"] = str(e)
    return res


@app.get("/callers/{caller_id}/events")
async def get_caller_memory_events(caller_id: str) -> Dict[str, Any]:
    """Retrieve temporal memory event timeline for a specific caller."""
    events = memory_store.get_caller_events(caller_id)
    return {
        "caller_id": caller_id,
        "total_events": len(events),
        "events": events,
    }


@app.get("/calls/{call_id}/uncertainty")
async def get_call_uncertainty(call_id: str) -> Dict[str, Any]:
    """Retrieve turn-by-turn uncertainty vectors for a specific call."""
    logs = memory_store.get_call_uncertainty_logs(call_id)
    return {
        "call_id": call_id,
        "total_turns": len(logs),
        "uncertainty_logs": logs,
    }


@app.post("/tools/order_lookup")
async def tool_order_lookup(req: OrderLookupRequest) -> Dict[str, Any]:
    """Guarded order lookup tool endpoint."""
    record = await tool_registry.execute(
        tool_name="order_lookup",
        call_id=req.call_id or "call_api",
        arguments={"order_id": req.order_id, "caller_id": req.caller_id},
    )
    return record.model_dump()


@app.post("/tools/ticket")
async def tool_ticket_create(req: TicketRequest) -> Dict[str, Any]:
    """Guarded ticket creation tool endpoint."""
    record = await tool_registry.execute(
        tool_name="ticket_create",
        call_id=req.call_id or "call_api",
        arguments={"caller_id": req.caller_id, "title": req.title, "severity": req.severity},
    )
    return record.model_dump()



# ── Audio Chat Endpoint ─────────────────────────────────────────────────────

class AudioChatResponse(BaseModel):
    success: bool
    transcript: Dict[str, str] = {}
    audio_response: Optional[str] = None   # base64-encoded MP3
    processing_time_ms: float = 0.0
    asr_latency_ms: Optional[float] = None
    route_taken: Optional[str] = None
    composite_risk: Optional[float] = None
    r_policy: Optional[float] = None
    error: Optional[str] = None


async def _stt_transcribe(audio_bytes: bytes) -> tuple[str, float]:
    """Run faster-whisper STT on raw audio bytes. Returns (transcript, latency_ms)."""
    import asyncio
    import numpy as np

    stt_start = time.perf_counter()

    # Write to a temp file so faster-whisper can auto-detect format via ffmpeg
    suffix = ".wav"
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp.write(audio_bytes)
        tmp_path = tmp.name

    try:
        from faster_whisper import WhisperModel  # type: ignore
        loop = asyncio.get_event_loop()

        def _transcribe():
            model = WhisperModel(
                settings.whisper_model,
                device="cpu",
                compute_type="int8",
            )
            segments, _info = model.transcribe(
                tmp_path,
                beam_size=5,
                language="en",
                vad_filter=True,
            )
            return " ".join(seg.text.strip() for seg in segments).strip()

        transcript = await loop.run_in_executor(None, _transcribe)
    except Exception as exc:
        logger.warning("STT error: %s", exc)
        transcript = "[transcription unavailable]"
    finally:
        os.unlink(tmp_path)

    latency_ms = (time.perf_counter() - stt_start) * 1000
    return transcript, round(latency_ms, 2)


async def _tts_synthesize(text: str) -> Optional[bytes]:
    """Generate speech from text using edge-tts. Returns MP3 bytes or None."""
    try:
        import edge_tts  # type: ignore
        communicate = edge_tts.Communicate(text, settings.tts_voice)
        mp3_chunks = []
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                mp3_chunks.append(chunk["data"])
        return b"".join(mp3_chunks) if mp3_chunks else None
    except Exception as exc:
        logger.warning("TTS error: %s", exc)
        return None


@app.post("/chat/audio", response_model=AudioChatResponse)
async def chat_audio(audio: UploadFile = File(...)) -> AudioChatResponse:
    """Voice pipeline: WAV/MP3 upload → faster-whisper STT → cognitive router → edge-tts TTS."""
    start = time.perf_counter()

    # ── 1. Read uploaded audio bytes ────────────────────────────────────────
    try:
        audio_bytes = await audio.read()
    except Exception as exc:
        return AudioChatResponse(success=False, error=f"Failed to read audio: {exc}")

    # ── 2. STT — faster-whisper ─────────────────────────────────────────────
    user_text, asr_ms = await _stt_transcribe(audio_bytes)
    is_transcribed = bool(user_text and "[transcription" not in user_text)
    if not is_transcribed:
        user_text = "[could not transcribe audio]"

    caller_id = "caller_voice"
    call_id = f"call_{int(time.time())}"

    # Acoustic feature extraction & baseline tracking
    acoustic_features = acoustic_analyzer.extract(audio_bytes)
    u_acoustic = acoustic_analyzer.compute_uncertainty(caller_id, acoustic_features)
    acoustic_analyzer.update_baseline(caller_id, acoustic_features)

    # Estimate ASR confidence
    u_asr = 0.05 if is_transcribed else 0.80

    # ── 3. Cognitive State & Compute Routing ─────────────────────────────────
    turn_inp = TurnInput(
        asr_token_confidence=1.0 - u_asr,
        asr_endpoint_confidence=1.0 - u_asr,
        acoustic_available=True,   # Voice pipeline has acoustic stream
        acoustic_anomaly=u_acoustic,
        draft_text=user_text,
        caller_id=caller_id,
        call_id=call_id,
    )
    cog_state = uncertainty_controller.compute(turn_inp)

    route_res = await compute_router.route(user_text, cog_state)
    agent_text = route_res.response_text

    # Log uncertainty audit trail
    memory_store.log_uncertainty(
        call_id=call_id,
        turn_index=1,
        u=cog_state.uncertainty,
        verdict_action=route_res.verdict.action if route_res.verdict else "commit",
        r_policy=cog_state.r_policy,
    )

    # ── 4. TTS — edge-tts ───────────────────────────────────────────────────
    tts_bytes = await _tts_synthesize(agent_text)
    audio_b64 = base64.b64encode(tts_bytes).decode() if tts_bytes else None

    elapsed_ms = (time.perf_counter() - start) * 1000

    return AudioChatResponse(
        success=True,
        transcript={"user_input": user_text, "agent_response": agent_text},
        audio_response=audio_b64,
        processing_time_ms=round(elapsed_ms, 2),
        asr_latency_ms=asr_ms,
        route_taken=route_res.route_taken.value,
        composite_risk=cog_state.uncertainty.composite_risk,
        r_policy=cog_state.r_policy,
    )

# WebSocket streaming endpoint for real-time audio processing
@app.websocket("/stream")
async def stream(ws: WebSocket):
    """WebSocket endpoint that streams VAD state and partial transcripts.

    For now this uses the dummy audio source which emits silence frames.
    In production replace ``StreamingOrchestrator.dummy_audio_source`` with
    a real microphone or network audio source.
    """
    await ws.accept()
    orchestrator = StreamingOrchestrator(StreamingOrchestrator.dummy_audio_source)
    async for result in orchestrator._process():
        await ws.send_json({
            "vad_state": result["vad_state"].value,
            "metadata": result["metadata"],
            **({"partial_transcript": result["partial_transcript"]} if "partial_transcript" in result else {}),
        })
    await ws.close()


# ── Agent Case Lifecycle Endpoints (Phase 5) ────────────────────────────────

class CreateCaseRequest(BaseModel):
    customer_id: str
    utterance: str
    call_id: Optional[str] = None


class ApproveActionRequest(BaseModel):
    approved_by: str = "human_agent"


class RejectActionRequest(BaseModel):
    rejected_by: str = "human_agent"
    reason: str = "Rejected by operator"


class FollowUpRequest(BaseModel):
    trigger_event: str
    action: str
    condition: Optional[str] = None
    scheduled_at: Optional[str] = None


@app.post("/cases", tags=["agent"])
async def create_case(req: CreateCaseRequest) -> Dict[str, Any]:
    """Create a new case and run the agent investigation loop.

    The loop runs synchronously until it either resolves the case or
    pauses for human approval (ACTION_REQUIRED state).
    """
    result = await agent_orchestrator.run_case(
        customer_id=req.customer_id,
        utterance=req.utterance,
        call_id=req.call_id,
    )
    return result


@app.get("/cases/{case_id}", tags=["agent"])
async def get_case(case_id: str) -> Dict[str, Any]:
    """Retrieve full case state including status and timeline."""
    try:
        case = case_manager.get_case(case_id)
        timeline = case_manager.get_case_timeline(case_id)
        return {"case": case, "timeline": timeline}
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Case '{case_id}' not found.")


@app.get("/cases/{case_id}/timeline", tags=["agent"])
async def get_case_timeline(case_id: str) -> Dict[str, Any]:
    """Return the ordered investigation timeline for a case."""
    try:
        timeline = case_manager.get_case_timeline(case_id)
        return {"case_id": case_id, "events": timeline, "count": len(timeline)}
    except Exception as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.post("/cases/{case_id}/approve", tags=["agent"], dependencies=[Depends(staff_only)])
async def approve_case_action(case_id: str, req: ApproveActionRequest) -> Dict[str, Any]:
    """Human approves a pending BINDING action for the case.

    The agent orchestrator resumes, executes the approved tool with a
    human_override evidence_ref, and transitions the case to RESOLVED.
    """
    try:
        result = await agent_orchestrator.approve_and_continue(
            case_id=case_id,
            approved_by=req.approved_by,
        )
        return result
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Case '{case_id}' not found.")


@app.post("/cases/{case_id}/reject", tags=["agent"], dependencies=[Depends(staff_only)])
async def reject_case_action(case_id: str, req: RejectActionRequest) -> Dict[str, Any]:
    """Human rejects a pending BINDING action — case is escalated."""
    try:
        result = await agent_orchestrator.reject_action(
            case_id=case_id,
            rejected_by=req.rejected_by,
            reason=req.reason,
        )
        return result
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Case '{case_id}' not found.")


@app.get("/cases/{case_id}/evidence", tags=["agent"])
async def get_case_evidence(case_id: str) -> Dict[str, Any]:
    """Return all tool-verified evidence records for a case."""
    try:
        case = case_manager.get_case(case_id)
        # Pull tool_verified memory events for this case's call_id
        events = memory_store.get_caller_events(case["customer_id"])
        evidence = [
            e for e in events
            if e.get("provenance") == "tool_verified"
        ]
        return {"case_id": case_id, "evidence": evidence, "count": len(evidence)}
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Case '{case_id}' not found.")


@app.get("/customers/{customer_id}/cases", tags=["agent"])
async def get_customer_cases(customer_id: str) -> Dict[str, Any]:
    """Return all cases for a customer, most recent first."""
    cases = case_manager.get_customer_cases(customer_id)
    return {"customer_id": customer_id, "cases": cases, "count": len(cases)}


@app.post("/cases/{case_id}/follow-up", tags=["agent"])
async def schedule_follow_up(case_id: str, req: FollowUpRequest) -> Dict[str, Any]:
    """Schedule a proactive follow-up task for a resolved case."""
    try:
        case = case_manager.get_case(case_id)
        from datetime import datetime
        now = req.scheduled_at or datetime.utcnow().isoformat()
        with memory_store._get_connection() as conn:
            cur = conn.execute(
                """
                INSERT INTO follow_up_tasks
                    (case_id, customer_id, trigger_event, action, condition_expr, scheduled_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (case_id, case["customer_id"], req.trigger_event,
                 req.action, req.condition, now),
            )
            conn.commit()
            task_id = cur.lastrowid
        return {"task_id": task_id, "case_id": case_id, "status": "scheduled",
                "trigger_event": req.trigger_event, "action": req.action}
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Case '{case_id}' not found.")


@app.get("/mcp/status", tags=["mcp"])
async def mcp_status() -> Dict[str, Any]:
    """Health status for all MCP servers."""
    from src.mcp.client import mcp_client
    servers = ["customer", "ticket", "billing", "knowledge"]
    statuses = []
    for srv in servers:
        status = await mcp_client.health_check(srv)
        statuses.append(status)
    return {"mcp_servers": statuses, "total": len(servers)}


@app.get("/tools/list", tags=["tools"])
async def list_registered_tools() -> Dict[str, Any]:
    """List all registered tools with their risk tier annotations."""
    return {"tools": tool_registry.list_tools(), "count": len(tool_registry.list_tools())}


# ── Entrypoint ──────────────────────────────────────────────────────────────────
# IMPORTANT: This block MUST stay at the bottom so all route decorators above
# are registered before uvicorn.run() blocks the process.
if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=settings.server_host, port=settings.server_port)

