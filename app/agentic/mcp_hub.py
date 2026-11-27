"""
MCP client side. Starts each MCP server as a subprocess (stdio), keeps the
sessions open while the app runs, and converts MCP tool definitions into the
function-calling format the LLM understands.
"""

import asyncio
import logging
import os
import sys
from contextlib import AsyncExitStack
from dataclasses import dataclass

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from app.config import PROJECT_ROOT

log = logging.getLogger(__name__)

DEFAULT_SERVERS = {
    "local_data": "app.mcp_servers.local_data_server",
    "web_search": "app.mcp_servers.web_search_server",
    "cloud_engine": "app.mcp_servers.cloud_server",
}

INIT_TIMEOUT = 45
CALL_TIMEOUT = 90
MAX_RESULT_CHARS = 12000


@dataclass
class ToolResult:
    text: str
    is_error: bool = False


def server_params(module):
    return StdioServerParameters(
        command=sys.executable,
        args=["-m", module],
        env={**os.environ, "PYTHONUNBUFFERED": "1"},  # so the servers get our API keys too
        cwd=str(PROJECT_ROOT),
    )


class MCPHub:
    def __init__(self, servers=None):
        self.modules = servers or DEFAULT_SERVERS
        self.sessions = {}
        self.tools = {}
        self.errors = {}
        self._stack = AsyncExitStack()

    async def start(self):
        for name, module in self.modules.items():
            # each server gets its own stack so a failing one can be cleaned up
            # without touching the ones that started fine
            server_stack = AsyncExitStack()
            try:
                read, write = await server_stack.enter_async_context(stdio_client(server_params(module)))
                session = await server_stack.enter_async_context(ClientSession(read, write))
                async with asyncio.timeout(INIT_TIMEOUT):
                    await session.initialize()
                    listed = await session.list_tools()
            except (KeyboardInterrupt, SystemExit):
                raise
            except BaseException as e:
                self.errors[name] = f"{type(e).__name__}: {e}"
                log.error("MCP server %s failed to start: %s", name, e)
                try:
                    await server_stack.aclose()
                except BaseException:
                    pass
                continue

            await self._stack.enter_async_context(server_stack)
            self.sessions[name] = session
            self.tools[name] = list(listed.tools)
            log.info("MCP server %s ready: %s", name, ", ".join(t.name for t in listed.tools))

    async def close(self):
        try:
            await self._stack.aclose()
        except BaseException as e:
            log.debug("error closing MCP sessions: %s", e)

    def is_available(self, server):
        return server in self.sessions

    def openai_tools(self, server):
        specs = []
        for tool in self.tools.get(server, []):
            # mcp 2.x calls it input_schema, 1.x inputSchema
            schema = getattr(tool, "input_schema", None) or getattr(tool, "inputSchema", None) or {}
            schema = {k: v for k, v in dict(schema).items() if k != "title"}
            schema.setdefault("type", "object")
            schema.setdefault("properties", {})
            specs.append({
                "type": "function",
                "function": {"name": tool.name, "description": tool.description or "", "parameters": schema},
            })
        return specs

    async def call(self, server, tool, arguments):
        session = self.sessions.get(server)
        if session is None:
            reason = self.errors.get(server, "not started")
            return ToolResult(f"MCP server '{server}' is not available: {reason}", is_error=True)

        try:
            async with asyncio.timeout(CALL_TIMEOUT):
                result = await session.call_tool(tool, arguments)
        except Exception as e:
            return ToolResult(f"Tool call failed: {type(e).__name__}: {e}", is_error=True)

        texts = [item.text for item in (result.content or []) if getattr(item, "type", "") == "text"]
        text = "\n".join(texts) or "(empty result)"
        if len(text) > MAX_RESULT_CHARS:
            text = text[:MAX_RESULT_CHARS] + "\n...[truncated]"

        is_error = getattr(result, "is_error", None)
        if is_error is None:
            is_error = getattr(result, "isError", False)
        return ToolResult(text, bool(is_error))

    def status(self):
        return {
            name: {
                "connected": name in self.sessions,
                "tools": [t.name for t in self.tools.get(name, [])],
                "error": self.errors.get(name),
            }
            for name in self.modules
        }
