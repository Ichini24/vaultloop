# User Guide

Day-to-day usage of the Task Optimizer System through the Streamlit UI
(http://localhost:8501). For initial setup see
[getting-started.md](getting-started.md).

## The Pipeline view

### Starting runs

Three input modes, all ending in the same reviewed pipeline:

| Mode | When to use | What happens |
|---|---|---|
| **Write a prompt** | you already know what you want done; or you're kicking off a new project | your text is treated as a brief and turned into tasks directly |
| **Paste transcript** | you have meeting notes or a transcript from another tool | tasks are *extracted* from the discussion (decisions, commitments, deadlines) |
| **Upload audio** | you have the recording itself | Whisper transcribes it first, then same as transcript |

The *"Initialize project first"* checkbox (prompt mode) indexes the vault and
builds the Repo Map before planning — use it the first time you run a freshly
registered project.

### Run statuses

| Icon | Status | Meaning |
|---|---|---|
| ⏳ | `running` | pipeline is working (transcribing, planning, coding, testing…) |
| ✋ | `awaiting_approval` | **your turn** — review the task list and approve |
| ✅ | `completed` | all micro-tasks done, all tests passed, records written |
| ⚠️ | `completed_with_failures` | finished, but some micro-tasks never passed tests — check the record and the repo |
| ❌ | `failed` | the pipeline itself errored (the message is shown in the run) |

Runs survive restarts: state is checkpointed to SQLite, so a run can wait at
the approval gate for days.

### The approval gate

Every run pauses after task generation. The task table is fully editable:

- **edit** a title/description to redirect the work;
- **delete** rows for tasks you don't want executed;
- **add** rows for things the model missed.

Only what you approve is planned and executed. There is no way to skip this
gate — that's by design.

### Reading run progress

After approval the run shows:

- a progress bar of completed micro-tasks;
- per micro-task: ✅/❌ test status, a summary of the change, and the files
  written;
- the Obsidian record paths written at the end;
- the source prompt/transcript for reference.

### What the pipeline actually changes

- **Your repo**: generated files are written into the project's working tree
  (full file contents, applied by the Code Engine). Treat them like a
  colleague's uncommitted work — review with `git diff`, then commit or revert.
- **Your vault**: one new note per high-level task under
  `<project>/Agent Records/`, with frontmatter linking it to the touched code
  (`related_modules`). The agent never edits existing notes.

## The Chat view

Pick a project and ask anything about it. Answers are grounded in:

- your Obsidian notes for that project (retrieved by hybrid search — the model
  only sees notes from the selected project), and
- the current Repo Map.

Sources (note paths) are cited under each answer. If the knowledge base doesn't
contain the answer, the assistant says so rather than guessing. Chat history is
kept per project for the browser session.

Good questions: *"What did we decide about the database migration?"*,
*"Which files implement authentication?"*, *"What's still failing tests?"*

## The Projects view

- **Index vault + code** — full re-index of the project's notes and codebase.
  Run it after registering a project, after bulk-editing the vault outside of
  Obsidian, or if retrieval seems stale. (Normal note edits are picked up
  automatically by the file watcher; the Repo Map is refreshed after every run.)
- **Onboard codebase** — for a project that already has code but no notes: the
  agent reads the Repo Map, splits the codebase into functional areas, and
  writes a **codebase map** into your vault — one note per area plus an
  overview note, cross-linked with `[[wikilinks]]` so they show up as a graph
  in Obsidian. Everything lands under `<project>/Agent Records/Codebase Map/`
  (your notes are never touched) and is indexed immediately, so Chat and the
  pipeline can use it as retrieval context. Each note carries
  `related_modules` frontmatter pointing at the code it describes, which is
  exactly what the planner uses to find relevant symbols. Re-running it
  refreshes the map in place (filenames are stable). Which model writes the
  notes is the `project_onboarding` routing stage. Can take a few minutes.
- **Show repo map** — the compressed code overview the planner sees: file paths
  with class/function signatures. Useful to sanity-check that the right
  languages/paths are being parsed.

## Working with the knowledge base

The system gets smarter the more structure your vault has:

- Keep each project's notes inside its `vault_subdir` — that folder is the hard
  retrieval boundary.
- Use headings (`##`/`###`); chunks are split on them and carry their heading
  path as context.
- Optional frontmatter improves retrieval quality:

  ```yaml
  ---
  type: meeting_transcript     # or reference, active_task, ...
  related_modules:
    - "src/auth/service.py:BaseAuth"
  ---
  ```

  `related_modules` tags are how notes point the pipeline at the relevant code.

## Safety model

- Task execution requires explicit human approval — always.
- The agent only *creates* notes (atomically) under `Agent Records/`; it never
  modifies or deletes user notes.
- Recommended backstops: enable Obsidian's **File Recovery** core plugin, and
  snapshot the vault with **Restic** (or similar). Keep code repos under git
  and review generated diffs before committing.
