"""Request/response schemas for the orchestrator API."""

from __future__ import annotations

from pydantic import BaseModel, Field, model_validator


class StartRunRequest(BaseModel):
    """Start a run from either a meeting transcript or a direct user prompt.

    Exactly one of `transcript` / `prompt` must be provided. Set `bootstrap`
    to initialize the project first (vault index + repo map) — useful when
    kicking off a brand-new project from a prompt alone.
    """

    project_id: str
    transcript: str | None = None
    prompt: str | None = None
    bootstrap: bool = False

    @model_validator(mode="after")
    def _exactly_one_input(self):
        provided = [v for v in (self.transcript, self.prompt) if v and v.strip()]
        if len(provided) != 1:
            raise ValueError("provide exactly one of 'transcript' or 'prompt'")
        return self


class TaskItem(BaseModel):
    title: str
    description: str = ""


class ApproveRequest(BaseModel):
    tasks: list[TaskItem]


class ChatRequest(BaseModel):
    project_id: str
    question: str = Field(min_length=1)


class ChatResponse(BaseModel):
    answer: str
    sources: list[str]
