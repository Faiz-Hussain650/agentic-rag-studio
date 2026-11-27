import logging

from app.agentic.aggregator import AggregatorAgent
from app.agentic.mcp_hub import MCPHub
from app.agentic.memory import LongTermMemory, MemoryManager, ShortTermMemory
from app.config import settings
from app.knowledge.retriever import HybridRetriever
from app.knowledge.vector_store import VectorStore
from app.rag.pipeline import ClassicRAG

log = logging.getLogger(__name__)


class Services:
    """Builds and holds everything the app needs. The API server and the eval script both use it."""

    def __init__(self):
        self.hub = MCPHub()
        self.store = VectorStore(settings.chroma_path)
        self.retriever = HybridRetriever(self.store)

        try:
            long_term = LongTermMemory(settings.memory_path / "chroma")
        except Exception as e:
            log.warning("long-term memory disabled: %s", e)
            long_term = None
        self.memory = MemoryManager(ShortTermMemory(settings.history_db), long_term)

        self.rag = ClassicRAG(self.retriever)
        self.agent = AggregatorAgent(self.hub, self.memory)

    async def start(self):
        if self.store.count() == 0:
            log.warning("knowledge base is empty - run `python -m scripts.bootstrap` first")
        else:
            self.retriever.refresh()
        await self.hub.start()

    async def close(self):
        await self.hub.close()
