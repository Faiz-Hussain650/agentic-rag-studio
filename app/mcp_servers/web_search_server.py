"""
MCP server for web search.

    python -m app.mcp_servers.web_search_server
"""

from app.config import settings
from app.mcp_servers._compat import MCPServer, setup_logging, to_json
from app.tools import web

setup_logging(settings.log_level)

server = MCPServer(
    "web-search",
    instructions="Search the public web for current or external information and read web pages.",
)


@server.tool()
def web_search(query: str, max_results: int = 5) -> str:
    """Search the public internet. Returns titles, URLs and text snippets.

    Args:
        query: A short search query (keywords work better than full sentences).
        max_results: Number of results (1-10).
    """
    hits = web.web_search(query, max_results=max_results, tavily_api_key=settings.tavily_api_key)
    results = []
    for hit in hits:
        results.append({
            "source": hit["url"],
            "citation": hit["title"] or hit["url"],
            "source_type": "web",
            "content": hit["content"],
        })
    return to_json({"query": query, "results": results})


@server.tool()
def fetch_page(url: str, max_chars: int = 6000) -> str:
    """Download a web page and return its readable text. Use after web_search when a snippet isn't enough."""
    page = web.fetch_url(url, max_chars=max(500, min(int(max_chars), 15000)))
    result = {
        "source": page["url"],
        "citation": page["title"] or page["url"],
        "source_type": "web",
        "content": page["content"],
    }
    return to_json({"results": [result], "truncated": page["truncated"]})


if __name__ == "__main__":
    server.run()
