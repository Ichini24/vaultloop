# CLAUDE.md — agent orientation for this repo

## What this is

A local-first agentic system ("Task Optimizer") that turns meeting
recordings/transcripts **or direct user prompts** into approved tasks, executes
them against a codebase with a test loop, and writes implementation records
back into an Obsidian vault. Built 2026-07 from a spec the owner designed in a
Gemini dialogue; the human-readable docs live in `docs/` (architecture,
configuration, API, user guide, troubleshooting) — read `docs/architecture.md`
before changing pipeline behavior.

## Hard invariants — do not break these

1. **The HITL gate is mandatory.** The LangGraph is compiled with
   `interrupt_before=["human_approval"]` (`orchestrator/app/graph/workflow.py`).
   Never add a path that generates/applies code from unapproved tasks.
2. **The agent never edits user notes.** LLM-driven vault writes go only
   through `Vault.write_implementation_record` / `atomic_write` into
   `<project>/Agent Records/`. The `/sync/vault` endpoints (`sync_files.py`)
   are user-initiated replication of the user's own files — the pipeline must
   never call them, and no LLM output may flow into them.
3. **12GB VRAM budget.** GPU is reserved for Ollama (Gemma + embeddings).
   Anything new that computes (parsing, chunking, tests, Whisper) must be
   CPU-side.
4. **Project isolation in retrieval.** Every ChromaDB query hard-filters on
   `project_id` (`rag/store.py`). Cross-project retrieval must never happen.
5. **Path safety in the code engine.** All roots validated under `/projects`;
   written paths may not escape the project root (`engine/main.py`). Keep it
   that way for any new endpoint.
6. **Claude calls use the official Anthropic SDK** (streaming, adaptive
   thinking, `claude-opus-4-8` default) — not LiteLLM or OpenAI-compatible
   shims. The dialogue suggested LiteLLM; we deliberately replaced it with
   direct provider adapters (`llm/providers.py`).

## Layout (three separate Python packages — no shared imports)

```
orchestrator/app/     package `app`     — FastAPI + LangGraph brain
  settings.py           config.yaml/env loading; STAGES tuple lives here
  llm/                  base (JSON extraction), providers, router (stage->model)
  graph/                state.py, prompts.py, nodes.py, workflow.py
  rag/                  chunking, embeddings (Ollama), store (Chroma), indexer (+watcher)
  obsidian/             frontmatter parse/render, vault (atomic writes, records)
  clients/              HTTP clients for code-engine and whisper
  api/                  schemas + routes (runs / chat / projects / sync)
  onboarding.py         existing codebase -> wikilinked "Codebase Map" vault notes
  sync_files.py         safe tar pack/extract for client<->host replication
  runs.py               JSON-file run registry (coarse status for the UI)
  main.py               lifespan wiring; everything hangs off app.state;
                        optional Bearer auth when API_TOKEN is set
code_engine/engine/   package `engine`  — CPU tree-sitter service
  parsing.py repo_map.py context.py test_runner.py main.py
audio_processor/app/  faster-whisper FastAPI service
ui/app.py             Streamlit frontend (thin client of orchestrator REST API)
scripts/topt          client CLI for remote hosting (sync + drive the API)
config/config.yaml    model registry + stage routing + project registry
tests/                host-runnable; conftest adds orchestrator/ and code_engine/ to sys.path
```

The orchestrator and code engine communicate only over HTTP; keep it that way
(they're separate containers with different dependency sets).

## Conventions

- **Adding an LLM stage:** add to `STAGES` in `settings.py`, to `routing:` in
  `config/config.yaml`, prompt templates in `graph/prompts.py`, and call
  `router.complete(stage, system=..., prompt=...)`. Startup validation fails if
  routing is incomplete.
- **LLM structured output** is prompt-enforced JSON parsed with
  `extract_json`/`extract_json_list` (`llm/base.py`) — tolerant of fences and
  prose. Code generation returns *full file contents*, never diffs.
- **Graph state** is the `RunState` TypedDict (`graph/state.py`). Nodes return
  partial dicts; conditional edges are methods `route_after_*` on
  `WorkflowNodes`.
- **Run lifecycle:** `POST /runs` → background `_drive_graph` → interrupt →
  registry status `awaiting_approval` → `POST /runs/{id}/approve` does
  `aupdate_state` + `ainvoke(None)` to resume. Checkpoints in
  `/data/checkpoints.sqlite` (thread_id = run_id).
- Chroma metadata values must be scalars — lists (e.g. `related_modules`) are
  comma-joined strings.
- `related_modules` frontmatter tags (`"src/x.py:Symbol"`) are the
  Obsidian↔code bridge; `engine/context.py::_find_symbols` resolves that format.

## Testing

```bash
pip install -r requirements-dev.txt   # or a venv
pytest                                 # ~32 tests, <1s, no services needed
```

- `tests/test_workflow.py` runs the **entire graph** with fake
  router/code-engine/store — extend `FakeRouter` (keyed by stage) when adding
  stages. It asserts the HITL interrupt, the retry loop, and knowledge sync.
- tree-sitter tests skip automatically if the pack isn't installed; workflow
  tests skip without langgraph.
- After changes also run: `python3 -m compileall -q orchestrator code_engine
  audio_processor ui` and `VAULT_DIR=/tmp PROJECTS_DIR=/tmp docker compose config -q`.
- There is no way to run the full stack in a sandbox without a GPU; rely on
  the test suite + compile + compose validation.

## Gotchas

- Both `orchestrator/app` and `audio_processor/app` are packages named `app` —
  they are *different* packages for *different* containers. Tests import the
  orchestrator's; never put both on sys.path.
- `test_command` executes inside the code-engine container; missing toolchains
  are a Dockerfile problem, not a pipeline bug.
- Changing the embedding model invalidates the vector index (needs full
  reindex per project).
- The Streamlit UI talks only to the orchestrator REST API — new features need
  an API endpoint first.
- The orchestrator mounts `/projects` **only for the sync endpoints**; pipeline
  code writes still go exclusively through the code engine's `workspace/apply`
  (which enforces path safety). Don't add orchestrator-side code writes.
