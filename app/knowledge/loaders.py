"""
Loaders for each kind of source: PDF, Word, markdown/text, code, CSV, JSON and URLs.
Every document gets a `source` (shown in citations) and a `source_type`.
"""

import csv
import json
import logging
from pathlib import Path

from app.knowledge.types import Document

log = logging.getLogger(__name__)

TEXT_EXTENSIONS = {".md", ".markdown", ".txt", ".rst"}
CODE_EXTENSIONS = {
    ".py", ".js", ".ts", ".tsx", ".jsx", ".java", ".go", ".rs", ".rb", ".php",
    ".c", ".cpp", ".h", ".cs", ".kt", ".swift", ".sql", ".sh", ".yaml", ".yml", ".toml",
}
CSV_ROWS_PER_DOC = 25


def source_name(path, root):
    if root:
        try:
            return path.resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            pass
    return path.name


def load_text(path, source):
    text = path.read_text(encoding="utf-8", errors="ignore")
    # first non-empty line works fine as a title for markdown files
    title = path.stem
    for line in text.splitlines():
        if line.strip():
            title = line.lstrip("# ").strip()
            break
    return [Document(text, {"source": source, "source_type": "doc", "title": title[:120]})]


def load_code(path, source):
    text = path.read_text(encoding="utf-8", errors="ignore")
    header = f"File: {source}\nLanguage: {path.suffix.lstrip('.')}\n\n"
    return [Document(header + text, {"source": source, "source_type": "code", "title": path.name})]


def load_pdf(path, source):
    from pypdf import PdfReader

    docs = []
    for page_num, page in enumerate(PdfReader(str(path)).pages, start=1):
        text = (page.extract_text() or "").strip()
        if text:
            meta = {"source": source, "source_type": "pdf", "page": page_num, "title": path.stem}
            docs.append(Document(text, meta))
    return docs


def load_docx(path, source):
    import docx

    document = docx.Document(str(path))
    parts = [p.text for p in document.paragraphs if p.text.strip()]
    for table in document.tables:
        for row in table.rows:
            parts.append(" | ".join(cell.text.strip() for cell in row.cells))
    return [Document("\n".join(parts), {"source": source, "source_type": "doc", "title": path.stem})]


def load_csv(path, source):
    # rows become "column: value" lines, 25 rows per document
    docs = []
    with open(path, newline="", encoding="utf-8", errors="ignore") as f:
        reader = csv.DictReader(f)
        columns = ", ".join(reader.fieldnames or [])
        batch = []
        first_row = 1

        for i, row in enumerate(reader, start=1):
            batch.append("; ".join(f"{k}: {v}" for k, v in row.items()))
            if len(batch) == CSV_ROWS_PER_DOC:
                header = f"Table {source}, rows {first_row}-{i}. Columns: {columns}\n"
                docs.append(Document(header + "\n".join(batch), {"source": source, "source_type": "table"}))
                batch = []
                first_row = i + 1

        if batch:
            last_row = first_row + len(batch) - 1
            header = f"Table {source}, rows {first_row}-{last_row}. Columns: {columns}\n"
            docs.append(Document(header + "\n".join(batch), {"source": source, "source_type": "table"}))
    return docs


def load_json(path, source):
    data = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
    return [Document(json.dumps(data, indent=2, ensure_ascii=False), {"source": source, "source_type": "api"})]


LOADERS = {".pdf": load_pdf, ".docx": load_docx, ".csv": load_csv, ".json": load_json}
for ext in TEXT_EXTENSIONS:
    LOADERS[ext] = load_text
for ext in CODE_EXTENSIONS:
    LOADERS[ext] = load_code


def load_file(path, root=None):
    loader = LOADERS.get(path.suffix.lower())
    if not loader:
        return []
    try:
        return loader(path, source_name(path, root))
    except Exception as e:
        # don't let one broken file stop the whole ingest
        log.warning("failed to load %s: %s", path, e)
        return []


def load_directory(root):
    docs = []
    for path in sorted(Path(root).rglob("*")):
        if path.is_file() and not any(part.startswith(".") for part in path.parts):
            docs.extend(load_file(path, root))
    return docs


def load_url(url):
    import httpx

    response = httpx.get(url, timeout=20, follow_redirects=True, headers={"User-Agent": "agentic-rag-studio/1.0"})
    response.raise_for_status()

    if "json" in response.headers.get("content-type", ""):
        text = json.dumps(response.json(), indent=2, ensure_ascii=False)
        return [Document(text, {"source": url, "source_type": "api", "title": url})]

    from app.tools.web import html_to_text

    title, text = html_to_text(response.text)
    return [Document(text, {"source": url, "source_type": "web", "title": title or url})]
