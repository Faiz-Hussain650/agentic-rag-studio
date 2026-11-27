"""
The specialist agents. Each one is tied to a single MCP server: it gets a task
from the aggregator, runs its own little tool-calling loop against that
server, and reports back what it found.
"""

import asyncio
import json
import time
from dataclasses import dataclass, field

from app import llm
from app.agentic import prompts
from app.agentic.events import Event
from app.agentic.sources import sources_from_tool_output

PREVIEW_CHARS = 400


@dataclass
class AgentReport:
    agent: str
    task: str
    findings: str
    sources: list = field(default_factory=list)
    tool_calls: int = 0
    seconds: float = 0.0
    ok: bool = True

    def for_aggregator(self):
        return json.dumps({
            "agent": self.agent,
            "ok": self.ok,
            "findings": self.findings,
            "sources": [s["citation"] for s in self.sources][:10],
        }, ensure_ascii=False)


class SubAgent:
    def __init__(self, name, hub, max_steps=4):
        profile = prompts.SUB_AGENT_PROFILES[name]
        self.name = name
        self.title = profile["title"]
        self.tool_description = profile["tool_description"]
        self.system_prompt = prompts.SUB_AGENT.format(title=profile["title"], description=profile["description"])
        self.hub = hub
        self.max_steps = max_steps

    @property
    def available(self):
        return self.hub.is_available(self.name)

    def as_tool(self):
        # to the aggregator, each agent is just one function that takes a task
        return {
            "type": "function",
            "function": {
                "name": f"ask_{self.name}_agent",
                "description": self.tool_description,
                "parameters": {
                    "type": "object",
                    "properties": {
                        "task": {
                            "type": "string",
                            "description": "A precise, self-contained instruction including all needed context.",
                        }
                    },
                    "required": ["task"],
                },
            },
        }

    async def run(self, task, model, emit):
        start = time.time()
        tools = self.hub.openai_tools(self.name)
        messages = [
            {"role": "system", "content": self.system_prompt},
            {"role": "user", "content": task},
        ]
        sources = []
        calls = 0

        await emit(Event("status", {"agent": self.name, "message": f"{self.title} started", "task": task}))

        try:
            for _ in range(self.max_steps):
                message = await llm.complete(messages, model=model, tools=tools, temperature=0.1)
                tool_calls = getattr(message, "tool_calls", None) or []

                if not tool_calls:
                    return self._report(task, message.content, sources, calls, start)

                messages.append(llm.assistant_message_to_dict(message))
                results = await asyncio.gather(*[self._call_tool(c, emit) for c in tool_calls])

                for call, result in results:
                    calls += 1
                    if not result.is_error:
                        sources += sources_from_tool_output(self.name, call.function.name, result.text)
                    messages.append({"role": "tool", "tool_call_id": call.id, "content": result.text})

            # ran out of steps - make it summarise whatever it has
            messages.append({"role": "user", "content": "Stop using tools now and report your findings."})
            message = await llm.complete(messages, model=model, temperature=0.1)
            return self._report(task, message.content, sources, calls, start)

        except Exception as e:
            await emit(Event("error", {"agent": self.name, "message": f"{type(e).__name__}: {e}"}))
            return AgentReport(self.name, task, f"Agent failed: {e}", sources, calls, time.time() - start, ok=False)

    async def _call_tool(self, call, emit):
        name = call.function.name
        args = llm.parse_tool_arguments(call.function.arguments)

        await emit(Event("action", {"agent": self.name, "tool": name, "args": args}))
        result = await self.hub.call(self.name, name, args)
        await emit(Event("observation", {
            "agent": self.name,
            "tool": name,
            "error": result.is_error,
            "preview": result.text[:PREVIEW_CHARS],
        }))
        return call, result

    def _report(self, task, findings, sources, calls, start):
        return AgentReport(self.name, task, (findings or "").strip(), sources, calls, time.time() - start)
