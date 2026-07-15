# Remote Hosting (client ↔ host)

Run the heavy stack (GPU, models, DBs) on one machine — "the host" — and work
from another — "the client" — that keeps the source of truth locally: your
code repo and your Obsidian vault.

```
CLIENT (laptop)                          HOST (GPU box)
  code repo (git)      ── push code ──►    /projects/<repo>     (host copy)
  Obsidian vault       ── push vault ─►    /vault/<subdir>      (host copy)
                                             │
  browser / topt CLI   ──── REST ─────►    orchestrator :8080 ── LangGraph,
                                             Ollama (GPU), Claude/Gemini,
                                             ChromaDB, Whisper, code engine
                                             │
  git diff, Obsidian   ◄─ pull code ───    generated code
                       ◄─ pull vault ──    Agent Records (+ full copy on demand)
```

The host runs **exactly the normal one-machine stack** — same
`docker-compose.yml`, same `.env`, same `config/config.yaml` — with its own
`VAULT_DIR` and `PROJECTS_DIR`. Those host directories *are* the "copy on the
host": everything the pipeline reads and writes lives there, and the sync API
moves files between them and any client.

## 1. Host setup

Normal [getting started](getting-started.md) setup, plus:

1. Set a token in the host's `.env` — **required before exposing the port**:

   ```bash
   API_TOKEN=$(openssl rand -hex 32)
   ```

   With `API_TOKEN` set, every endpoint except `/health` requires
   `Authorization: Bearer <token>` (the bundled UI and `topt` send it
   automatically).

2. Make port **8080** (orchestrator API) reachable from the client — and
   **8501** too if clients should use the host's web UI. Prefer a private
   network (Tailscale/WireGuard) or an SSH tunnel
   (`ssh -L 8080:localhost:8080 host`) over exposing ports to the open
   internet; the token is an access control, not a substitute for TLS.

3. For each project, register it in the host's `config/config.yaml` as usual.
   `code_path` / `vault_subdir` point at the *host* copies; they may start
   empty — the first client push creates them.

## 2. Client setup

You need Python 3 with `requests`, and the `scripts/topt` CLI from this repo:

```bash
export TOPT_URL=http://gpu-box:8080     # or the tunnel/tailnet address
export TOPT_TOKEN=<the API_TOKEN>
scripts/topt projects                   # smoke test: lists registered projects
```

For the web UI, either open the host's `http://gpu-box:8501`, or run the UI
locally against the remote API:

```bash
ORCHESTRATOR_URL=http://gpu-box:8080 API_TOKEN=$TOPT_TOKEN \
  docker compose -f docker-compose.client.yml up -d     # UI on localhost:8501
```

The UI does everything except file sync (a browser can't read your local
folders) — pushing/pulling code and notes is `topt`'s job.

## 3. The working loop

```bash
# 1. replicate your local state to the host
topt push code  my_app ~/work/my-app            # .git/caches never travel
topt push vault my_app ~/projects_vault/MyApp   # reindexes automatically

# 2. initialize / onboard (first time only)
topt onboard my_app          # or: topt index my_app

# 3. run the pipeline — the approval gate works exactly as on one machine
topt run my_app --prompt "Add CSV export to the report module"
topt status <run_id> --watch
topt approve <run_id>                    # or edit: --tasks edited.json
                                         # (or approve in the web UI)

# 4. bring the results home
topt pull code  my_app ~/work/my-app     # review with git diff, commit locally
topt pull vault my_app ~/projects_vault/MyApp   # Agent Records only (default)

# anytime
topt chat my_app "What's the status of the auth module?"
```

Notes on sync semantics:

- **Push/pull never touch `.git`**, virtualenvs, `node_modules`, caches, or
  `.obsidian` — history and app state stay where they are. Keep the repo under
  git on the client; `topt pull code` then behaves like a colleague's
  uncommitted changes appearing in your working tree.
- **`topt pull vault` defaults to `Agent Records/` only**, so notes you
  authored locally are never overwritten by an older host copy. Use `--full`
  when you actually want the host's complete project folder (see below).
- `--delete` turns a push/pull into a mirror (removes destination files that
  don't exist at the source). Without it, sync only adds/overwrites.
- Pushing vault reindexes the project automatically; pushing code rebuilds the
  AST index. No extra "index" step needed after a push.
- Uploads are whole-tree snapshots held in memory — fine for typical repos and
  vaults; for multi-GB trees use rsync/ssh to the host's `PROJECTS_DIR`
  instead.

## 4. Copies, backup, and moving a project to a client

- **The host copy** of a project is just two folders: `PROJECTS_DIR/<repo>`
  and `VAULT_DIR/<vault_subdir>`. They persist on the host between client
  sessions — a client can disconnect and any other authorized client can pick
  up by pulling them.
- **To materialize a project on a fresh client**:

  ```bash
  topt pull code  my_app ~/work/my-app
  topt pull vault my_app ~/projects_vault/MyApp --full
  ```

  Then `git init` (or add a remote) for the code, and open the vault in
  Obsidian.
- **The databases are derived data.** ChromaDB holds embeddings of the vault,
  the code engine's cache holds parse results, and `checkpoints.sqlite` /
  `runs.json` hold pipeline run state. None of them are needed to move a
  project — after pulling code + vault to a machine that runs its own stack,
  one **Index vault + code** (or `topt index`) rebuilds retrieval from
  scratch. Remember the embedding model must match or a reindex is required
  anyway.
- **Full-fidelity host backup** (including run history and vectors) is a
  Docker-volume backup, e.g.:

  ```bash
  docker run --rm -v task_optimizer_system_orchestrator_data:/v \
    -v "$PWD":/backup alpine tar czf /backup/orchestrator_data.tar.gz -C /v .
  # same for chroma_data and code_engine_data
  ```

## 5. Concurrency caveat

The host is single-tenant per project: last push wins, and the vault
file-watcher indexes whatever is on the host's disk. If two clients work on
the same project simultaneously they will overwrite each other — coordinate
through git (code) and pull before push (vault), exactly as you would with any
shared working copy.
