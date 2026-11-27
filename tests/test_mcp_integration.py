# starts the real cloud MCP server over stdio and runs SQL through the hub (no LLM needed)

import asyncio
import json
import sqlite3

from app.agentic.mcp_hub import MCPHub


def test_cloud_engine_server_roundtrip(tmp_path, monkeypatch):
    db = tmp_path / "warehouse.sqlite3"
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE products (sku TEXT, name TEXT, list_price REAL)")
        conn.execute("INSERT INTO products VALUES ('AR2', 'Atlas-R2', 64000)")
    monkeypatch.setenv("WAREHOUSE_DB", str(db))
    monkeypatch.setenv("S3_BUCKET", "")

    async def scenario():
        hub = MCPHub({"cloud_engine": "app.mcp_servers.cloud_server"})
        await hub.start()
        try:
            assert hub.is_available("cloud_engine"), hub.errors
            tool_names = {t["function"]["name"] for t in hub.openai_tools("cloud_engine")}
            assert {"list_tables", "describe_table", "run_sql"} <= tool_names

            ok = await hub.call("cloud_engine", "run_sql", {"sql": "SELECT name, list_price FROM products"})
            assert not ok.is_error
            assert json.loads(ok.text)["rows"] == [["Atlas-R2", 64000.0]]

            blocked = await hub.call("cloud_engine", "run_sql", {"sql": "DELETE FROM products"})
            assert blocked.is_error
        finally:
            await hub.close()

    asyncio.run(scenario())


def test_missing_server_is_reported_not_fatal():
    async def scenario():
        hub = MCPHub({"broken": "app.mcp_servers.does_not_exist"})
        await hub.start()
        try:
            assert not hub.is_available("broken")
            assert "broken" in hub.errors
            result = await hub.call("broken", "anything", {})
            assert result.is_error
        finally:
            await hub.close()

    asyncio.run(scenario())
