# API Reference

The orchestrator exposes a REST API at **http://localhost:8080** (interactive
OpenAPI docs at `/docs`). The UI is a thin client of this API — everything the
UI does, you can script.

**Authentication:** open by default (local single-machine setup). If the
`API_TOKEN` env var is set on the orchestrator, every endpoint except
`/health` requires `Authorization: Bearer <token>` and returns `401`
otherwise. Set it whenever the port is reachable from other machines — see
[remote-hosting.md](remote-hosting.md).

## Runs (the pipeline)

### `POST /runs` — start a run from text

Body (exactly one of `transcript` / `prompt` is required):

```json
{
  "project_id": "my_app",
  "prompt": "Add CSV export to the report module",
  "bootstrap": false
}
```

| Field | Type | Meaning |
|---|---|---|
| `project_id` | str | a project id from `config.yaml` |
| `transcript` | str? | meeting transcript → tasks are *extracted* from it |
| `prompt` | str? | direct brief / kick-off → tasks are *formed* from it |
| `bootstrap` | bool | index the vault + build the Repo Map before planning |

Returns `{"run_id": "...", "status": "running"}`. `404` unknown project,
`422` when both or neither text inputs are given.

### `POST /runs/audio` — start a run from a recording

`multipart/form-data`: `project_id` (form field), `file` (audio upload).
The file is stored and transcribed by Whisper inside the pipeline.

### `GET /runs` — list runs

Returns the registry, newest first:

```json
[{"run_id": "ab12cd34ef56", "project_id": "my_app", "source": "prompt",
  "status": "awaiting_approval", "created": "2026-07-08T11:20:00", "error": null}]
```

Statuses: `running`, `awaiting_approval`, `completed`,
`completed_with_failures`, `failed`.

### `GET /runs/{run_id}` — run detail

Registry record plus the live LangGraph state snapshot:

```json
{
  "run_id": "ab12cd34ef56",
  "status": "awaiting_approval",
  "awaiting_approval": true,
  "state": {
    "tasks": [{"title": "...", "description": "..."}],
    "micro_tasks": [...],
    "completed": [{"title": "...", "tests_passed": true, "files": ["src/x.py"],
                    "summary": "...", "test_output_tail": "..."}],
    "record_paths": ["/vault/MyApp/Agent Records/2026....md"]
  }
}
```

### `POST /runs/{run_id}/approve` — the HITL gate

Send the (possibly edited) task list; the pipeline resumes with exactly these
tasks:

```json
{"tasks": [{"title": "Add CSV export", "description": "..."}]}
```

`409` if the run is not waiting at the gate; `422` on an empty task list.

## Chat

### `POST /chat`

```json
{"project_id": "my_app", "question": "Which files implement authentication?"}
```

Response:

```json
{"answer": "...", "sources": ["MyApp/Agent Records/2026...md", "MyApp/Design.md"]}
```

Grounded in the project's vault chunks + Repo Map; the `chat` routing stage
decides which model answers.

## Projects

### `GET /projects`

The project registry from `config.yaml`.

### `POST /projects/{project_id}/index`

Full re-initialization: reindex the vault folder into ChromaDB and rebuild the
AST index / Repo Map. Returns
`{"vault": {"files": n, "chunks": m}, "code": {"symbols": k, "files": j}}`.

### `POST /projects/{project_id}/onboard`

Onboard an **existing codebase**: rebuild the AST index / Repo Map, have the
`project_onboarding` stage split the code into functional areas, write one
wikilinked note per area plus an overview note into
`<vault_subdir>/Agent Records/Codebase Map/`, then reindex the whole vault
folder. Synchronous; can take several minutes for large repos.

Returns:

```json
{
  "project_id": "my_app",
  "code": {"symbols": 120, "files": 34},
  "vault": {"files": 9, "chunks": 41},
  "notes": ["HTTP API", "Persistence", "My App Overview"],
  "paths": ["/vault/MyApp/Agent Records/Codebase Map/HTTP API.md", "..."]
}
```

`422` when the repo map is empty (wrong `code_path`/`languages`) or the plan
can't be parsed. Safe to re-run: note filenames derive from titles, so the map
is refreshed in place.

### `GET /projects/{project_id}/repo-map`

The current compressed Repo Map as text.

## Sync (client ↔ host file replication)

For remote hosting: move a project's code and vault folder between a client
and the host over HTTP. Bodies and responses are raw **tar.gz** bytes; the
`scripts/topt` CLI wraps all of these. Archives are validated before anything
is written: only regular files, no absolute paths, no `..` traversal, no
symlinks; `.git`, virtualenvs, `node_modules`, caches and `.obsidian` are
never packed, extracted, or deleted. These are user-initiated transfers — the
pipeline itself never calls them.

### `GET /projects/{project_id}/sync/code`

Download the host's code tree for the project. `404` if nothing has been
pushed and the folder doesn't exist.

### `PUT /projects/{project_id}/sync/code?delete=false`

Upload a code tree (tar.gz body) into the project's `code_path`.
`delete=true` mirrors (host files missing from the archive are removed,
excluded dirs kept). The AST index is rebuilt afterwards; returns
`{"files": n, "deleted": m, "code_index": {...}}`.

### `GET /projects/{project_id}/sync/vault?records_only=false`

Download the project's vault folder. `records_only=true` packs just
`Agent Records/` — what a client wants back after runs without risking its
own locally-authored notes.

### `PUT /projects/{project_id}/sync/vault?delete=false&reindex=true`

Upload the project's vault folder (tar.gz body) into `<vault>/<vault_subdir>`.
Reindexes the project into ChromaDB unless `reindex=false`. Returns
`{"files": n, "deleted": m, "vault_index": {...}}`.

`422` on malformed/unsafe archives (nothing is written) and when `code_path`
is not under `/projects`.

## Health

`GET /health` → `{"status": "ok"}` (also on the code engine and audio
processor, on their internal ports).

---

## Internal service APIs

Not exposed on the host by default; documented for debugging/extension.

### Code Engine (`code-engine:8000`)

| Endpoint | Body | Purpose |
|---|---|---|
| `POST /projects/index` | `{root, languages}` | (re)build the AST symbol index |
| `POST /repo-map` | `{root, languages}` | compressed repo map text |
| `POST /context/focus` | `{root, languages, symbols}` | symbol bodies + base classes + usages |
| `POST /workspace/apply` | `{root, files:[{path, content}]}` | write generated files (path-escape protected) |
| `POST /tests/run` | `{root, command}` | run the test command → `{passed, exit_code, output}` |

All `root` values must resolve under `/projects`.

### Audio Processor (`audio-processor:8000`)

| Endpoint | Body | Purpose |
|---|---|---|
| `POST /transcribe` | multipart `file` | → `{text, language, duration}` |

## Scripting example

Start a prompt run, wait for the gate, approve as-is, poll to completion:

```bash
RUN=$(curl -s localhost:8080/runs -H 'content-type: application/json' \
  -d '{"project_id":"my_app","prompt":"Add CSV export"}' | jq -r .run_id)

until [ "$(curl -s localhost:8080/runs/$RUN | jq -r .status)" = awaiting_approval ]; do sleep 3; done

TASKS=$(curl -s localhost:8080/runs/$RUN | jq '{tasks: .state.tasks}')
curl -s localhost:8080/runs/$RUN/approve -H 'content-type: application/json' -d "$TASKS"

watch -n 5 "curl -s localhost:8080/runs/$RUN | jq .status"
```
