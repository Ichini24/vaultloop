from app.obsidian.frontmatter import parse_frontmatter
from app.obsidian.vault import Vault
from app.settings import ProjectConfig


def make_project():
    return ProjectConfig(
        id="alpha",
        name="Project Alpha",
        vault_subdir="Alpha",
        code_path="/projects/alpha",
    )


def test_write_implementation_record(tmp_path):
    vault = Vault(tmp_path)
    path = vault.write_implementation_record(
        make_project(),
        parent_task="Implement OAuth2",
        related_modules=["src/auth.py", "src/main.py"],
        status="tested_and_verified",
        body="## What was built\n\nOAuth2 flow.",
    )
    assert path.exists()
    assert path.parent.name == "Agent Records"
    meta, body = parse_frontmatter(path.read_text(encoding="utf-8"))
    assert meta["type"] == "implementation_record"
    assert meta["project_id"] == "alpha"
    assert meta["parent_task"] == "Implement OAuth2"
    assert meta["related_modules"] == ["src/auth.py", "src/main.py"]
    assert "OAuth2 flow." in body


def test_atomic_write_replaces_content(tmp_path):
    vault = Vault(tmp_path)
    target = tmp_path / "Alpha" / "note.md"
    vault.atomic_write(target, "v1")
    vault.atomic_write(target, "v2")
    assert target.read_text(encoding="utf-8") == "v2"
    assert not list(tmp_path.rglob("*.tmp"))
