# Configuration Reference

Two places configure the system: `.env` (host paths, keys, service knobs) and
`config/config.yaml` (models, routing, pipeline behavior, projects). The
orchestrator reads `config.yaml` at startup — restart it after edits:
`docker compose restart orchestrator`.

## .env

| Variable | Default | Meaning |
|---|---|---|
| `VAULT_DIR` | — (required) | host path of the **root of one Obsidian vault**, mounted at `/vault`. See below. |
| `PROJECTS_DIR` | — (required) | host path containing your code repos, mounted at `/projects` |
| `ANTHROPIC_API_KEY` | empty | needed only if any stage routes to `claude` |
| `GEMINI_API_KEY` | empty | needed only if any stage routes to `gemini` |
| `WHISPER_MODEL` | `small` | faster-whisper model — see [Whisper](#whisper-audio-transcription) below |
| `WHISPER_DEVICE` | `cpu` | `cpu` / `cuda` / `auto`; keep `cpu` so the GPU stays free for Gemma |
| `WHISPER_COMPUTE` | `int8` | faster-whisper compute type — see [Whisper](#whisper-audio-transcription) below |
| `WATCH_VAULT` | `1` | `0` disables the background vault file-watcher |
| `API_TOKEN` | empty | when set, the whole API (except `/health`) requires `Authorization: Bearer <token>`. **Set it before exposing port 8080 to a network** — see [remote-hosting.md](remote-hosting.md). The bundled UI picks it up automatically. |

### How `VAULT_DIR` relates to projects

`VAULT_DIR` is the vault itself — the folder you created in Obsidian (e.g.
`/home/user/projects_vault`, the directory containing the hidden `.obsidian/`
folder). **One vault serves all projects.** Each project gets a subfolder
inside it, and you tell the system which one via the project's `vault_subdir`
in `config.yaml`:

```
/home/user/projects_vault/          <- VAULT_DIR (mounted at /vault)
├── .obsidian/
├── MyApp/                          <- vault_subdir: "MyApp"
│   ├── Design.md                   <- your notes (read-only to the agent)
│   └── Agent Records/              <- created by the system on first record
└── OtherProject/                   <- vault_subdir: "OtherProject"
```

The service does **not** create project subfolders up front. Create them in
Obsidian yourself (recommended, so you can drop notes in before the first
run), or let the system create `<subdir>/Agent Records/` automatically the
first time it writes an implementation record. A missing subfolder is not an
error — indexing just finds zero notes, which is normal for a fresh project
started from a kick-off prompt.

Retrieval is isolated per project (hard `project_id` filter in the vector
store), so projects sharing one vault never see each other's notes.

### Whisper (audio transcription)

The `audio-processor` service runs [faster-whisper](https://github.com/SYSTRAN/faster-whisper)
on CPU and is only used for the **Upload audio** input mode. It's configured
entirely from `.env`; the model is downloaded automatically on first use and
cached in the `whisper_models` volume.

**`WHISPER_MODEL`** — any faster-whisper model name:

| Model | Size (int8) | Speed | Notes |
|---|---|---|---|
| `tiny` / `tiny.en` | ~40 MB | fastest | rough; OK for clean, slow speech |
| `base` / `base.en` | ~75 MB | ~2–3× faster than `small` | decent for clear meeting audio |
| `small` / `small.en` | ~250 MB | **default** | good accuracy/speed balance on CPU |
| `medium` / `medium.en` | ~750 MB | slow on CPU | noticeably better on accents/noise |
| `large-v3` | ~1.5 GB | very slow on CPU | best accuracy; only practical on GPU |
| `large-v3-turbo` | ~800 MB | ~4× faster than `large-v3` | near-large accuracy; usable on CPU |
| `distil-large-v3`, `distil-small.en`, … | varies | fast | distilled variants, English-leaning |

The `.en` variants are English-only and slightly better/faster for English
audio; the plain variants auto-detect the language (the detected language is
returned with the transcript).

**`WHISPER_DEVICE`** — `cpu` (default), `cuda`, or `auto`. Keep `cpu`: the
12GB VRAM budget is reserved for Gemma + embeddings, and transcription is a
one-shot step at the start of a run, so CPU latency is acceptable. Only switch
to `cuda` if you have spare VRAM (and add a GPU reservation to the
`audio-processor` service in `docker-compose.yml`).

**`WHISPER_COMPUTE`** — the CTranslate2 compute type. Valid values depend on
the device:

| Device | Recommended | Also valid |
|---|---|---|
| `cpu` | `int8` (default; fastest, minimal accuracy loss) | `int8_float32`, `float32` |
| `cuda` | `float16` | `int8_float16`, `int8`, `bfloat16`, `float32` |

If transcription is your bottleneck, the practical ladder is:
`small` → `base` (faster) or `small` → `large-v3-turbo` (more accurate,
still CPU-viable).

## config.yaml

### `models` — the model registry

Aliases that stages route to. Add as many as you like.

```yaml
models:
  local_gemma:
    provider: ollama          # ollama | anthropic | gemini
    model: "gemma2:9b-instruct-q4_K_M"
  claude:
    provider: anthropic
    model: "claude-opus-4-8"
  gemini:
    provider: gemini
    model: "gemini-2.5-pro"
```

Provider notes:

- **ollama** — any model pulled into the Ollama container
  (`docker compose exec ollama ollama pull <model>`). Watch the VRAM budget:
  the compose file lets Ollama keep 2 models loaded (chat + embeddings).
- **anthropic** — official SDK, streaming, adaptive thinking. Requires
  `ANTHROPIC_API_KEY`.
- **gemini** — `google-genai` SDK. Requires `GEMINI_API_KEY`.

### `routing` — stage → model

Every stage must map to a key of `models` (validated at startup):

| Stage | Runs when | Suggested routing |
|---|---|---|
| `task_generation` | transcript/prompt → high-level tasks | local is fine |
| `task_planning` | tasks → micro-tasks; repo-map symbol selection | local is fine |
| `code_generation` | writing the code | strongest model you have |
| `test_fixing` | repairing code after failing tests | same as code_generation |
| `knowledge_sync` | writing the Obsidian implementation record | local is fine |
| `chat` | the project Q&A view | local is fine |
| `project_onboarding` | **Onboard codebase**: existing repo → codebase-map notes | a strong model pays off (it reads real code) |

### `embedding`

```yaml
embedding:
  provider: ollama
  model: "nomic-embed-text"
```

Changing the embedding model invalidates the vector index — re-run
**Index vault + code** for every project afterwards.

### `pipeline`

| Key | Default | Meaning |
|---|---|---|
| `max_test_retries` | 3 | code-gen attempts per micro-task before recording a failure and moving on |
| `top_k_notes` | 5 | Obsidian chunks retrieved per micro-task / chat question |
| `max_code_symbols` | 8 | symbols pulled from the Repo Map per micro-task |
| `max_onboarding_notes` | 12 | max codebase-map notes generated by **Onboard codebase** |

### `projects`

```yaml
projects:
  - id: my_app                     # stable id; used in the API, vector store, and UI
    name: "My App"                 # shown in prompts and the UI
    description: "One-liner fed to the LLM prompts."
    vault_subdir: "MyApp"          # folder inside VAULT_DIR; the retrieval boundary
    code_path: "/projects/my-app"  # container path: /projects/<repo dir name>
    languages: ["python"]          # python, javascript, typescript, go, rust, java
    test_command: "pytest -x -q"   # run inside the code-engine container, cwd = code_path
```

**About `test_command`:** it executes inside the `code-engine` container, so
the container must have the toolchain your tests need. `pytest` is
pre-installed; for anything else (node, go, project-specific pip packages),
extend `code_engine/Dockerfile` and rebuild (`docker compose build code-engine`).

## VRAM budgeting

The 12GB budget from the original design:

| Component | Where | ~VRAM |
|---|---|---|
| Gemma 2 9B Q4_K_M | Ollama (GPU) | 5.5–6 GB |
| nomic-embed-text | Ollama (GPU) | < 1 GB |
| context / KV cache | Ollama (GPU) | 2–4 GB |
| Whisper | CPU | 0 |
| tree-sitter / tests | CPU | 0 |

If you hit OOM: use a smaller Gemma quant, lower `num_ctx` (in
`orchestrator/app/llm/providers.py`), or set `OLLAMA_MAX_LOADED_MODELS=1` in
`docker-compose.yml` (embeddings will then swap in and out).

## Service ports

| Service | Host port | Purpose |
|---|---|---|
| UI (Streamlit) | 8501 | the web interface |
| Orchestrator API | 8080 | REST API (`/docs` for OpenAPI) |
| ChromaDB | 8001 | vector store (debugging only) |
| Ollama | 11434 | local inference (debugging only) |
