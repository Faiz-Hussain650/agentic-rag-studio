# Classic RAG vs Agentic RAG

Answer model: `ollama_chat/qwen2.5:7b`, judge: `gemini/gemini-2.5-flash`, questions: 2

| Pipeline | Avg score (1-5) | Avg latency (s) | Avg tokens |
|---|---|---|---|
| Classic RAG | 3.50 | 7.8 | 706 |
| Agentic RAG | 5.00 | 99.0 | 9264 |

| Question | Needs | RAG | Agentic | Judge notes (agentic) |
|---|---|---|---|---|
| pto | docs | 5 | 5 | The answer correctly states that new employees get 15 PTO days in their first year and that up to 5 unused days can roll over and must be used by March 31. |
| incident_tickets | docs, sql | 2 | 5 | The answer correctly identifies both the number of support tickets (47) and the firmware version (4.2.1) as requested by the question. |
