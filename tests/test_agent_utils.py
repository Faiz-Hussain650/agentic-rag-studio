import json

from app.agentic.memory import ShortTermMemory
from app.agentic.sources import SourceRegistry, sources_from_tool_output
from app.llm import extract_json, parse_tool_arguments


def test_extract_json_handles_fences_and_chatter():
    assert extract_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert extract_json('Sure! Here is the plan: {"steps": []} hope it helps') == {"steps": []}
    assert extract_json("not json at all") == {}


def test_parse_tool_arguments():
    assert parse_tool_arguments('{"task": "x"}') == {"task": "x"}
    assert parse_tool_arguments({"task": "y"}) == {"task": "y"}
    assert parse_tool_arguments("") == {}


def test_sources_from_document_results():
    payload = json.dumps({"results": [{"source": "a.md", "citation": "a.md", "source_type": "doc", "content": "hello"}]})
    sources = sources_from_tool_output("local_data", "search_knowledge_base", payload)
    assert sources[0]["source"] == "a.md"
    assert sources[0]["via"] == "local_data.search_knowledge_base"


def test_sources_from_sql_results():
    payload = json.dumps({"sql": "SELECT 1", "columns": ["x"], "rows": [[1]], "source": "warehouse.sqlite3"})
    sources = sources_from_tool_output("cloud_engine", "run_sql", payload)
    assert sources[0]["source_type"] == "sql"
    assert "SELECT 1" in sources[0]["citation"]


def test_source_registry_dedupes_and_numbers():
    registry = SourceRegistry()
    item = {"source": "a.md", "citation": "a.md", "source_type": "doc", "content": "same"}
    registry.add_many([item, dict(item), {**item, "content": "different"}])
    assert [s["id"] for s in registry.items()] == [1, 2]
    assert "[2] a.md" in registry.as_prompt()


def test_short_term_memory_keeps_recent_turns(tmp_path):
    memory = ShortTermMemory(tmp_path / "history.sqlite3")
    for i in range(5):
        memory.add("s1", "user", f"q{i}")
        memory.add("s1", "assistant", f"a{i}")
    memory.add("s2", "user", "other session")

    recent = memory.recent("s1", turns=2)
    assert [m["content"] for m in recent] == ["q3", "a3", "q4", "a4"]

    memory.clear("s1")
    assert memory.recent("s1") == []
    assert len(memory.recent("s2")) == 1
