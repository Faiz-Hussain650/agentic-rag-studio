"""
Index documents into the knowledge base.

    python -m app.knowledge.ingest                       # everything in data/docs
    python -m app.knowledge.ingest ~/papers report.pdf   # specific files / folders
    python -m app.knowledge.ingest --url https://example.com/page
    python -m app.knowledge.ingest --reset               # wipe the index first

Stop the server before running this and start it again afterwards - Chroma
expects one writer at a time and the server keeps its own in-memory index.
"""

import argparse
import logging
import shutil
import time
from collections import Counter
from pathlib import Path

from app.config import settings
from app.knowledge.chunker import chunk_documents
from app.knowledge.loaders import load_directory, load_file, load_url

log = logging.getLogger("ingest")


def ingest(paths, urls, reset=False):
    from app.knowledge.vector_store import VectorStore

    if reset and settings.chroma_path.exists():
        shutil.rmtree(settings.chroma_path)
        log.info("removed old index at %s", settings.chroma_path)

    docs = []
    for path in paths:
        path = Path(path).expanduser()
        if path.is_dir():
            docs += load_directory(path)
        elif path.is_file():
            docs += load_file(path, path.parent)
        else:
            log.warning("path not found: %s", path)

    for url in urls:
        try:
            docs += load_url(url)
        except Exception as e:
            log.warning("couldn't fetch %s: %s", url, e)

    if not docs:
        log.warning("nothing to ingest")
        return 0

    chunks = chunk_documents(docs, settings.chunk_size, settings.chunk_overlap)
    store = VectorStore(settings.chroma_path)

    # re-ingesting a file should replace its old chunks, not add to them
    for source in {c.source for c in chunks}:
        store.delete_source(source)

    start = time.time()
    store.upsert(chunks)

    types = Counter(c.metadata.get("source_type", "doc") for c in chunks)
    type_summary = ", ".join(f"{t}={n}" for t, n in sorted(types.items()))
    log.info(
        "indexed %d chunks from %d documents in %.1fs (%s), collection now has %d chunks",
        len(chunks), len(docs), time.time() - start, type_summary, store.count(),
    )
    return len(chunks)


def main():
    parser = argparse.ArgumentParser(description="Index documents into the knowledge base")
    parser.add_argument("paths", nargs="*", help="files or folders (default: data/docs)")
    parser.add_argument("--url", action="append", default=[], help="a web page or JSON API to ingest")
    parser.add_argument("--reset", action="store_true", help="delete the existing index first")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    paths = args.paths
    if not paths and not args.url:
        paths = [settings.docs_dir]
    ingest(paths, args.url, reset=args.reset)


if __name__ == "__main__":
    main()
