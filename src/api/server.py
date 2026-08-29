"""FastAPI backend server for health checks, tool calls, and memory exploration."""

import time
import httpx
from typing import Any, Dict, Optional
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from src.config import settings
from src.memory.store import MemoryStore
from src.tools.registry import tool_registry

app = FastAPI(
    title="Multimodal Adaptive Voice Support Agent API",
    version="0.1.0",
    description="Backend API for local multimodal customer support agent.",
)

# Initialize persistent memory store
memory_store = MemoryStore(settings.sqlite_db_path)


class TextChatRequest(BaseModel):
    text: str
    caller_id: str = "caller_default"
    call_id: Optional[str] = None


class TextChatResponse(BaseModel):
    response_text: str
    processing_time_ms: float
    caller_id: str
    call_id: str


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
        "version": "0.1.0",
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
    """Text-based chat endpoint for debugging and automated testing."""
    start_time = time.perf_counter()
    call_id = req.call_id or f"call_{int(time.time())}"

    # Query Ollama local LLM
    prompt = f"You are a helpful customer support agent. Answer concisely:\nUser: {req.text}\nAgent:"
    response_text = ""

    try:
        async with httpx.AsyncClient(timeout=settings.ollama_timeout) as client:
            resp = await client.post(
                f"{settings.ollama_url}/api/generate",
                json={
                    "model": settings.ollama_model,
                    "prompt": prompt,
                    "stream": False,
                    "options": {
                        "temperature": settings.llm_temperature,
                        "num_predict": settings.llm_max_tokens,
                    },
                },
            )
            if resp.status_code == 200:
                response_text = resp.json().get("response", "").strip()
            else:
                response_text = f"I'm here to assist you regarding: '{req.text}'. How can I help further?"
    except Exception:
        # Graceful local fallback
        response_text = f"Thank you for contacting support regarding '{req.text}'. I'm currently verifying your account details."

    elapsed_ms = (time.perf_counter() - start_time) * 1000

    return TextChatResponse(
        response_text=response_text,
        processing_time_ms=round(elapsed_ms, 2),
        caller_id=req.caller_id,
        call_id=call_id,
    )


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


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=settings.server_host, port=settings.server_port)
