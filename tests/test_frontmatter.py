from app.obsidian.frontmatter import parse_frontmatter, render_frontmatter


def test_roundtrip():
    meta = {
        "type": "implementation_record",
        "project_id": "alpha",
        "related_modules": ["src/auth.py:BaseAuth", "src/auth.py:login()"],
        "status": "tested_and_verified",
    }
    text = render_frontmatter(meta, "# Title\n\nBody text.")
    parsed_meta, body = parse_frontmatter(text)
    assert parsed_meta == meta
    assert body.strip().startswith("# Title")


def test_no_frontmatter():
    meta, body = parse_frontmatter("just a note\nwith lines")
    assert meta == {}
    assert body == "just a note\nwith lines"


def test_unclosed_frontmatter_is_treated_as_body():
    text = "---\ntype: broken\nno closing delimiter"
    meta, body = parse_frontmatter(text)
    assert meta == {}
    assert body == text


def test_invalid_yaml_is_tolerated():
    text = "---\n: [unparseable\n---\nbody"
    meta, body = parse_frontmatter(text)
    assert meta == {}
