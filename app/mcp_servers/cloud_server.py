"""
MCP server for structured data: the SQL warehouse, plus S3 documents if
S3_BUCKET is set.

    python -m app.mcp_servers.cloud_server
"""

import logging

from app.config import settings
from app.mcp_servers._compat import MCPServer, setup_logging, to_json
from app.tools.warehouse import Warehouse

setup_logging(settings.log_level)
log = logging.getLogger("cloud-engine")

server = MCPServer(
    "cloud-engine",
    instructions="Query the company's analytics warehouse (orders, products, customers, support tickets) with read-only SQL.",
)
warehouse = Warehouse(settings.warehouse_db)


@server.tool()
def list_tables() -> str:
    """List warehouse tables with row counts."""
    return to_json({"tables": warehouse.list_tables()})


@server.tool()
def describe_table(table: str) -> str:
    """Show a table's columns, types and three sample rows. Call this before writing SQL against a table."""
    return to_json(warehouse.describe_table(table))


@server.tool()
def run_sql(sql: str) -> str:
    """Run ONE read-only SQLite SELECT query and return columns and rows (max 200).

    Aggregate in SQL (SUM, COUNT, GROUP BY) instead of pulling raw rows.
    Dates are 'YYYY-MM-DD' strings, so BETWEEN and strftime() work.
    """
    result = warehouse.run_sql(sql)
    result["source"] = "warehouse.sqlite3"
    return to_json(result)


# S3 tools are only registered if a bucket is configured
if settings.s3_bucket:
    try:
        from app.tools.cloud_storage import S3Documents

        s3 = S3Documents(settings.s3_bucket, settings.s3_prefix)

        @server.tool()
        def list_cloud_documents(prefix: str = "", limit: int = 50) -> str:
            """List documents stored in the company's S3 bucket."""
            return to_json({"bucket": settings.s3_bucket, "objects": s3.list_objects(prefix, limit)})

        @server.tool()
        def read_cloud_document(key: str, max_chars: int = 8000) -> str:
            """Read a text or PDF document from S3 by key."""
            doc = s3.read_object(key, max_chars)
            result = {
                "source": f"s3://{settings.s3_bucket}/{key}",
                "citation": key,
                "source_type": "cloud",
                "content": doc["content"],
            }
            return to_json({"results": [result]})

        log.info("S3 tools enabled for bucket %s", settings.s3_bucket)
    except Exception as e:
        log.warning("S3 tools disabled: %s", e)


if __name__ == "__main__":
    server.run()
