from dataclasses import dataclass, field


@dataclass
class Document:
    # a loaded file, PDF page or API response, before chunking
    text: str
    metadata: dict = field(default_factory=dict)


@dataclass
class Chunk:
    id: str
    text: str
    metadata: dict = field(default_factory=dict)
    score: float = 0.0

    @property
    def source(self):
        return str(self.metadata.get("source", "unknown"))

    def citation(self):
        page = self.metadata.get("page")
        if page:
            return f"{self.source} (p.{page})"
        return self.source

    def to_dict(self, max_chars=None):
        return {
            "id": self.id,
            "source": self.source,
            "citation": self.citation(),
            "source_type": self.metadata.get("source_type", "text"),
            "score": round(self.score, 4),
            "content": self.text if max_chars is None else self.text[:max_chars],
        }
