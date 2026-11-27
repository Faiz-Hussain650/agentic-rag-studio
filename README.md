# Agentic RAG Studio

I built this to understand the difference between normal RAG and agentic RAG, by building both and testing them on the same questions.

You ask a question in a chat app and can see both approaches answer it side by side. For the agentic version you can watch every step it takes: the plan it makes, which agents it calls, what tools they use, and where each part of the answer came from.

Everything runs locally with Ollama. No API keys needed.

## The idea

**Classic RAG** searches the documents once, gives the top results to the LLM, and the LLM answers. It's fast and cheap, but it can only answer from what that one search finds.

**Agentic RAG** works more like a manager with a small team. An "aggregator" agent:

1. checks its memory (the recent chat, and facts it saved about you before)
2. makes a plan
3. sends tasks to specialist agents, at the same time
4. looks at what came back and asks follow-up questions if something is missing
5. writes the final answer with sources

The specialist agents get their data through MCP servers:

- **Local data agent**: searches internal documents (markdown, PDF, code)
- **Web search agent**: searches the internet
- **Cloud data agent**: runs SQL on a database (SQLite here, standing in for a cloud data warehouse)

## Example

The project comes with data for a made-up company called Nimbus Robotics: an employee handbook, a product catalog, an incident report, a security policy PDF, some code, and a database of orders and support tickets.

Some questions need more than one source, like this one:

> How many battery-related support tickets were filed for the firmware version blamed in the March 2026 postmortem?

To answer it, you first have to read the incident report to find the firmware version (4.2.1), and then count the tickets for that version in the database. Classic RAG can't do that. The agent can.

## Results

Run on my MacBook Air with qwen2.5:7b through Ollama. The answers were graded by gemini-2.5-flash.

| | Avg score (1-5) | Avg time | Avg tokens |
|---|---|---|---|
| Classic RAG | 3.5 | 7.8s | 706 |
| Agentic RAG | 5.0 | 99s | 9,264 |

| Question | Classic RAG | Agentic RAG |
|---|---|---|
| PTO policy for new employees (one document) | 5 | 5 |
| Battery tickets for the firmware in the postmortem (document + database) | 2, couldn't find the count | 5, found 47 |

What this shows:

- For simple questions both work, and classic RAG is about 7 times faster.
- For questions that need two sources, only the agent gets it right.
- The agent is a lot slower and uses about 10 times more tokens.

So the agent is worth it for hard questions but wasteful for easy ones. The next thing I want to add is a router that sends easy questions to classic RAG automatically.

These numbers are from 2 of the 6 test questions. I still need to run the full set.

## How to run it

You need Python 3.11 or newer, and [Ollama](https://ollama.com).

1. Download a model (any model that supports tool calling works):

```bash
ollama pull qwen2.5:7b
```

2. Get the code and install the packages:

```bash
git clone https://github.com/<your-username>/agentic-rag-studio.git
cd agentic-rag-studio
python3 -m venv .venv
source .venv/bin/activate        # on Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
```

3. Build the demo data. This creates the database and indexes the documents. The first time, it also downloads a small embedding model.

```bash
python -m scripts.bootstrap
```

4. Start the app:

```bash
uvicorn app.main:app --reload
```

5. Open http://localhost:8000

Ollama needs to be running while you use it.

There's also a Dockerfile if you prefer: `docker compose up --build`

## Using it

- The buttons at the top switch between **Classic RAG**, **Agentic RAG** and **Compare** (both at once).
- Click one of the example questions, or type your own.
- The panel on the right shows what the agent is doing, step by step.
- Click "sources" under an answer to see where it came from.
- The **Memory** button shows what the agent has remembered about you.

With a 7B model running locally, each agentic answer takes around 30 to 90 seconds.

## Using a cloud model instead

Add an API key to `.env` and add the model to `MODELS`:

```
OPENAI_API_KEY=sk-...
MODELS=ollama_chat/qwen2.5:7b,openai/gpt-4.1-mini
```

Restart the app and choose the model from the dropdown. Bigger models are much better at planning than a 7B one.

## Adding your own documents

Stop the app, then run:

```bash
python -m app.knowledge.ingest path/to/your/folder
```

It works with PDF, Word, markdown, text, CSV, JSON and code files. You can also add a web page with `--url https://...`. Start the app again afterwards.

## Running the evaluation

```bash
python -m eval.run_eval
```

This runs every question in `eval/questions.json` through both pipelines and uses an LLM to score the answers. Results are saved to `eval/results.md`.

Some other options:

```bash
python -m eval.run_eval --only pto,incident_tickets   # only some questions
python -m eval.run_eval --judge-model <model>         # use a different model to grade
python -m eval.run_eval --rejudge                     # grade again without re-running the questions
```

## Tests

```bash
python -m pytest
```

## How it's built

- **FastAPI** backend that streams each step to the browser as it happens
- Plain **HTML, CSS and JavaScript** frontend, no build step
- **LiteLLM**, so the same code works with Ollama, OpenAI, Claude and Gemini
- **ChromaDB** for vector search, using a small local embedding model
- **BM25** keyword search, written from scratch, combined with the vector search using reciprocal rank fusion. Vector search is good at meaning ("time off" finds "vacation"), keyword search is good at exact things like "4.2.1".
- The official **MCP Python SDK** for the three servers
- **SQLite** for the demo database. The SQL the agent writes runs on a read-only connection, and only SELECT queries are allowed.

## Project layout

```
app/
  main.py            web server
  llm.py             all the LLM calls
  knowledge/         loading documents, chunking, search
  rag/pipeline.py    classic RAG
  agentic/           aggregator agent, sub-agents, memory, MCP client
  mcp_servers/       the three MCP servers
  tools/             database, web search and S3 code used by the servers
  static/            the frontend
data/docs/           sample documents
scripts/             setup scripts
eval/                test questions and the evaluation script
tests/               tests
```

## The MCP servers

The three servers are normal MCP servers, so other apps like Claude Desktop can use them too. There's an example config in `docs/claude_desktop_config.example.json`.

| Server | Tools |
|---|---|
| local-data | search_knowledge_base, list_sources, read_document |
| web-search | web_search, fetch_page |
| cloud-engine | list_tables, describe_table, run_sql (plus S3 tools if `S3_BUCKET` is set) |

## Things I want to add

- [ ] Send easy questions to classic RAG automatically
- [ ] Re-rank search results before sending them to the LLM
- [ ] Check the answer against its sources before showing it
- [ ] Run the full eval and compare bigger models

## License

MIT
