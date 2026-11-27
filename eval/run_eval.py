"""
Compare classic RAG vs agentic RAG on the questions in eval/questions.json.

Usage:
    python -m eval.run_eval
    python -m eval.run_eval --only pto,incident_tickets
    python -m eval.run_eval --judge-model gemini/gemini-2.5-flash
    python -m eval.run_eval --rejudge        # re-score saved answers, don't rerun
"""

import argparse
import asyncio
import json
import re
import time
import uuid
from pathlib import Path

from app import llm
from app.config import settings
from app.tools.warehouse import Warehouse

EVAL_DIR = Path(__file__).parent
QUESTIONS_FILE = EVAL_DIR / "questions.json"
RESULTS_JSON = EVAL_DIR / "results.json"
RESULTS_MD = EVAL_DIR / "results.md"

JUDGE_PROMPT = """You are grading an answer from an AI assistant.

Question: {question}
Reference answer: {reference}
{truth}
Answer to grade:
\"\"\"
{answer}
\"\"\"

Rules:
- Only check if the facts the question asks for are there and correct.
- Extra details that are correct are fine, don't take points off for them.
- If the answer says it doesn't know, or doesn't give the value asked for, give 1 or 2.
- Ignore formatting.

5 = all correct, 4 = correct but missing something small, 3 = partly correct,
2 = mostly wrong or the key value is missing, 1 = wrong or couldn't answer

Reply with JSON only: {{"score": <1-5>, "reason": "<one sentence>"}}"""

# matches citation markers like [2] or [5, 7]
CITATION_RE = re.compile(r"\s*\[\d+(?:\s*,\s*\d+)*\]")


def load_questions():
    with open(QUESTIONS_FILE) as f:
        return json.load(f)


def sql_ground_truth(question):
    # questions that need the database have a reference query - run it so the
    # expected number always matches whatever is in the warehouse right now
    sql = question.get("reference_sql")
    if not sql:
        return ""

    result = Warehouse(settings.warehouse_db).run_sql(sql)
    if not result["rows"]:
        return "Correct value from the database: no rows.\n"

    lines = []
    for row in result["rows"][:10]:
        pairs = [f"{col} = {val}" for col, val in zip(result["columns"], row)]
        lines.append("- " + ", ".join(pairs))
    return "Correct value from the database:\n" + "\n".join(lines) + "\n"


async def judge(question, answer, truth, model):
    # small judges (qwen 7b) read "47 [5, 7]" as three numbers, so drop the citations first
    clean_answer = CITATION_RE.sub("", answer).strip() or "(empty)"

    prompt = JUDGE_PROMPT.format(
        question=question["question"],
        reference=question["reference"],
        truth=truth,
        answer=clean_answer,
    )
    # plenty of room - thinking models (gemini 2.5) use part of this before they answer
    try:
        message = await llm.complete(
            [{"role": "user", "content": prompt}], model=model, json_mode=True, temperature=0.0, max_tokens=2000
        )
    except Exception as e:
        # don't throw away the answer just because the judge is down - `--rejudge` can grade it later
        return 0, f"judge failed ({type(e).__name__}), run --rejudge later"

    raw = message.content or ""
    result = llm.extract_json(raw)

    try:
        score = int(result.get("score", 0))
    except (TypeError, ValueError):
        score = 0
    score = max(0, min(score, 5))

    reason = result.get("reason", "")
    if score == 0 and not reason:
        # show what the judge actually said so it's easy to see what went wrong
        if raw.strip():
            reason = f"couldn't parse the judge's output: {raw.strip()[:150]!r}"
        else:
            reason = "judge returned an empty response"
    return score, reason


async def get_answer(events):
    text = ""
    stats = {}
    async for event in events:
        if event.type == "token":
            text += event.data["text"]
        elif event.type == "done":
            stats = event.data
        elif event.type == "error":
            print("    error:", event.data.get("message"))
    return text, stats


