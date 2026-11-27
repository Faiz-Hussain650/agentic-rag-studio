"""
Builds the demo warehouse (SQLite) for the made-up company Nimbus Robotics.
Fixed random seed, so every run gives the same numbers.

    python -m scripts.seed_warehouse
"""

import random
import sqlite3
from datetime import date, timedelta

from app.config import settings

PRODUCTS = [
    # sku, name, category, list_price
    ("AR1", "Atlas-R1", "Autonomous Mobile Robot", 38000),
    ("AR2", "Atlas-R2", "Autonomous Mobile Robot", 64000),
    ("HC1", "Hermes-C1", "Collaborative Robot Arm", 29500),
    ("IV1", "Iris-V", "Vision Inspection System", 18500),
    ("DS1", "Dock Station", "Charging Infrastructure", 4200),
]
PRODUCT_WEIGHTS = [0.24, 0.22, 0.22, 0.17, 0.15]

REGIONS = ["North America", "EMEA", "APAC", "LATAM"]
INDUSTRIES = ["Logistics", "Automotive", "Food & Beverage", "Pharma", "Retail", "Electronics"]
NAME_PARTS_A = ["Blue", "Iron", "Summit", "Harbor", "Vertex", "Polar", "Crescent", "Granite", "Swift", "Cedar",
                "Atlas", "Nova", "Prairie", "Delta", "Orbit"]
NAME_PARTS_B = ["Logistics", "Foods", "Motors", "Pharma", "Retail Group", "Electronics", "Distribution",
                "Manufacturing", "Supply Co", "Industries"]

TICKET_CATEGORIES = ["navigation", "connectivity", "hardware", "software", "battery", "other"]
FIRMWARE_BY_PRODUCT = {
    "AR1": ["4.1.0", "4.1.3", "4.2.2"],
    "AR2": ["4.1.0", "4.1.3", "4.2.2"],
    "HC1": ["2.8.0", "2.9.1"],
    "IV1": ["1.4.0", "1.5.2"],
    "DS1": ["0.9.4"],
}

START = date(2025, 1, 1)
END = date(2026, 9, 30)

# matches the incident in data/docs/postmortem_2026_03_battery_drain.md
INCIDENT_START = date(2026, 3, 3)
INCIDENT_END = date(2026, 3, 17)


def random_day(rng, start=START, end=END):
    return start + timedelta(days=rng.randint(0, (end - start).days))


def build(conn):
    rng = random.Random(42)
    cur = conn.cursor()

    cur.executescript(
        """
        DROP TABLE IF EXISTS products;
        DROP TABLE IF EXISTS customers;
        DROP TABLE IF EXISTS orders;
        DROP TABLE IF EXISTS support_tickets;

        CREATE TABLE products (
            sku TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            category TEXT NOT NULL,
            list_price REAL NOT NULL
        );
        CREATE TABLE customers (
            customer_id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            region TEXT NOT NULL,
            industry TEXT NOT NULL,
            signup_date TEXT NOT NULL
        );
        CREATE TABLE orders (
            order_id INTEGER PRIMARY KEY,
            customer_id INTEGER NOT NULL REFERENCES customers(customer_id),
            sku TEXT NOT NULL REFERENCES products(sku),
            order_date TEXT NOT NULL,
            quantity INTEGER NOT NULL,
            unit_price REAL NOT NULL
        );
        CREATE TABLE support_tickets (
            ticket_id INTEGER PRIMARY KEY,
            customer_id INTEGER NOT NULL REFERENCES customers(customer_id),
            sku TEXT NOT NULL REFERENCES products(sku),
            category TEXT NOT NULL,
            severity TEXT NOT NULL,
            firmware_version TEXT NOT NULL,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL,
            resolved_at TEXT
        );
        """
    )

    cur.executemany("INSERT INTO products VALUES (?, ?, ?, ?)", PRODUCTS)

    customers = []
    used_names = set()
    for customer_id in range(1, 61):
        while True:
            name = f"{rng.choice(NAME_PARTS_A)} {rng.choice(NAME_PARTS_B)}"
            if name not in used_names:
                used_names.add(name)
                break
        customers.append(
            (customer_id, name, rng.choice(REGIONS), rng.choice(INDUSTRIES),
             random_day(rng, date(2023, 1, 1), date(2025, 6, 30)).isoformat())
        )
    cur.executemany("INSERT INTO customers VALUES (?, ?, ?, ?, ?)", customers)

    prices = {sku: price for sku, _, _, price in PRODUCTS}
    orders = []
    for order_id in range(1, 951):
        sku = rng.choices([p[0] for p in PRODUCTS], weights=PRODUCT_WEIGHTS)[0]
        quantity = rng.randint(1, 12) if sku == "DS1" else rng.randint(1, 6)
        discount = rng.choice([1.0, 1.0, 0.95, 0.92, 0.9, 0.85])
        orders.append(
            (order_id, rng.randint(1, 60), sku, random_day(rng).isoformat(), quantity,
             round(prices[sku] * discount, 2))
        )
    cur.executemany("INSERT INTO orders VALUES (?, ?, ?, ?, ?, ?)", orders)

    tickets = []
    ticket_id = 1

    def add_ticket(sku, category, firmware, created, severity=None):
        nonlocal ticket_id
        severity = severity or rng.choices(["low", "medium", "high", "critical"], weights=[4, 4, 2, 1])[0]
        resolved = created + timedelta(days=rng.randint(0, 14))
        open_ticket = created > END - timedelta(days=20) and rng.random() < 0.6
        tickets.append(
            (ticket_id, rng.randint(1, 60), sku, category, severity, firmware,
             "open" if open_ticket else "resolved", created.isoformat(),
             None if open_ticket else resolved.isoformat())
        )
        ticket_id += 1

    # normal day-to-day tickets across all products
    for _ in range(520):
        sku = rng.choice([p[0] for p in PRODUCTS])
        category = rng.choices(TICKET_CATEGORIES, weights=[5, 4, 4, 4, 2, 2])[0]
        add_ticket(sku, category, rng.choice(FIRMWARE_BY_PRODUCT[sku]), random_day(rng))

    # the battery drain incident - firmware 4.2.1 on the Atlas robots
    for _ in range(47):
        sku = rng.choices(["AR2", "AR1"], weights=[4, 1])[0]
        created = random_day(rng, INCIDENT_START, INCIDENT_END + timedelta(days=4))
        add_ticket(sku, "battery", "4.2.1", created, rng.choice(["high", "critical", "high", "medium"]))

    # some non-battery 4.2.1 tickets too, so the agent actually has to filter by category
    for _ in range(9):
        sku = rng.choice(["AR1", "AR2"])
        add_ticket(sku, rng.choice(["navigation", "connectivity", "software"]), "4.2.1",
                   random_day(rng, INCIDENT_START, INCIDENT_END))

    cur.executemany("INSERT INTO support_tickets VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", tickets)
    conn.commit()


def main():
    path = settings.warehouse_db
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as conn:
        build(conn)
        counts = {
            table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("products", "customers", "orders", "support_tickets")
        }
    print(f"Warehouse written to {path}: {counts}")


if __name__ == "__main__":
    main()
