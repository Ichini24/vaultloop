# Getting Started

This guide takes you from a clean machine to your first completed pipeline run.

## 1. Prerequisites

| Requirement | Why |
|---|---|
| Docker + Docker Compose v2 | everything runs in containers |
| [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html) | GPU passthrough for the Ollama container |
| GPU with ~12GB VRAM | Gemma 2 9B Q4 (~6GB) + embeddings + context headroom |
| An Obsidian vault | one subfolder per project; the system reads it and writes records into it |
| (optional) Anthropic / Google API keys | only for stages you route to `claude` / `gemini` |

Verify GPU passthrough works before anything else:

```bash
docker run --rm --gpus all nvidia/cuda:12.4.1-base-ubuntu22.04 nvidia-smi
```

## 2. Configure

```bash
cp .env.example .env
```

Edit `.env`:

- `VAULT_DIR` — absolute host path of your Obsidian vault's root (the folder
  you created the vault in, e.g. `/home/user/projects_vault`). One vault holds
  all projects; each project lives in a subfolder of it named by its
  `vault_subdir` (see [configuration.md](configuration.md#how-vault_dir-relates-to-projects)).
- `PROJECTS_DIR` — absolute host path of the directory that *contains* your
  code repositories (each repo becomes `/projects/<repo-dir>` inside the
  containers).
- `ANTHROPIC_API_KEY` / `GEMINI_API_KEY` — set the ones your routing uses.

Edit `config/config.yaml` and register your first project:

```yaml
projects:
  - id: my_app                      # stable id used everywhere
    name: "My App"
    description: "One sentence used in LLM prompts."
    vault_subdir: "MyApp"           # folder inside your vault
    code_path: "/projects/my-app"   # container path = /projects/<repo dir name>
    languages: ["python"]
    test_command: "pytest -x -q"
```

See [configuration.md](configuration.md) for every option, including model routing.

## 3. Start the stack

```bash
docker compose up -d --build
./scripts/pull_models.sh        # pulls gemma2:9b-instruct-q4_K_M + nomic-embed-text
```

First build takes a few minutes; the model pull downloads ~6GB.

Check that everything is healthy:

```bash
curl -s localhost:8080/health          # orchestrator -> {"status":"ok"}
docker compose ps                      # all services Up
```

## 4. Initialize your project

Open the UI at **http://localhost:8501**, go to **Projects**, expand your
project, and click **"Index vault + code"**. This:

1. chunks every markdown note in the project's vault folder and stores
   embeddings in ChromaDB;
2. parses the codebase with tree-sitter and builds the Repo Map.

(You can skip this if you start your first run with the *"Initialize project
first"* checkbox — see below.)

**Onboarding an existing codebase?** Click **"Onboard codebase"** instead: on
top of indexing, the agent analyzes the repo and writes a wikilinked *codebase
map* (an overview note + one note per functional area) into
`<vault_subdir>/Agent Records/Codebase Map/`, giving Chat and the planner
context from day one. See the
[user guide](user-guide.md#the-projects-view) for details.

## 5. First run

Go to **Pipeline**, pick your project, and choose an input:

- **Write a prompt** — type what you want done ("Add CSV export to the report
  module"), or a kick-off brief for a brand-new project. Tick *"Initialize
  project first"* if you skipped step 4.
- **Paste transcript** — paste meeting notes/transcript text.
- **Upload audio** — `.mp3`/`.wav`/`.m4a`/`.ogg`/`.flac`; Whisper transcribes it.

Click **Start run**. Within a minute the run appears below with status
✋ **awaiting_approval**.

## 6. The approval gate

Expand the run. You'll see the generated task table — this is the
human-in-the-loop gate; **nothing touches your code before you approve**.
Edit titles/descriptions, delete rows, add rows, then click
**Approve & continue**.

The pipeline then plans micro-tasks, retrieves context, generates code, runs
your test command (retrying on failures up to 3 times per micro-task), and
finally writes an implementation record into
`<vault>/<project>/Agent Records/`.

## 7. Afterwards

- Review the code changes in your repo (`git diff`) and commit what you accept.
- The new Obsidian record is already indexed — the next run and the **Chat**
  view can use it immediately.
- Ask questions in **Chat**: "What's the status of the auth module?"

If something misbehaves, see [troubleshooting.md](troubleshooting.md).

Want the GPU box in the closet and your code/vault on the laptop? See
[remote-hosting.md](remote-hosting.md) for the client ↔ host setup.
