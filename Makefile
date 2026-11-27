PYTHON ?= python

.PHONY: install setup run test eval inspect-local inspect-cloud clean

install:
	$(PYTHON) -m pip install -r requirements.txt

setup:
	$(PYTHON) -m scripts.bootstrap

run:
	$(PYTHON) -m uvicorn app.main:app --reload --port 8000

test:
	$(PYTHON) -m pytest

eval:
	$(PYTHON) -m eval.run_eval

# Debug an MCP server interactively with the official MCP Inspector (needs Node.js)
inspect-local:
	npx @modelcontextprotocol/inspector $(PYTHON) -m app.mcp_servers.local_data_server

inspect-cloud:
	npx @modelcontextprotocol/inspector $(PYTHON) -m app.mcp_servers.cloud_server

clean:
	rm -rf data/chroma data/memory data/warehouse.sqlite3
