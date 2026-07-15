from app.rag.chunking import MAX_CHUNK_CHARS, chunk_markdown

DOC = """\
Intro paragraph about the project that is long enough to keep.

## Architecture Decisions

We decided to migrate the database to PostgreSQL next week because of scaling.

### Migration steps

1. Snapshot the current DB and verify the backup restores cleanly.
2. Run the schema migration in a staging environment first.

## Open Questions

Should we keep the read replicas during the migration window or not?

```python
# heading inside a code block must not split chunks
def f():
    return 1
```
"""


def make_chunks(body=DOC, **overrides):
    kwargs = dict(
        project_id="alpha",
        project_name="Project Alpha",
        source_file="Alpha/May 12 Meeting.md",
        title="May 12 Meeting",
        frontmatter={"type": "meeting_transcript", "related_modules": ["src/db.py:Session"]},
        mtime=1234,
    )
    kwargs.update(overrides)
    return chunk_markdown(body, **kwargs)


def test_chunks_split_on_headers_with_context_prefix():
    chunks = make_chunks()
    texts = [c.text for c in chunks]
    assert any(
        t.startswith("[Project Alpha > May 12 Meeting > Architecture Decisions]:") for t in texts
    )
    assert any("Architecture Decisions > Migration steps]" in t for t in texts)
    # PostgreSQL sentence carries its header context
    pg = next(t for t in texts if "PostgreSQL" in t)
    assert "Architecture Decisions" in pg


def test_metadata_propagates_for_hybrid_search():
    chunk = make_chunks()[0]
    assert chunk.metadata["project_id"] == "alpha"
    assert chunk.metadata["doc_type"] == "meeting_transcript"
    assert chunk.metadata["source_file"] == "Alpha/May 12 Meeting.md"
    assert chunk.metadata["related_modules"] == "src/db.py:Session"
    assert chunk.metadata["date_modified"] == 1234


def test_heading_inside_code_block_does_not_split():
    chunks = make_chunks()
    code_chunk = next(t for t in (c.text for c in chunks) if "def f():" in t)
    assert "# heading inside a code block" in code_chunk


def test_large_sections_are_split():
    big = "## Big\n\n" + "\n\n".join(f"paragraph {i} " + "x" * 500 for i in range(20))
    chunks = make_chunks(body=big)
    assert len(chunks) > 1
    assert all(len(c.text) <= MAX_CHUNK_CHARS + 200 for c in chunks)


def test_chunk_ids_are_stable():
    a = make_chunks()
    b = make_chunks()
    assert [c.id for c in a] == [c.id for c in b]
