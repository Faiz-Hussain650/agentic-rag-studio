import chromadb
from chromadb.config import Settings as ChromaSettings

from app.knowledge.types import Chunk

BATCH_SIZE = 128


def clean_metadata(metadata):
    # chroma only takes str/int/float/bool and refuses None
    clean = {}
    for key, value in metadata.items():
        if value is None:
            continue
        clean[key] = value if isinstance(value, (str, int, float, bool)) else str(value)
    return clean


class VectorStore:
    """Thin wrapper around a Chroma collection. Chroma embeds with a small local
    ONNX model by default, so no API calls are needed for indexing or search."""

    def __init__(self, path, collection="knowledge"):
        path.mkdir(parents=True, exist_ok=True)
        self.client = chromadb.PersistentClient(path=str(path), settings=ChromaSettings(anonymized_telemetry=False))
        self.collection = self.client.get_or_create_collection(name=collection, metadata={"hnsw:space": "cosine"})

    def count(self):
        return self.collection.count()

    def upsert(self, chunks):
        for i in range(0, len(chunks), BATCH_SIZE):
            batch = chunks[i:i + BATCH_SIZE]
            self.collection.upsert(
                ids=[c.id for c in batch],
                documents=[c.text for c in batch],
                metadatas=[clean_metadata(c.metadata) for c in batch],
            )

    def delete_source(self, source):
        self.collection.delete(where={"source": source})

    def query(self, text, n_results=10, where=None):
        total = self.count()
        if total == 0:
            return []

        result = self.collection.query(
            query_texts=[text],
            n_results=min(n_results, total),
            where=where or None,
            include=["documents", "metadatas", "distances"],
        )

        chunks = []
        rows = zip(result["ids"][0], result["documents"][0], result["metadatas"][0], result["distances"][0])
        for chunk_id, text, meta, distance in rows:
            # cosine distance -> similarity
            chunks.append(Chunk(id=chunk_id, text=text, metadata=dict(meta or {}), score=1 - distance))
        return chunks

    def get_all(self, where=None):
        result = self.collection.get(where=where or None, include=["documents", "metadatas"])
        return [
            Chunk(id=chunk_id, text=text, metadata=dict(meta or {}))
            for chunk_id, text, meta in zip(result["ids"], result["documents"], result["metadatas"])
        ]

    def list_sources(self):
        result = self.collection.get(include=["metadatas"])
        sources = {}
        for meta in result["metadatas"]:
            meta = meta or {}
            name = meta.get("source", "unknown")
            if name not in sources:
                sources[name] = {
                    "source": name,
                    "source_type": meta.get("source_type", "doc"),
                    "title": meta.get("title", ""),
                    "chunks": 0,
                }
            sources[name]["chunks"] += 1
        return sorted(sources.values(), key=lambda s: s["source"])
