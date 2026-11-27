import json
import logging
import sys

# mcp 2.x renamed FastMCP to MCPServer - support both
try:
    from mcp.server.mcpserver import MCPServer
except ImportError:
    from mcp.server.fastmcp import FastMCP as MCPServer


def setup_logging(level="INFO"):
    # stdout is used by the MCP protocol itself, so logs have to go to stderr
    logging.basicConfig(stream=sys.stderr, level=level, format="%(levelname)s [mcp] %(name)s: %(message)s")


def to_json(data):
    return json.dumps(data, ensure_ascii=False, default=str)


__all__ = ["MCPServer", "setup_logging", "to_json"]
