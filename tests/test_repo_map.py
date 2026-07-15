import pytest

pytest.importorskip("tree_sitter_language_pack", reason="tree-sitter pack not installed")

from engine.context import build_focus_context
from engine.parsing import parse_project
from engine.repo_map import render_repo_map

AUTH_SERVICE = '''\
class AuthInterface:
    def login(self, user):
        raise NotImplementedError


class BaseAuth(AuthInterface):
    def login(self, user):
        return f"logged in {user}"
'''

MAIN = """\
from src.auth_service import BaseAuth


def app():
    auth = BaseAuth()
    return auth.login("alice")
"""


@pytest.fixture()
def project(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "auth_service.py").write_text(AUTH_SERVICE, encoding="utf-8")
    (tmp_path / "main.py").write_text(MAIN, encoding="utf-8")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "junk.py").write_text("class Junk: pass", encoding="utf-8")
    return tmp_path


def test_parse_extracts_classes_functions_and_bases(project):
    symbols = parse_project(project, ["python"])
    names = {(s.name, s.kind) for s in symbols}
    assert ("AuthInterface", "class") in names
    assert ("BaseAuth", "class") in names
    assert ("app", "def") in names
    base_auth = next(s for s in symbols if s.name == "BaseAuth")
    assert base_auth.bases == ["AuthInterface"]
    methods = [s for s in symbols if s.name == "login"]
    assert {m.parent for m in methods} == {"AuthInterface", "BaseAuth"}
    assert not any(s.name == "Junk" for s in symbols), "skip dirs must be honored"


def test_repo_map_rendering(project):
    text = render_repo_map(parse_project(project, ["python"]))
    assert "src/auth_service.py" in text
    assert "class BaseAuth(AuthInterface)" in text
    assert "def app" in text


def test_focus_context_includes_deps_and_usages(project):
    symbols = parse_project(project, ["python"])
    context = build_focus_context(project, ["python"], symbols, ["BaseAuth"])
    # requested symbol body
    assert "class BaseAuth(AuthInterface)" in context
    # dependency fetch pulled the interface
    assert "class AuthInterface" in context
    # usage site in main.py
    assert "main.py" in context and "auth = BaseAuth()" in context


def test_focus_resolves_related_module_tags(project):
    symbols = parse_project(project, ["python"])
    context = build_focus_context(
        project, ["python"], symbols, ["src/auth_service.py:BaseAuth"]
    )
    assert "class BaseAuth" in context
