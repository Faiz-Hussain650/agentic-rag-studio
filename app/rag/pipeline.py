"""
Classic RAG: search once with the question as-is, put the top chunks in the
prompt, one LLM call. No planning, tools or memory. This is the baseline the
agentic version gets compared against.
"""

import asyncio
import time

from app import llm
from app.agentic import prompts
from app.agentic.events import Event, run_with_events
from app.config import settings


class ClassicRAG:
    def __init__(self, retriever):
        self.retriever = retriever

    def stream(self, query, model=None, top_k=None):
        async def producer(emit):
            await self.run(query, model or settings.default_model, top_k or settings.top_k, emit)

        return run_with_events(producer)

    async def run(self, query, model, top_k, emit):
        start = time.time()
        usage = llm.start_usage_tracking()

        await emit(Event("status", {"agent": "rag", "message": "Retrieving from knowledge base"}))
        await emit(Event("action", {"agent": "rag", "tool": "hybrid_search", "args": {"query": query, "top_k": top_k}}))

        search_start = time.time()
        # chroma + bm25 are blocking calls, run them in a thread
        chunks = await asyncio.to_thread(self.retriever.search, query, top_k)
        search_ms = round((time.time() - search_start) * 1000)

        await emit(Event("observation", {
            "agent": "rag",
            "tool": "hybrid_search",
            "preview": f"{len(chunks)} chunks in {search_ms} ms",
            "error": False,
        }))

        sources = []
        for i, chunk in enumerate(chunks, start=1):
            sources.append({**chunk.to_dict(max_chars=600), "id": i})
        await emit(Event("sources", {"sources": sources}))

        context = "\n\n".join(f"[{i}] ({c.citation()})\n{c.text}" for i, c in enumerate(chunks, start=1))
        messages = [
            {"role": "system", "content": prompts.CLASSIC_RAG.format(context=context or "(no documents found)")},
            {"role": "user", "content": query},
        ]

        await emit(Event("status", {"agent": "rag", "message": "Generating answer"}))
        async for token in llm.stream(messages, model=model):
            await emit(Event("token", {"text": token}))

        await emit(Event("done", {
            "mode": "rag",
            "model": model,
            "latency_ms": round((time.time() - start) * 1000),
            "retrieval_ms": search_ms,
            "usage": usage.as_dict(),
            "tool_calls": 1,
            "agent_runs": 0,
            "agents_used": [],
            "sources": len(sources),
        }))
