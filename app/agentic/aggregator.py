"""
The aggregator agent - the "manager" in the agentic RAG diagram.

For each question:
  1. recall memory (recent chat + relevant facts about the user)
  2. plan which agents to ask (chain of thought, returns JSON)
  3. run the planned tasks in parallel
  4. ReAct loop: look at the results, ask follow-ups until it has enough
  5. stream the final answer with citations
  6. save the turn, and extract user facts in the background
"""

import asyncio
import json
import logging
import time

from app import llm
from app.agentic import prompts
from app.agentic.events import Event, run_with_events
from app.agentic.sources import SourceRegistry
from app.agentic.sub_agent import SubAgent
from app.config import settings

log = logging.getLogger(__name__)

AGENT_NAMES = ["local_data", "web_search", "cloud_engine"]


class AggregatorAgent:
    def __init__(self, hub, memory):
        self.hub = hub
        self.memory = memory
        self.agents = {name: SubAgent(name, hub, max_steps=settings.max_sub_agent_steps) for name in AGENT_NAMES}
        self._background_tasks = set()

    def stream(self, query, session_id, user_id, model=None):
        async def producer(emit):
            await self.run(query, session_id, user_id, model, emit)

        return run_with_events(producer)

    async def run(self, query, session_id, user_id, model, emit):
        start = time.time()
        usage = llm.start_usage_tracking()
        model = model or settings.default_model
        agents = {name: a for name, a in self.agents.items() if a.available}
        registry = SourceRegistry()
        reports = []

        # 1. memory
        await emit(Event("status", {"agent": "aggregator", "message": "Recalling memory"}))
        memory = self.memory.recall(session_id, user_id, query, settings.short_term_turns, settings.long_term_k)
        history, facts = memory["history"], memory["facts"]
        await emit(Event("memory", {"short_term_messages": len(history), "long_term_facts": facts}))

        # 2. plan
        await emit(Event("status", {"agent": "aggregator", "message": "Planning"}))
        plan = await self.make_plan(query, history, facts, agents, model)
        await emit(Event("plan", plan))

        if plan["needs_retrieval"] and plan["steps"]:
            messages = self.react_messages(query, history, facts, plan)

            # 3. run the plan. We add it to the conversation as if the model had made
            # these tool calls itself, so the ReAct step below reads naturally.
            planned_calls = []
            for i, step in enumerate(plan["steps"], start=1):
                planned_calls.append({
                    "id": f"plan_{i}",
                    "type": "function",
                    "function": {"name": f"ask_{step['agent']}_agent", "arguments": json.dumps({"task": step["task"]})},
                })
            messages.append({"role": "assistant", "content": None, "tool_calls": planned_calls})
            await self.run_agent_calls(planned_calls, messages, reports, registry, model, emit)

            # 4. ReAct - reflect, then either ask more or finish
            tools = [a.as_tool() for a in agents.values()]
            for step in range(settings.max_agent_steps):
                await emit(Event("status", {"agent": "aggregator", "message": f"Reflecting (step {step + 1})"}))
                message = await llm.complete(messages, model=model, tools=tools, temperature=0.1)
                tool_calls = getattr(message, "tool_calls", None) or []

                if message.content:
                    await emit(Event("thought", {"agent": "aggregator", "text": message.content.strip()}))
                if not tool_calls:
                    break

                messages.append(llm.assistant_message_to_dict(message))
                calls = [
                    {
                        "id": c.id,
                        "type": "function",
                        "function": {"name": c.function.name, "arguments": c.function.arguments or "{}"},
                    }
                    for c in tool_calls
                ]
                await self.run_agent_calls(calls, messages, reports, registry, model, emit)

        # 5. answer
        await emit(Event("sources", {"sources": registry.items()}))
        await emit(Event("status", {"agent": "aggregator", "message": "Generating answer"}))

        answer = ""
        final_messages = self.answer_messages(query, history, facts, plan, reports, registry)
        async for token in llm.stream(final_messages, model=model):
            answer += token
            await emit(Event("token", {"text": token}))

        # 6. remember - fact extraction runs in the background so the user isn't waiting on it
        self.memory.save_turn(session_id, query, answer)
        task = asyncio.create_task(self.memory.consolidate(user_id, query, answer, model))
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)

        await emit(Event("done", {
            "mode": "agentic",
            "model": model,
            "latency_ms": round((time.time() - start) * 1000),
            "usage": usage.as_dict(),
            "tool_calls": sum(r.tool_calls for r in reports),
            "agent_runs": len(reports),
            "agents_used": sorted({r.agent for r in reports}),
            "sources": len(registry),
        }))

    async def make_plan(self, query, history, facts, agents, model):
        agent_list = "\n".join(f"- {name}: {a.tool_description}" for name, a in agents.items()) or "(none)"

        context = ""
        if history:
            context += "Recent conversation:\n"
            context += "\n".join(f"{m['role']}: {m['content'][:400]}" for m in history[-6:])
        if facts:
            context += "\n\nKnown facts about the user:\n" + "\n".join(f"- {f}" for f in facts)

        raw = await llm.complete_json(
            [
                {"role": "system", "content": prompts.PLANNER.format(agents=agent_list)},
                {"role": "user", "content": f"{context}\n\nUser request: {query}".strip()},
            ],
            model=model,
        )

        # keep only steps that point at an agent we actually have
        steps = []
        for step in raw.get("steps") or []:
            if isinstance(step, dict) and step.get("agent") in agents and step.get("task"):
                steps.append({"agent": step["agent"], "task": str(step["task"]).strip()})
        steps = steps[:4]

        needs_retrieval = bool(raw.get("needs_retrieval", True))

        # small models sometimes return a broken plan - fall back to a plain document search
        if needs_retrieval and not steps and "local_data" in agents:
            steps = [{"agent": "local_data", "task": query}]

        return {
            "reasoning": str(raw.get("reasoning", "")).strip(),
            "needs_retrieval": needs_retrieval,
            "steps": steps,
            "answer_strategy": str(raw.get("answer_strategy", "")).strip(),
        }

    def react_messages(self, query, history, facts, plan):
        plan_text = plan["reasoning"] + "\n" + "\n".join(f"- {s['agent']}: {s['task']}" for s in plan["steps"])
        memory_text = "\n".join(f"- {f}" for f in facts) or "(none)"
        system = prompts.AGGREGATOR.format(memory=memory_text, plan=plan_text)
        return [{"role": "system", "content": system}, *history, {"role": "user", "content": query}]

    async def run_agent_calls(self, calls, messages, reports, registry, model, emit):
        async def run_one(call):
            tool_name = call["function"]["name"]
            agent_name = tool_name.removeprefix("ask_").removesuffix("_agent")
            agent = self.agents.get(agent_name)
            task = llm.parse_tool_arguments(call["function"]["arguments"]).get("task", "")

            if not agent or not agent.available or not task:
                return call, None, json.dumps({"error": f"Unknown or unavailable agent tool: {tool_name}"})

            await emit(Event("action", {"agent": "aggregator", "tool": tool_name, "args": {"task": task}}))
            report = await agent.run(task, model=model, emit=emit)
            await emit(Event("observation", {
                "agent": "aggregator",
                "tool": tool_name,
                "error": not report.ok,
                "preview": report.findings[:700],
                "seconds": round(report.seconds, 1),
            }))
            return call, report, report.for_aggregator()

        # all agents run at the same time
        for call, report, content in await asyncio.gather(*[run_one(c) for c in calls]):
            if report:
                reports.append(report)
                registry.add_many(report.sources)
            messages.append({"role": "tool", "tool_call_id": call["id"], "content": content})

    def answer_messages(self, query, history, facts, plan, reports, registry):
        findings = "\n\n".join(f"### {r.agent} - task: {r.task}\n{r.findings}" for r in reports)
        memory_text = "\n".join(f"- {f}" for f in facts) or "(none)"

        content = (
            f"Question: {query}\n\n"
            f"Answer strategy: {plan.get('answer_strategy') or 'answer directly'}\n\n"
            f"What I know about the user:\n{memory_text}\n\n"
            f"Agent findings:\n{findings or '(no agent findings)'}\n\n"
            f"Numbered sources (cite these):\n{registry.as_prompt()}"
        )
        return [{"role": "system", "content": prompts.SYNTHESIZER}, *history[-6:], {"role": "user", "content": content}]
