"""
Splits documents into chunks.

Tries to cut on big boundaries first (headings, then paragraphs, lines,
sentences, words) and only goes smaller when a piece is still too long.
Pieces are then packed back together up to chunk_size, with some overlap
so facts that sit on a boundary still show up whole in one chunk.
"""

import hashlib

from app.knowledge.types import Chunk

PROSE_SEPARATORS = ["\n## ", "\n### ", "\n#### ", "\n\n", "\n", ". ", " "]
CODE_SEPARATORS = ["\nclass ", "\ndef ", "\nasync def ", "\n    def ", "\n\n", "\n", " "]
HEADINGS = ("\n# ", "\n## ", "\n### ", "\n#### ")


def split_into_pieces(text, chunk_size, separators):
    if len(text) <= chunk_size:
        return [text]

    for i, sep in enumerate(separators):
        if sep not in text:
            continue

        parts = text.split(sep)
        # put the separator back at the start of each part, so a heading or a
        # "def" line stays with the content under it
        parts = [parts[0]] + [sep + p for p in parts[1:]]

        pieces = []
        for part in parts:
            if not part:
                continue
            if len(part) <= chunk_size:
                pieces.append(part)
            else:
                pieces.extend(split_into_pieces(part, chunk_size, separators[i + 1:]))
        return pieces

    # nothing left to split on, just cut it
    return [text[i:i + chunk_size] for i in range(0, len(text), chunk_size)]


def split_text(text, chunk_size=900, overlap=150, separators=None):
    if overlap >= chunk_size:
        raise ValueError("overlap must be smaller than chunk_size")

    pieces = split_into_pieces(text, chunk_size, separators or PROSE_SEPARATORS)

    chunks = []
    window = []
    window_len = 0

    for piece in pieces:
        starts_section = piece.startswith(HEADINGS)

        if window and (starts_section or window_len + len(piece) > chunk_size):
            chunks.append("".join(window).strip())

            if starts_section:
                # new section -> start clean, no overlap from the previous section
                window, window_len = [], 0

            # keep the tail of the previous chunk as overlap
            while window and (window_len > overlap or window_len + len(piece) > chunk_size):
                window_len -= len(window[0])
                window.pop(0)

        window.append(piece)
        window_len += len(piece)

    if window:
        chunks.append("".join(window).strip())

    return [c for c in chunks if c]


def make_chunk_id(source, page, index):
    return hashlib.sha1(f"{source}|{page}|{index}".encode()).hexdigest()[:20]


def chunk_documents(docs, chunk_size=900, overlap=150):
    chunks = []
    for doc in docs:
        is_code = doc.metadata.get("source_type") == "code"
        separators = CODE_SEPARATORS if is_code else PROSE_SEPARATORS
        title = doc.metadata.get("title") or doc.metadata.get("source", "")
        page = doc.metadata.get("page", "")

        for i, piece in enumerate(split_text(doc.text, chunk_size, overlap, separators)):
            # prefix every chunk with the document title - a paragraph on its own
            # often doesn't say what it's about, which hurts retrieval
            text = piece
            if title and not piece.startswith(f"[{title}]"):
                text = f"[{title}]\n{piece}"

            metadata = {**doc.metadata, "chunk_index": i}
            chunk_id = make_chunk_id(metadata["source"], page, i)
            chunks.append(Chunk(id=chunk_id, text=text, metadata=metadata))
    return chunks
