# Troubleshooting

First stop for any problem: the logs.

```bash
docker compose logs -f orchestrator     # pipeline, routing, indexing
docker compose logs -f code-engine     # parsing, file writes, test runs
docker compose logs -f ollama          # model loading, VRAM
```

## Startup problems

**Orchestrator exits immediately / restarts in a loop.**
Almost always `config/config.yaml`: a routing entry pointing at an unknown
model alias, or invalid YAML. The config is validated at startup and the error
names the bad stage/alias. Fix and `docker compose restart orchestrator`.

**`invalid spec: :/projects` when running compose.**
`VAULT_DIR` / `PROJECTS_DIR` are unset — copy `.env.example` to `.env` and set
both to absolute host paths.

**Ollama container has no GPU.**
`docker compose exec ollama nvidia-smi` should show your card. If not, install
the NVIDIA Container Toolkit and restart the Docker daemon.

## Run problems

**Run fails instantly with a provider/auth error.**
A stage routes to `claude`/`gemini` but the matching API key is missing in
`.env`. Either add the key or reroute the stage to `local_gemma`.

**Run stuck in `running` on the first pipeline step.**
Usually Ollama is still pulling/loading the model. `docker compose exec ollama
ollama list` should show `gemma2:9b-instruct-q4_K_M` and `nomic-embed-text`;
if not, run `./scripts/pull_models.sh`.

**`failed` with "could not extract JSON from model output".**
The stage's model didn't return parseable JSON. Small local models
occasionally do this; retry the run, or route that stage
(`task_generation`/`task_planning`/`code_generation`) to a stronger model.

**Every micro-task ends `tests_failing` with "command not found" in the output.**
The test command runs inside the **code-engine container**, which only ships
python + pytest by default. Extend `code_engine/Dockerfile` with your
toolchain (node, go, project pip deps), then
`docker compose build code-engine && docker compose up -d code-engine`.

**Tests fail because project dependencies are missing.**
Same fix as above — install the project's requirements in the code-engine
image, or point `test_command` at a self-bootstrapping script (e.g.
`./scripts/test.sh` that creates its own venv).

**Run failed mid-way — is my repo in a broken state?**
Possibly: generated files are written before tests run. Check `git status` /
`git diff` in the project repo and revert what you don't want. This is why
repos should always be under version control.

## Retrieval / chat problems

**Chat answers "the context does not contain..." for things that are in your notes.**
- Confirm the notes live under the project's `vault_subdir`.
- Re-run **Projects → Index vault + code** (mandatory after changing the
  embedding model; useful after bulk edits done outside the running watcher).
- Check orchestrator logs for embedding errors (Ollama down / model missing).

**Repo map is empty.**
- `code_path` must be `/projects/<repo-dir-name>` — the path *inside* the
  container, not the host path.
- The project's `languages` list must include the languages actually used.
- Files under `node_modules`, `venv`, `build`, etc. are skipped by design.

**Vault watcher doesn't pick up changes.**
Some network filesystems don't emit inotify events. Set `WATCH_VAULT=0` and
rely on manual indexing, or move the vault to a local disk.

## Performance / VRAM

**Ollama OOMs or answers extremely slowly.**
- Check `nvidia-smi` while a run is active; Gemma Q4 + embeddings + context
  should sit around 7–9 GB.
- Reduce `num_ctx` (in `orchestrator/app/llm/providers.py`), use a smaller
  quant, or set `OLLAMA_MAX_LOADED_MODELS=1` (embed calls will then swap
  models, which is slower but smaller).

**Whisper transcription is slow.**
`WHISPER_MODEL=base` in `.env` is ~2-3x faster than `small` at slightly lower
accuracy. Keep `WHISPER_DEVICE=cpu` unless you have VRAM to spare.

## Resetting state

| What | How |
|---|---|
| all runs + checkpoints | `docker compose stop orchestrator && docker volume rm task_optimizer_system_orchestrator_data && docker compose up -d orchestrator` |
| the vector index | delete + reindex per project via **Projects → Index vault + code** (it fully replaces the project's chunks), or remove the `chroma_data` volume for a hard reset |
| repo-map caches | remove the `code_engine_data` volume (rebuilt on demand) |
