# Architecture

The system is a **Planner–Worker architecture**: a local model (Gemma via
Ollama) does routing, planning and summarization on your GPU; configurable
worker models (Claude / Gemini / local) do the heavy code generation; all
structural work (parsing, testing, retrieval plumbing) runs on CPU.

## Services

```
                         ┌─────────────────────────────────────────────┐
                         │ orchestrator  (FastAPI + LangGraph)  :8080  │
                         │  - state machine w/ SQLite checkpoints      │
                         │  - model router (stage -> provider)         │
                         │  - vault indexer + file watcher             │
                         └──┬──────┬──────────┬──────────┬─────────┬───┘
        writes records /vault│      │          │          │         │
   ┌──────────────┐          │      │          │          │         │
   │ Obsidian     │◄─────────┘      ▼          ▼          ▼         ▼
   │ vault (host) │           ┌─────────┐ ┌─────────┐ ┌────────┐ ┌─────────────┐
   └──────────────┘           │ ollama  │ │chromadb │ │whisper │ │ code-engine │
                              │ GPU     │ │ :8001   │ │ CPU    │ │ CPU  tree-  │
   ┌──────────────┐           │ Gemma + │ │ vectors │ │ faster-│ │ sitter, repo│
   │ ui :8501     │──────────►│ embeds  │ └─────────┘ │ whisper│ │ map, tests  │
   │ (Streamlit)  │  REST     └─────────┘             └────────┘ └──────┬──────┘
   └──────────────┘                                            /projects│(host repos)
```

| Service | Code | Role |
|---|---|---|
| orchestrator | `orchestrator/app/` | the brain: API, LangGraph pipeline, RAG, routing |
| code-engine | `code_engine/engine/` | AST parsing, Repo Map, focused context, file writes, test runs |
| audio-processor | `audio_processor/app/` | faster-whisper transcription |
| ollama | image | local inference: Gemma 9B Q4 (planner) + nomic-embed-text |
| chromadb | image | vector store for vault chunks |
| ui | `ui/app.py` | Streamlit frontend |

External APIs (Anthropic, Google) are called directly from the orchestrator
when the routing table says so.

The whole stack can also run **remotely** (client ↔ host): the orchestrator
exposes tar.gz sync endpoints (`app/sync_files.py`, user-initiated only — no
LLM output flows through them) so a client machine can replicate its code
repo and vault subfolder to/from the host, plus optional Bearer-token auth
(`API_TOKEN`). The orchestrator mounts `PROJECTS_DIR` at `/projects` for this;
pipeline code writes still go exclusively through the code engine. See
[remote-hosting.md](remote-hosting.md).

## The pipeline (LangGraph state machine)

Defined in `orchestrator/app/graph/workflow.py`; node logic in
`graph/nodes.py`; shared state in `graph/state.py`.

```
START ─► ingest ─► generate_tasks ─►[interrupt]─► human_approval ─► plan_tasks
                                                                        │
        ┌───────────────────────────────────────────────────────────────┘
        ▼
  retrieve_context ─► execute ─► run_tests ──fail & retries left──► execute
        ▲                            │pass / retries exhausted
        │                            ▼
        └──────more micro-tasks── finalize_task ──all done──► knowledge_sync ─► END
```

- **ingest** — audio is sent to Whisper; transcripts and direct user prompts
  pass through.
- **generate_tasks** — two prompt variants: *extraction* (from a meeting
  transcript) or *brief* (from a user prompt / project kick-off).
- **human_approval** — the graph is compiled with
  `interrupt_before=["human_approval"]`; execution stops and the checkpoint
  waits until the API updates `state["tasks"]` and resumes. This is the
  mandatory HITL gate.
- **plan_tasks** — decomposes approved tasks into ordered micro-tasks; the
  planner sees the Repo Map.
- **retrieve_context** — per micro-task:
  1. embed the task, hybrid-search ChromaDB (hard `project_id` filter, then
     cosine similarity, `top_k_notes` results);
  2. collect `related_modules` tags from the retrieved notes;
  3. ask the planner which Repo-Map symbols matter ("module focus");
  4. code-engine dependency fetch: symbol bodies + base classes + usage sites.
