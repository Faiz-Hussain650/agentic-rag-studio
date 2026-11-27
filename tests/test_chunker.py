from app.knowledge.chunker import chunk_documents, split_text
from app.knowledge.types import Document


def test_short_text_is_single_chunk():
    assert split_text("hello world", chunk_size=100, overlap=10) == ["hello world"]


def test_chunks_respect_size_limit():
    text = "\n\n".join(f"Paragraph {i}. " + "word " * 60 for i in range(20))
    chunks = split_text(text, chunk_size=400, overlap=80)
    assert len(chunks) > 1
    assert all(len(c) <= 400 for c in chunks)


def test_overlap_carries_context_between_chunks():
    sentences = [f"Sentence number {i} is here." for i in range(60)]
    chunks = split_text(" ".join(sentences), chunk_size=200, overlap=60)
    for previous, current in zip(chunks, chunks[1:]):
        tail_words = previous.split()[-3:]
        assert any(word in current for word in tail_words)


def test_markdown_headings_start_new_pieces():
    text = "# Title\nintro\n## Section A\n" + "a " * 300 + "\n## Section B\n" + "b " * 300
    chunks = split_text(text, chunk_size=500, overlap=50)
    assert any(c.startswith("## Section B") for c in chunks)


def test_overlap_must_be_smaller_than_chunk_size():
    try:
        split_text("abc", chunk_size=10, overlap=10)
    except ValueError:
        return
    raise AssertionError("expected ValueError")


def test_chunk_documents_adds_header_and_stable_ids():
    doc = Document("Body text " * 200, {"source": "guide.md", "source_type": "doc", "title": "Guide"})
    first = chunk_documents([doc], chunk_size=300, overlap=50)
    second = chunk_documents([doc], chunk_size=300, overlap=50)
    assert first[0].text.startswith("[Guide]")
    assert [c.id for c in first] == [c.id for c in second]
    assert len({c.id for c in first}) == len(first)
    assert first[1].metadata["chunk_index"] == 1
