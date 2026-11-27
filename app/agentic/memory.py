"""
Short-term memory = recent messages in this chat (SQLite).
Long-term memory = facts about the user, pulled out by the LLM after each
turn and stored as embeddings so we can recall the relevant ones later.
"""

import hashlib
import logging
import sqlite3
import threading
import time

from app import llm
from app.agentic import prompts

log = logging.getLogger(__name__)


class ShortTermMemory:
    def __init__(self, db_path):
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(db_path, check_same_thread=False)
        self.lock = threading.Lock()
        with self.lock:
            self.conn.execute(
                """CREATE TABLE IF NOT EXISTS messages (
                       id INTEGER PRIMARY KEY AUTOINCREMENT,
                       session_id TEXT NOT NULL,
                       role TEXT NOT NULL,
                       content TEXT NOT NULL,
                       created_at REAL NOT NULL
                   )"""
            )
            self.conn.execute("CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id, id)")
            self.conn.commit()

    def add(self, session_id, role, content):
        with self.lock:
            self.conn.execute(
                "INSERT INTO messages (session_id, role, content, created_at) VALUES (?, ?, ?, ?)",
                (session_id, role, content, time.time()),
            )
            self.conn.commit()

    def recent(self, session_id, turns=8):
        # last N user/assistant pairs, oldest first
        with self.lock:
            rows = self.conn.execute(
                "SELECT role, content FROM messages WHERE session_id = ? ORDER BY id DESC LIMIT ?",
                (session_id, turns * 2),
            ).fetchall()
        return [{"role": role, "content": content} for role, content in reversed(rows)]

    def clear(self, session_id):
        with self.lock:
            self.conn.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
            self.conn.commit()


class LongTermMemory:
    DUPLICATE_DISTANCE = 0.08   # closer than this = same fact, don't store again
    RELEVANCE_DISTANCE = 0.75   # further than this = not related to the question

    def __init__(self, path):
        import chromadb
        from chromadb.config import Settings as ChromaSettings

        path.mkdir(parents=True, exist_ok=True)
        client = chromadb.PersistentClient(path=str(path), settings=ChromaSettings(anonymized_telemetry=False))
        self.collection = client.get_or_create_collection("long_term_memory", metadata={"hnsw:space": "cosine"})

    def count(self, user_id):
        return len(self.collection.get(where={"user_id": user_id}, include=[])["ids"])

    def remember(self, user_id, fact):
        fact = fact.strip()
        if not fact:
            return False

        if self.count(user_id):
            nearest = self.collection.query(query_texts=[fact], n_results=1, where={"user_id": user_id})
            distances = nearest["distances"][0]
            if distances and distances[0] < self.DUPLICATE_DISTANCE:
                return False

        fact_id = hashlib.sha1(f"{user_id}|{fact}".encode()).hexdigest()[:20]
        self.collection.upsert(ids=[fact_id], documents=[fact], metadatas=[{"user_id": user_id, "created_at": time.time()}])
        return True

    def recall(self, user_id, query, k=4):
        total = self.count(user_id)
        if not total:
            return []
        result = self.collection.query(query_texts=[query], n_results=min(k, total), where={"user_id": user_id})
        facts = []
        for doc, distance in zip(result["documents"][0], result["distances"][0]):
            if distance < self.RELEVANCE_DISTANCE:
                facts.append(doc)
        return facts

    def all(self, user_id):
        return list(self.collection.get(where={"user_id": user_id})["documents"])

    def forget(self, user_id):
        self.collection.delete(where={"user_id": user_id})


class MemoryManager:
    def __init__(self, short_term, long_term=None):
        self.short_term = short_term
        self.long_term = long_term  # None if chroma couldn't start

    def recall(self, session_id, user_id, query, turns, k):
        history = self.short_term.recent(session_id, turns)
        facts = []
        if self.long_term:
            try:
                facts = self.long_term.recall(user_id, query, k)
            except Exception as e:
                log.warning("long-term recall failed: %s", e)
        return {"history": history, "facts": facts}

    def save_turn(self, session_id, query, answer):
        self.short_term.add(session_id, "user", query)
        self.short_term.add(session_id, "assistant", answer)

    async def consolidate(self, user_id, query, answer, model):
        """Ask the LLM if the exchange taught us anything lasting about the user."""
        if not self.long_term:
            return []

        prompt = prompts.FACT_EXTRACTOR.format(query=query, answer=answer[:2000])
        try:
            data = await llm.complete_json([{"role": "user", "content": prompt}], model=model, max_tokens=300)
        except Exception as e:
            log.warning("fact extraction failed: %s", e)
            return []

        saved = []
        for fact in data.get("facts", [])[:5]:
            if isinstance(fact, str) and self.long_term.remember(user_id, fact):
                saved.append(fact)
        if saved:
            log.info("long-term memory for %s: %s", user_id, saved)
        return saved
