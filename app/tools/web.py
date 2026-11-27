"""
Web search + page fetching. Uses Tavily if TAVILY_API_KEY is set, otherwise
DuckDuckGo (no key needed, but it rate limits sometimes).
"""

import logging
import re

log = logging.getLogger(__name__)

USER_AGENT = "Mozilla/5.0 (compatible; agentic-rag-studio/1.0)"


def web_search(query, max_results=5, tavily_api_key=""):
    max_results = max(1, min(int(max_results), 10))
    if tavily_api_key:
        try:
            return tavily_search(query, max_results, tavily_api_key)
        except Exception as e:
            log.warning("tavily failed, falling back to duckduckgo: %s", e)
    return duckduckgo_search(query, max_results)


def tavily_search(query, max_results, api_key):
    from tavily import TavilyClient

    response = TavilyClient(api_key=api_key).search(query, max_results=max_results)
    return [
        {"title": r.get("title", ""), "url": r.get("url", ""), "content": r.get("content", "")}
        for r in response.get("results", [])
    ]


def duckduckgo_search(query, max_results):
    try:
        from ddgs import DDGS
    except ImportError:
        from duckduckgo_search import DDGS  # old package name

    with DDGS() as ddgs:
        hits = list(ddgs.text(query, max_results=max_results))
    return [
        {"title": h.get("title", ""), "url": h.get("href") or h.get("url", ""), "content": h.get("body", "")}
        for h in hits
    ]


def html_to_text(html):
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "nav", "footer", "header", "svg", "form", "aside"]):
        tag.decompose()

    title = soup.title.get_text(strip=True) if soup.title else ""
    main = soup.find("main") or soup.find("article") or soup.body or soup
    text = main.get_text("\n", strip=True)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return title, text


def fetch_url(url, max_chars=6000):
    import httpx

    if not url.startswith(("http://", "https://")):
        raise ValueError("only http(s) URLs are supported")

    response = httpx.get(url, timeout=20, follow_redirects=True, headers={"User-Agent": USER_AGENT})
    response.raise_for_status()

    if "html" in response.headers.get("content-type", ""):
        title, text = html_to_text(response.text)
    else:
        title, text = url, response.text

    return {"url": str(response.url), "title": title, "content": text[:max_chars], "truncated": len(text) > max_chars}
