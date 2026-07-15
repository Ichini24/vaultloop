import pytest

pytest.importorskip("fastapi", reason="fastapi not installed")

from pydantic import ValidationError

from app.api.schemas import StartRunRequest


def test_prompt_only_is_valid():
    req = StartRunRequest(project_id="alpha", prompt="build the thing", bootstrap=True)
    assert req.prompt == "build the thing"
    assert req.transcript is None
    assert req.bootstrap is True


def test_transcript_only_is_valid():
    req = StartRunRequest(project_id="alpha", transcript="we discussed X")
    assert req.bootstrap is False


def test_both_inputs_rejected():
    with pytest.raises(ValidationError):
        StartRunRequest(project_id="alpha", transcript="a", prompt="b")


def test_neither_input_rejected():
    with pytest.raises(ValidationError):
        StartRunRequest(project_id="alpha")
    with pytest.raises(ValidationError):
        StartRunRequest(project_id="alpha", prompt="   ")
