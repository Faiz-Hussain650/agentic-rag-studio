"""
Turns tool outputs into citable sources.

Our MCP tools return JSON: document-style tools have a "results" list, the
SQL tool has "sql" + "rows".
"""

import json

SNIPPET_CHARS = 600


def sources_from_tool_output(server, tool, text):
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return []
    if not isinstance(data, dict):
        return []

    if isinstance(data.get("results"), list):
        found = []
        for item in data["results"]:
            if not isinstance(item, dict):
                continue
            found.append({
                "source": item.get("source", "unknown"),
                "citation": item.get("citation") or item.get("source", "unknown"),
                "source_type": item.get("source_type", "doc"),
                "content": str(item.get("content", ""))[:SNIPPET_CHARS],
                "via": f"{server}.{tool}",
            })
        return found

    if "sql" in data and "rows" in data:
        header = " | ".join(data.get("columns", []))
        rows = "\n".join(" | ".join(str(v) for v in row) for row in data["rows"][:10])
        return [{
            "source": data.get("source", "warehouse"),
            "citation": f"SQL: {data['sql'][:160]}",
            "source_type": "sql",
            "content": f"{header}\n{rows}"[:SNIPPET_CHARS],
            "via": f"{server}.{tool}",
        }]

    return []


class SourceRegistry:
    """All the evidence from one run, de-duplicated and numbered [1], [2], ..."""

    def __init__(self):
        self._items = []
        self._seen = set()

    def add_many(self, sources):
        for source in sources:
            key = (source.get("source", ""), source.get("content", "")[:120])
            if key in self._seen:
                continue
            self._seen.add(key)
            self._items.append({**source, "id": len(self._items) + 1})

    def items(self):
        return list(self._items)

    def __len__(self):
        return len(self._items)

    def as_prompt(self, max_items=20):
        if not self._items:
            return "(no sources)"
        blocks = []
        for item in self._items[:max_items]:
            blocks.append(f"[{item['id']}] {item['citation']} ({item['source_type']})\n{item['content']}")
        return "\n\n".join(blocks)
