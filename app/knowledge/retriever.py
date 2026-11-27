import logging
import threading

from app.knowledge.bm25 import BM25Index
from app.knowledge.fusion import reciprocal_rank_fusion
from app.knowledge.types import Chunk

log = logging.getLogger(__name__)


class HybridRetriever:
    """Vector search + BM25, merged with reciprocal rank fusion.

    `store` is a VectorStore (or anything with count/get_all/query - the tests
    pass in a fake one).
    """

    def __init__(self, store, max_per_source=3, candidate_multiplier=4):
        self.store = store
        self.max_per_source = max_per_source
        self.candidate_multiplier = candidate_multiplier
        self.bm25 = BM25Index()
        self.chunks_by_id = {}
        self.indexed_count = -1
        self.lock = threading.Lock()

    def refresh(self, force=False):
        # rebuild the keyword index whenever the vector store changes size
        count = self.store.count()
        if count == self.indexed_count and not force:
            return
        with self.lock:
            chunks = self.store.get_all()
            self.chunks_by_id = {c.id: c for c in chunks}
            self.bm25 = BM25Index().build([c.id for c in chunks], [c.text for c in chunks])
            self.indexed_count = count
            log.info("BM25 index built over %d chunks", count)

    def search(self, query, top_k=6, source_type=None):
        self.refresh()
        n = top_k * self.candidate_multiplier
        where = {"source_type": source_type} if source_type else None

        vector_hits = self.store.query(query, n_results=n, where=where)
        vector_by_id = {c.id: c for c in vector_hits}

        keyword_ids = []
        for chunk_id, _ in self.bm25.search(query, top_k=n * 2):
            chunk = self.chunks_by_id.get(chunk_id)
            if source_type and (not chunk or chunk.metadata.get("source_type") != source_type):
                continue
            keyword_ids.append(chunk_id)
        keyword_ids = keyword_ids[:n]

        fused = reciprocal_rank_fusion([[c.id for c in vector_hits], keyword_ids])

        results = []
        per_source = {}
        for chunk_id, score in fused:
            chunk = vector_by_id.get(chunk_id) or self.chunks_by_id.get(chunk_id)
            if chunk is None:
                continue
            # don't let one long document fill every slot
            if per_source.get(chunk.source, 0) >= self.max_per_source:
                continue
            per_source[chunk.source] = per_source.get(chunk.source, 0) + 1

            results.append(Chunk(id=chunk.id, text=chunk.text, metadata=chunk.metadata, score=score))
            if len(results) == top_k:
                break

        return results

    def read_source(self, source):
        """Put a whole document back together from its chunks."""
        self.refresh()
        chunks = [c for c in self.chunks_by_id.values() if c.source == source]
        chunks.sort(key=lambda c: (int(c.metadata.get("page") or 0), int(c.metadata.get("chunk_index", 0))))
        return "\n\n".join(c.text for c in chunks)