async def run_all(model, judge_model, only):
    from app.services import Services  # slow import, only needed when we actually run

    questions = [q for q in load_questions() if not only or q["id"] in only]

    services = Services()
    await services.start()

    results = []
    try:
        for q in questions:
            print(f"\n[{q['id']}] {q['question']}")
            truth = sql_ground_truth(q)

            for mode in ["rag", "agentic"]:
                start = time.time()
                if mode == "rag":
                    events = services.rag.stream(q["question"], model=model)
                else:
                    # new session every time so memory from one question doesn't leak into the next
                    session = f"eval-{uuid.uuid4().hex[:8]}"
                    events = services.agent.stream(q["question"], session_id=session, user_id="eval", model=model)

                answer, stats = await get_answer(events)
                seconds = round(time.time() - start, 1)
                score, reason = await judge(q, answer, truth, judge_model)
                usage = stats.get("usage", {})

                results.append({
                    "id": q["id"],
                    "question": q["question"],
                    "mode": mode,
                    "model": model,
                    "needs": q.get("needs", []),
                    "score": score,
                    "reason": reason,
                    "latency_s": seconds,
                    "tokens": usage.get("total_tokens"),
                    "llm_calls": usage.get("llm_calls"),
                    "tool_calls": stats.get("tool_calls"),
                    "answer": answer,
                })
                print(f"  {mode:<8} score={score}  {seconds}s  tokens={usage.get('total_tokens')}  {reason}")

            # save as we go, so a crash halfway through doesn't lose the slow agentic runs
            RESULTS_JSON.write_text(json.dumps(results, indent=2))
    finally:
        await services.close()

    return results


async def rejudge(judge_model, only):
    if not RESULTS_JSON.exists():
        raise SystemExit("eval/results.json not found - run the eval once first")

    results = json.loads(RESULTS_JSON.read_text())
    questions = {q["id"]: q for q in load_questions()}

    for row in results:
        q = questions.get(row["id"])
        if q is None or (only and row["id"] not in only):
            continue
        old_score = row.get("score")
        row["score"], row["reason"] = await judge(q, row.get("answer", ""), sql_ground_truth(q), judge_model)
        print(f"{row['id']:<22} {row['mode']:<8} {old_score} -> {row['score']}  {row['reason']}")

    return results


def average(rows, key):
    values = [r[key] or 0 for r in rows]
    return sum(values) / len(values) if values else 0


def save_results(results, model, judge_model):
    RESULTS_JSON.write_text(json.dumps(results, indent=2))

    rag = [r for r in results if r["mode"] == "rag"]
    agentic = [r for r in results if r["mode"] == "agentic"]
    num_questions = len({r["id"] for r in results})

    md = []
    md.append("# Classic RAG vs Agentic RAG")
    md.append("")
    md.append(f"Answer model: `{model}`, judge: `{judge_model}`, questions: {num_questions}")
    md.append("")
    md.append("| Pipeline | Avg score (1-5) | Avg latency (s) | Avg tokens |")
    md.append("|---|---|---|---|")
    for name, rows in [("Classic RAG", rag), ("Agentic RAG", agentic)]:
        if rows:
            md.append(
                f"| {name} | {average(rows, 'score'):.2f} | {average(rows, 'latency_s'):.1f} "
                f"| {average(rows, 'tokens'):.0f} |"
            )

    md.append("")
    md.append("| Question | Needs | RAG | Agentic | Judge notes (agentic) |")
    md.append("|---|---|---|---|---|")
    for qid in dict.fromkeys(r["id"] for r in results):  # keeps question order
        rag_row = next((r for r in rag if r["id"] == qid), {})
        agent_row = next((r for r in agentic if r["id"] == qid), {})
        needs = ", ".join(agent_row.get("needs") or rag_row.get("needs") or [])
        md.append(
            f"| {qid} | {needs} | {rag_row.get('score', '-')} | {agent_row.get('score', '-')} "
            f"| {agent_row.get('reason', '')} |"
        )

    report = "\n".join(md) + "\n"
    RESULTS_MD.write_text(report)
    print("\n" + report)


def main():
    parser = argparse.ArgumentParser(description="Compare classic RAG and agentic RAG")
    parser.add_argument("--model", default=settings.default_model, help="model that answers the questions")
    parser.add_argument("--judge-model", help="model that grades the answers (default: same as --model)")
    parser.add_argument("--only", default="", help="comma separated question ids, e.g. pto,incident_tickets")
    parser.add_argument("--rejudge", action="store_true", help="re-grade saved answers without rerunning")
    args = parser.parse_args()

    judge_model = args.judge_model or args.model
    only = {x.strip() for x in args.only.split(",") if x.strip()}

    if args.rejudge:
        results = asyncio.run(rejudge(judge_model, only))
        model = results[0].get("model", args.model) if results else args.model
    else:
        results = asyncio.run(run_all(args.model, judge_model, only))
        model = args.model

    save_results(results, model, judge_model)


if __name__ == "__main__":
    main()
