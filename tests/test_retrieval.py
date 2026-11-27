from app.knowledge.bm25 import BM25Index, tokenize
from app.knowledge.fusion import reciprocal_rank_fusion
from app.knowledge.retriever import HybridRetriever
from app.knowledge.types import Chunk


def test_tokenize_splits_compound_tokens():
    tokens = tokenize("Firmware v4.2.1 on the Atlas-R2")
    assert "v4.2.1" in tokens
    assert "atlas-r2" in tokens and "r2" in tokens
    assert "the" not in tokens


def test_bm25_ranks_exact_term_matches_first():
    index = BM25Index().build(
        ["a", "b", "c"],
        [
            "Vacation policy and PTO rollover rules",
            "Firmware 4.2.1 caused battery drain on Atlas robots",
            "Expense policy for travel meals",
        ],
    )
    hits = index.search("4.2.1 battery", top_k=3)
    assert hits[0][0] == "b"
    assert all(score > 0 for _, score in hits)


def test_bm25_empty_query_returns_nothing():
    index = BM25Index().build(["a"], ["some text"])
    assert index.search("the and of") == []


def test_rrf_rewards_agreement_between_rankers():
    fused = reciprocal_rank_fusion([["x", "y", "z"], ["y", "x", "w"]])
    ids = [item for item, _ in fused]
    assert set(ids[:2]) == {"x", "y"}
    assert ids.index("w") > ids.index("y")


class FakeStore:
    # fake chroma - "vector" search here is just counting shared words

    def __init__(self, chunks):
        self.chunks = chunks

    def count(self):
        return len(self.chunks)

    def get_all(self, where=None):
        return list(self.chunks)

    def query(self, text, n_results=10, where=None):
        words = set(text.lower().split())
        pool = [c for c in self.chunks if not where or c.metadata.get("source_type") == where["source_type"]]
        scored = sorted(pool, key=lambda c: len(words & set(c.text.lower().split())), reverse=True)
        return scored[:n_results]


def make_chunk(i, text, source, source_type="doc"):
    return Chunk(id=f"c{i}", text=text, metadata={"source": source, "source_type": source_type, "chunk_index": i})


def test_hybrid_retriever_finds_and_diversifies():
    chunks = [make_chunk(i, f"battery drain firmware note {i}", "postmortem.md") for i in range(6)]
    chunks.append(make_chunk(10, "LOW_BATTERY_THRESHOLD = 0.20 battery", "scheduler.py", "code"))
    retriever = HybridRetriever(FakeStore(chunks), max_per_source=3)

    results = retriever.search("battery threshold", top_k=4)
    sources = [c.source for c in results]
    assert "scheduler.py" in sources
    assert sources.count("postmortem.md") <= 3


def test_hybrid_retriever_source_type_filter():
    chunks = [
        make_chunk(1, "battery life 10 hours", "catalog.md"),
        make_chunk(2, "battery threshold constant", "scheduler.py", "code"),
    ]
    retriever = HybridRetriever(FakeStore(chunks))
    results = retriever.search("battery", top_k=5, source_type="code")
    assert [c.source for c in results] == ["scheduler.py"]
