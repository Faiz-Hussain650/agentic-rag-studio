"""
Web server for the chat UI and the two pipelines.

    uvicorn app.main:app --reload
"""

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.config import model_is_configured, settings
from app.services import Services

logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("LiteLLM").setLevel(logging.WARNING)
logging.getLogger("httpx").setLevel(logging.WARNING)

STATIC_DIR = Path(__file__).parent / "static"


@asynccontextmanager
async def lifespan(app):
    services = Services()
    await services.start()
    app.state.services = services
    yield
    await services.close()


app = FastAPI(title="Agentic RAG Studio", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


class ChatRequest(BaseModel):
    query: str = Field(min_length=1, max_length=4000)
    model: str | None = None
    session_id: str = Field(default="default", max_length=100)
    user_id: str = Field(default="demo-user", max_length=100)


def get_services(request: Request) -> Services:
    return request.app.state.services


def pick_model(model):
    model = model or settings.default_model
    if model not in settings.models and model != settings.default_model:
        raise HTTPException(400, f"Unknown model {model!r}, add it to MODELS in .env")
    if not model_is_configured(model):
        raise HTTPException(400, f"No API key configured for {model}")
    return model


async def to_sse(events):
    async for event in events:
        yield event.to_sse()


def event_stream(events):
    # X-Accel-Buffering stops nginx from buffering the stream if you deploy behind it
    headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    return StreamingResponse(to_sse(events), media_type="text/event-stream", headers=headers)


@app.get("/", include_in_schema=False)
async def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
async def health(request: Request):
    services = get_services(request)
    return {
        "status": "ok",
        "knowledge_chunks": services.store.count(),
        "mcp_servers": services.hub.status(),
        "long_term_memory": services.memory.long_term is not None,
    }


@app.get("/api/models")
async def models():
    return {
        "default": settings.default_model,
        "models": [{"id": m, "configured": model_is_configured(m)} for m in settings.models],
    }


@app.get("/api/sources")
async def sources(request: Request):
    return {"sources": get_services(request).store.list_sources()}


@app.post("/api/rag/chat")
async def rag_chat(body: ChatRequest, request: Request):
    model = pick_model(body.model)
    return event_stream(get_services(request).rag.stream(body.query, model=model))


@app.post("/api/agent/chat")
async def agent_chat(body: ChatRequest, request: Request):
    model = pick_model(body.model)
    events = get_services(request).agent.stream(
        body.query, session_id=body.session_id, user_id=body.user_id, model=model
    )
    return event_stream(events)


@app.get("/api/memory/{user_id}")
async def get_memory(user_id: str, request: Request):
    long_term = get_services(request).memory.long_term
    return {"user_id": user_id, "facts": long_term.all(user_id) if long_term else []}


@app.delete("/api/memory/{user_id}")
async def forget_user(user_id: str, request: Request):
    long_term = get_services(request).memory.long_term
    if long_term:
        long_term.forget(user_id)
    return {"ok": True}


@app.delete("/api/sessions/{session_id}")
async def clear_session(session_id: str, request: Request):
    get_services(request).memory.short_term.clear(session_id)
    return {"ok": True}
