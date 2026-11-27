import sqlite3

import pytest

from app.tools.warehouse import UnsafeQueryError, Warehouse, validate_sql


@pytest.fixture()
def warehouse(tmp_path):
    path = tmp_path / "wh.sqlite3"
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE orders (id INTEGER, sku TEXT, amount REAL)")
        conn.executemany("INSERT INTO orders VALUES (?, ?, ?)", [(i, "AR2" if i % 2 else "AR1", i * 10.0) for i in range(1, 301)])
    return Warehouse(path)


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM orders",
        "DROP TABLE orders",
        "SELECT 1; DROP TABLE orders",
        "UPDATE orders SET amount = 0",
        "ATTACH DATABASE 'x.db' AS x",
        "PRAGMA writable_schema = 1",
        "",
    ],
)
def test_rejects_non_select(sql):
    with pytest.raises(UnsafeQueryError):
        validate_sql(sql)


def test_allows_select_and_cte():
    assert validate_sql("SELECT 1;") == "SELECT 1"
    assert validate_sql("WITH t AS (SELECT 1) SELECT * FROM t").startswith("WITH")


def test_run_sql_aggregates(warehouse):
    result = warehouse.run_sql("SELECT sku, COUNT(*) AS n FROM orders GROUP BY sku ORDER BY sku")
    assert result["columns"] == ["sku", "n"]
    assert result["rows"] == [["AR1", 150], ["AR2", 150]]


def test_run_sql_caps_rows(warehouse):
    result = warehouse.run_sql("SELECT * FROM orders")
    assert result["row_count"] == 200
    assert result["truncated"] is True


def test_connection_is_read_only_even_if_validation_is_bypassed(warehouse):
    conn = warehouse._connect()
    with pytest.raises(sqlite3.OperationalError):
        conn.execute("DELETE FROM orders")
    conn.close()


def test_describe_and_list(warehouse):
    assert warehouse.list_tables() == [{"table": "orders", "rows": 300}]
    info = warehouse.describe_table("orders")
    assert [c["name"] for c in info["columns"]] == ["id", "sku", "amount"]
    with pytest.raises(ValueError):
        warehouse.describe_table("orders; DROP TABLE orders")