- **execute** — worker LLM returns `{"files": [{path, content}], "summary"}`
  (full file contents, never diffs); the code engine writes them into the repo.
  On a retry the `test_fixing` stage gets the failing output instead.
- **run_tests** — the project's `test_command` runs in the code-engine
  container; failure loops back to `execute` up to `max_test_retries`.
- **finalize_task** — records the outcome, advances the index.
- **knowledge_sync** — rebuilds the AST index/Repo Map, writes one
  implementation record per parent task into `Agent Records/` (frontmatter:
  `type`, `project_id`, `parent_task`, `related_modules`, `status`), and
  indexes each record immediately.

State is checkpointed to `/data/checkpoints.sqlite` after every node, so runs
survive restarts and can pause indefinitely at the gate. A lightweight registry
(`/data/runs.json`) tracks run listing and coarse status for the UI.

## The closed loop

The defining property of the system: **output becomes future input.**

```
notes ──chunk+embed──► ChromaDB ──retrieval──► pipeline context
  ▲                                                  │
  └── implementation records (with related_modules) ◄┘
        also: repo map rebuilt after every run
```

`related_modules` frontmatter is the Obsidian↔code bridge: a retrieved record
tells the next run exactly which Repo-Map branches to pull, without any
guessing.

**Onboarding** (`app/onboarding.py`) seeds this loop for a codebase that
predates the system: the `project_onboarding` stage plans functional areas
from the Repo Map, one note per area is written (via `context/focus` code
context) into `Agent Records/Codebase Map/` with `related_modules` frontmatter
and `[[wikilinks]]` to an overview note, and the vault is reindexed. It's a
plain service behind `POST /projects/{id}/onboard` — not a graph run, since it
generates no code and needs no approval gate.

## RAG design

- **Chunking** (`rag/chunking.py`): markdown-aware — split at heading
  boundaries (never mid-thought), each chunk prefixed with
  `[Project > Note > H1 > H2]:` so retrieved fragments are self-describing.
  Code blocks are never split by headings inside them; oversized sections are
  split on paragraph boundaries.
- **Hybrid search** (`rag/store.py`): metadata filter *first*
  (`project_id`, optionally `doc_type`), similarity second — a project can
  never retrieve another project's notes.
- **Freshness** (`rag/indexer.py`): a `watchfiles` watcher reindexes changed
  notes; records written by the pipeline are indexed synchronously.

## Code Engine design

- **Parsing** (`engine/parsing.py`): tree-sitter grammars (via
  `tree-sitter-language-pack`) for python/js/ts/go/rust/java; extracts
  classes/functions/methods with exact line spans, signatures and base classes.
- **Repo Map** (`engine/repo_map.py`): the Aider-style compressed tree — file
  paths + symbol signatures only, small enough for the local planner's context.
- **Module focus** (`engine/context.py`): resolves requested names (symbols,
  `path:Symbol` tags, file paths) to exact AST spans, follows base-class
  dependencies, and greps usage sites with surrounding lines.
- **Safety**: all roots are validated to live under `/projects`; written file
  paths may not escape the project root; tests run with a timeout and capped
  output.

## Model routing

`config.yaml routing:` maps the pipeline stages to model aliases. The router
(`llm/router.py`) lazily constructs one provider per alias:

- `ollama` → HTTP `/api/chat` (num_ctx 8192)
- `anthropic` → official SDK, streaming, adaptive thinking
- `gemini` → `google-genai` SDK

All providers implement one method:
`complete(system, prompt, max_tokens) -> str`. Structured outputs are enforced
by prompt + tolerant JSON extraction (`llm/base.py`).

## Design constraints (from the original spec)

- **12GB VRAM budget** — only Gemma + embeddings on GPU; Whisper, tree-sitter,
  chunking, tests all CPU.
- **Mandatory HITL** — no code is generated from unapproved tasks.
- **Context-pollution defense** — the agent writes only new, atomically-written
  notes under `Agent Records/`; user notes are read-only to it.
- **No Git for the vault** — versioning is delegated to Obsidian File Recovery
  + Restic snapshots (heavy binary data makes git a poor fit).
