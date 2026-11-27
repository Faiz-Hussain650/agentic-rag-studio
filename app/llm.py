"""
All LLM calls go through here. LiteLLM gives us one OpenAI-style API for
OpenAI, Anthropic, Gemini and Ollama, including tool calling.
"""

import asyncio
import json
import logging
import re
from contextvars import ContextVar
from dataclasses import dataclass

import litellm

from app.config import settings

log = logging.getLogger(__name__)

litellm.drop_params = True  # some providers don't support every param (e.g. response_format)
litellm.suppress_debug_info = True

GEMINI_MIN_TOKENS = 4096

# "server busy" type errors that are worth waiting out (503s, rate limits, timeouts)
MAX_RETRIES = 4
RETRYABLE_ERRORS = tuple(
    getattr(litellm, name)
    for name in ["ServiceUnavailableError", "RateLimitError", "APIConnectionError", "Timeout", "InternalServerError"]
    if hasattr(litellm, name)
)


@dataclass
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    llm_calls: int = 0

    def add(self, usage):
        if usage:
            self.prompt_tokens += getattr(usage, "prompt_tokens", 0) or 0
            self.completion_tokens += getattr(usage, "completion_tokens", 0) or 0

    def as_dict(self):
        return {
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.prompt_tokens + self.completion_tokens,
            "llm_calls": self.llm_calls,
        }


# Token counter for the current request. Sub-agents run as separate asyncio
# tasks, but they copy this context and share the same Usage object, so
# everything adds up into one total.
_current_usage = ContextVar("current_usage", default=None)


def start_usage_tracking():
    usage = Usage()
    _current_usage.set(usage)
    return usage


def _max_tokens_for(model, max_tokens):
    # gemini 2.5 "thinks" before answering and those hidden tokens count against
    # max_tokens - with a small limit it uses them all up and returns nothing
    if model.startswith("gemini/"):
        return max(max_tokens, GEMINI_MIN_TOKENS)
    return max_tokens


async def _call_with_retry(params):
    for attempt in range(MAX_RETRIES + 1):
        try:
            return await litellm.acompletion(**params)
        except RETRYABLE_ERRORS as e:
            if attempt == MAX_RETRIES:
                raise
            wait = 2 ** (attempt + 1)  # 2, 4, 8, 16 seconds
            log.warning("%s is busy (%s), retrying in %ds", params["model"], type(e).__name__, wait)
            await asyncio.sleep(wait)


def _record(usage):
    current = _current_usage.get()
    if current is not None:
        current.llm_calls += 1
        current.add(usage)


async def complete(messages, model=None, tools=None, temperature=0.2, max_tokens=1500, json_mode=False):
    """Single chat completion. Returns the message (content + tool_calls)."""
    model = model or settings.default_model
    params = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": _max_tokens_for(model, max_tokens),
    }
    if tools:
        params["tools"] = tools
        params["tool_choice"] = "auto"
    if json_mode:
        params["response_format"] = {"type": "json_object"}

    response = await _call_with_retry(params)
    _record(getattr(response, "usage", None))
    return response.choices[0].message


async def stream(messages, model=None, temperature=0.3, max_tokens=1500):
    """Yields text chunks as they arrive."""
    model = model or settings.default_model
    # only the initial request is retried - once tokens are flowing we can't restart
    response = await _call_with_retry({
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": _max_tokens_for(model, max_tokens),
        "stream": True,
        "stream_options": {"include_usage": True},
    })

    usage = None
    async for chunk in response:
        if getattr(chunk, "usage", None):
            usage = chunk.usage  # usually only on the last chunk
        if not chunk.choices:
            continue
        text = getattr(chunk.choices[0].delta, "content", None)
        if text:
            yield text

    _record(usage)


async def complete_json(messages, model=None, max_tokens=1200):
    message = await complete(messages, model=model, json_mode=True, temperature=0.0, max_tokens=max_tokens)
    return extract_json(message.content or "")


def extract_json(text):
    """Pull a JSON object out of model output. Not every model respects JSON mode,
    so this handles ```json fences and text before/after the object."""
    text = text.strip()

    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
    if fenced:
        text = fenced.group(1).strip()

    try:
        data = json.loads(text)
        return data if isinstance(data, dict) else {"items": data}
    except json.JSONDecodeError:
        pass

    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        try:
            return json.loads(text[start:end + 1])
        except json.JSONDecodeError:
            log.warning("couldn't parse JSON from model: %s", text[:200])
    return {}


def assistant_message_to_dict(message):
    """Turn the assistant message back into a plain dict so we can append it to history."""
    entry = {"role": "assistant", "content": message.content or None}
    tool_calls = getattr(message, "tool_calls", None) or []
    if tool_calls:
        entry["tool_calls"] = [
            {
                "id": call.id,
                "type": "function",
                "function": {"name": call.function.name, "arguments": call.function.arguments or "{}"},
            }
            for call in tool_calls
        ]
    return entry


def parse_tool_arguments(raw):
    if isinstance(raw, dict):
        return raw
    if not raw:
        return {}
    try:
        args = json.loads(raw)
        return args if isinstance(args, dict) else {}
    except json.JSONDecodeError:
        return extract_json(raw)
