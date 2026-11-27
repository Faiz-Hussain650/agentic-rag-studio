"""
MCP server for the internal knowledge base (docs, PDFs, code...).

    python -m app.mcp_servers.local_data_server
"""

import logging

from app.config import settings
from app.mcp_servers._compat import MCPServer, setup_logging, to_json

setup_logging(settings.log_level)
log = logging.getLogger("local-data")

server = MCPServer(
    "local-data",
    instructions="Search and read the organisation's internal knowledge base: handbooks, specs, postmortems, code.",
)

_retriever = None


def get_retriever():
    # load chroma on first use so the server starts instantly
    global _retriever
    if _retriever is None:
        from app.knowledge.retriever import HybridRetriever
        from app.knowledge.vector_store import VectorStore

        _retriever = HybridRetriever(VectorStore(settings.chroma_path))
        log.info("knowledge base loaded, %d chunks", _retriever.store.count())
    return _retriever


@server.tool()
def search_knowledge_base(query: str, top_k: int = 6, source_type: str = "") -> str:
    """Hybrid (semantic + keyword) search over internal documents.

    Args:
        query: What to look for. Use specific terms, names, versions or IDs when you have them.
        top_k: Number of chunks to return (1-12).
        source_type: Optional filter: "doc", "pdf", "code", "table", "api" or "web".
    """
    top_k = max(1, min(int(top_k), 12))
    chunks = get_retriever().search(query, top_k=top_k, source_type=source_type or None)
    return to_json({"query": query, "results": [c.to_dict(max_chars=1400) for c in chunks]})


@server.tool()
def list_sources() -> str:
    """List every document in the knowledge base with its type and chunk count."""
    return to_json({"sources": get_retriever().store.list_sources()})


@server.tool()
def read_document(source: str, max_chars: int = 8000) -> str:
    """Read a whole document by its `source` name (as returned by search or list_sources).

    Use this when a search hit looks relevant but you need the text around it.
    """
    text = get_retriever().read_source(source)
    if not text:
        raise ValueError(f"No document named {source!r}. Call list_sources to see what exists.")

    max_chars = max(500, min(int(max_chars), 20000))
    result = {"source": source, "citation": source, "source_type": "doc", "content": text[:max_chars]}
    return to_json({"results": [result], "truncated": len(text) > max_chars})


if __name__ == "__main__":
    server.run()
