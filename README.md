# Task Optimizer System

A local-first, closed-loop agentic system for personal knowledge management and
automated task execution, built to the spec from the architecture design
dialogue ("Modular Agentic Workflow Orchestrator").

It ingests meeting recordings, transcripts, or direct prompts, generates tasks
(with a mandatory human approval gate), retrieves context from your Obsidian
vault and codebase, writes and tests code, and writes implementation records
back into Obsidian so every later run has more context. Runs on a single
machine with a 12GB-VRAM GPU — or [split client/host](docs/remote-hosting.md),
with the GPU stack on one box and your code + vault on another.

**Documentation:**
[Getting started](docs/getting-started.md) ·
[User guide](docs/user-guide.md) ·
[Configuration](docs/configuration.md) ·
[Architecture](docs/architecture.md) ·
[API reference](docs/api.md) ·
[Remote hosting](docs/remote-hosting.md) ·
[Troubleshooting](docs/troubleshooting.md)
· For AI agents working on this repo: [CLAUDE.md](CLAUDE.md)

```
 audio/.md ──► Whisper (CPU) ─┐
 transcript ──────────────────┤
                              ▼
                    ┌────────────────────┐    routing per stage (config.yaml)
                    │  Orchestrator      │    ┌──────────────────────────────┐
                    │  FastAPI+LangGraph │───►│ local_gemma (Ollama, GPU)    │
                    │  state machine     │    │ claude      (Anthropic API)  │
                    └───┬──────┬─────┬───┘    │ gemini      (Google API)     │
                        │      │     │        └──────────────────────────────┘
        Obsidian vault ◄┘      │     └► Code Engine (CPU): tree-sitter AST,
        + ChromaDB (RAG,       │        Repo Map, module-focus, test runner
        hybrid search)         ▼
                        Streamlit UI: HITL approval, pipeline view, project chat
```

## The pipeline (LangGraph state machine)

| Node | What it does |
|---|---|
| `ingest` | Audio → Whisper transcript; raw transcripts and direct prompts pass through |
| `generate_tasks` | LLM extracts tasks from the transcript — or forms them from your prompt/brief when the run was started with one |
| `human_approval` | **Graph interrupts.** You review/edit/approve tasks in the UI |
| `plan_tasks` | LLM decomposes approved tasks into ordered micro-tasks (sees the Repo Map) |
| `retrieve_context` | Hybrid search over the vault (strict `project_id` filter + semantic) → `related_modules` tags → Repo-Map symbol selection → AST dependency fetch (bodies, base classes, usages) |
| `execute` | Worker LLM writes full file contents; Code Engine applies them |
| `run_tests` | Code Engine runs the project's test command. Fail → loop back to `execute` with the error log (`test_fixing` stage), up to `max_test_retries` |
| `finalize_task` | Records the outcome; advances to the next micro-task |
| `knowledge_sync` | Rebuilds the Repo Map, LLM writes an implementation record (YAML frontmatter incl. `related_modules`) into `<project>/Agent Records/`, indexes it immediately |

State is checkpointed to SQLite, so runs survive restarts and can wait at the
approval gate indefinitely.

## Requirements

- Docker + Docker Compose
- [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html) (for the Ollama container)
- ~12GB VRAM (Gemma 2 9B Q4 ≈ 5.5–6GB; embeddings <1GB; Whisper runs on CPU)
- API keys only for the providers your routing actually uses

## Setup

```bash
cp .env.example .env         # set VAULT_DIR, PROJECTS_DIR, API keys
$EDITOR config/config.yaml   # register your projects + choose model routing

docker compose up -d --build
./scripts/pull_models.sh     # pulls gemma2:9b-instruct-q4_K_M + nomic-embed-text
```

Open the UI at **http://localhost:8501** (orchestrator API: http://localhost:8080/docs).

Then, per project: **Projects → "Index vault + code"** to build the vector index
and the Repo Map (do this once when adding a project; the vault is afterwards
kept in sync by a file watcher, and the Repo Map is refreshed after every run).

## Configuration

`config/config.yaml`:

- `models:` — model aliases (`local_gemma` / `claude` / `gemini`) with provider + model id.
- `routing:` — which alias handles each stage: `task_generation`,
  `task_planning`, `code_generation`, `test_fixing`, `knowledge_sync`, `chat`.
- `projects:` — id, name, `vault_subdir` (folder inside your vault),
  `code_path` (path inside the containers, i.e. `/projects/<repo>`),
  `languages`, `test_command`.
- `pipeline:` — `max_test_retries`, `top_k_notes`, `max_code_symbols`.

## Usage

1. **Pipeline** view → pick a project → choose an input → *Start run*:
   - **Write a prompt** — type a task brief or a new-project kick-off directly,
     no transcript/recording needed. Tick *"Initialize project first"* to have
     the system index the vault and build the repo map before planning (the
     right choice when kicking off a freshly registered project).
   - **Paste transcript** — extract tasks from a meeting transcript.
   - **Upload audio** — same, but transcribed by Whisper first.
2. When the run reaches the gate (status ✋ `awaiting_approval`), expand it,
   edit the generated task table, and *Approve & continue*.
3. Watch micro-task progress; when done, the implementation records appear in
   your vault under `<project>/Agent Records/`.
4. **Chat** view → ask anything about a project ("What's the status of the auth
   module?"). Answers are grounded in the vault + Repo Map with sources cited.

## Data-safety model (from the design dialogue)

- The agent **never edits user-authored notes** — it only creates new records
  under `Agent Records/`, written atomically.
- Use Obsidian's built-in **File Recovery** core plugin for minute-level text
  history, and (recommended) a **Restic** snapshot job for the whole vault.
- Generated code is applied to your working tree by the Code Engine — keep the
  repos under their own VCS; review diffs before committing.

## Notes & limits

- Test suites run **inside the code-engine container**. Extend
  `code_engine/Dockerfile` with your projects' toolchains (node, go, project
  pip deps…) or the `run_tests` step will fail for missing tools.
- Claude uses the official Anthropic SDK (`claude-opus-4-8`, adaptive thinking,
  streaming); Gemini uses `google-genai`; local models go through Ollama's API.
  Swap models freely in `config.yaml`.
- Ollama keeps at most 2 models loaded (`OLLAMA_MAX_LOADED_MODELS=2`) so Gemma
  + the embedder fit in 12GB.

## Development

```bash
pip install -r requirements-dev.txt
pytest            # 27 tests: chunking, frontmatter, vault writes, JSON parsing,
                  # config validation, tree-sitter repo map/focus, and a full
                  # fake-LLM graph run incl. HITL + retry loop
```

Layout:

```
orchestrator/app/     FastAPI + LangGraph (graph/, llm/, rag/, obsidian/, api/, chat/)
code_engine/engine/   tree-sitter parsing, repo map, focus context, test runner
audio_processor/app/  faster-whisper service
ui/app.py             Streamlit frontend
config/config.yaml    model routing + project registry
tests/                host-runnable test suite
```
