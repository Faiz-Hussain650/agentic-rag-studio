"""
First-time setup: create the demo warehouse and index the sample docs.

    python -m scripts.bootstrap           # skips whatever already exists
    python -m scripts.bootstrap --force   # rebuild both
"""

import argparse
import logging

from app.config import settings
from app.knowledge.ingest import ingest
from scripts import seed_warehouse


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true", help="rebuild the warehouse and the index")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    if args.force or not settings.warehouse_db.exists():
        seed_warehouse.main()
    else:
        print(f"Warehouse already exists at {settings.warehouse_db}")

    from app.knowledge.vector_store import VectorStore

    if args.force or VectorStore(settings.chroma_path).count() == 0:
        print("Indexing sample documents (first run downloads a small embedding model)...")
        ingest([settings.docs_dir], [], reset=args.force)
    else:
        print("Knowledge base already indexed, use --force to rebuild")


if __name__ == "__main__":
    main()
