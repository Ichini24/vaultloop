"""Streamlit UI: pipeline control (with the human-in-the-loop approval gate),
project chat, and project administration."""

from __future__ import annotations

import os

import requests
import streamlit as st

ORCHESTRATOR = os.getenv("ORCHESTRATOR_URL", "http://localhost:8080").rstrip("/")
TOKEN = os.getenv("ORCHESTRATOR_TOKEN", "")

st.set_page_config(page_title="Task Optimizer", page_icon="🧠", layout="wide")


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #

def api(method: str, path: str, **kwargs):
    headers = kwargs.pop("headers", {})
    if TOKEN:
        headers["Authorization"] = f"Bearer {TOKEN}"
    resp = requests.request(
        method, f"{ORCHESTRATOR}{path}",
        timeout=kwargs.pop("timeout", 120), headers=headers, **kwargs,
    )
    resp.raise_for_status()
    return resp.json()


@st.cache_data(ttl=30)
def get_projects() -> list[dict]:
    return api("GET", "/projects")


def project_selector(key: str) -> str | None:
    projects = get_projects()
    if not projects:
        st.warning("No projects configured. Add one to config/config.yaml and restart.")
        return None
    labels = {p["id"]: f"{p['name']} ({p['id']})" for p in projects}
    return st.selectbox("Project", list(labels), format_func=labels.get, key=key)


# --------------------------------------------------------------------------- #
# Pipeline view
# --------------------------------------------------------------------------- #

def render_pipeline():
    st.header("🔁 Pipeline")

    with st.expander("Start a new run", expanded=True):
        project_id = project_selector("run_project")
        if project_id:
            mode = st.radio(
                "Input",
                ["Write a prompt", "Paste transcript", "Upload audio"],
                horizontal=True,
            )
            if mode == "Write a prompt":
                prompt = st.text_area(
                    "Describe what you want done (feature request, project kick-off, rough idea…)",
                    height=180,
                )
                bootstrap = st.checkbox(
                    "Initialize project first (index vault + build repo map) — for new-project kick-offs",
                    value=False,
                )
                if st.button("Start run", type="primary", disabled=not prompt.strip()):
                    out = api(
                        "POST",
                        "/runs",
                        json={"project_id": project_id, "prompt": prompt, "bootstrap": bootstrap},
                    )
                    st.success(f"Run {out['run_id']} started — tasks will appear below for approval.")
            elif mode == "Paste transcript":
                transcript = st.text_area("Meeting transcript", height=220)
                if st.button("Start run", type="primary", disabled=not transcript.strip()):
                    out = api("POST", "/runs", json={"project_id": project_id, "transcript": transcript})
                    st.success(f"Run {out['run_id']} started — tasks will appear below for approval.")
            else:
                audio = st.file_uploader("Meeting recording", type=["mp3", "wav", "m4a", "ogg", "flac"])
                if st.button("Start run", type="primary", disabled=audio is None):
                    out = api(
                        "POST",
                        "/runs/audio",
                        data={"project_id": project_id},
                        files={"file": (audio.name, audio.getvalue())},
                        timeout=600,
                    )
                    st.success(f"Run {out['run_id']} started (transcribing…).")

    st.subheader("Runs")
    if st.button("Refresh"):
        st.rerun()
    runs = api("GET", "/runs")
    if not runs:
        st.info("No runs yet.")
        return

    for run in runs:
        status = run["status"]
        icon = {
            "running": "⏳", "awaiting_approval": "✋", "completed": "✅",
            "completed_with_failures": "⚠️", "failed": "❌",
        }.get(status, "•")
        with st.expander(f"{icon} {run['run_id']} · {run['project_id']} · {status} · {run['created']}"):
            detail = api("GET", f"/runs/{run['run_id']}")
            state = detail.get("state", {})

            if detail.get("awaiting_approval"):
                st.markdown("**Review the generated tasks** — edit, remove, then approve:")
                tasks = state.get("tasks", [])
                edited = st.data_editor(
                    tasks,
                    num_rows="dynamic",
                    use_container_width=True,
                    key=f"editor_{run['run_id']}",
                )
                if st.button("Approve & continue", type="primary", key=f"approve_{run['run_id']}"):
                    payload = [
                        {"title": t.get("title", ""), "description": t.get("description", "")}
                        for t in edited
                        if t.get("title")
                    ]
                    api("POST", f"/runs/{run['run_id']}/approve", json={"tasks": payload})
                    st.success("Approved — pipeline resumed.")
                    st.rerun()
            else:
                if run.get("error"):
                    st.error(run["error"])
                micro = state.get("micro_tasks", [])
                done = state.get("completed", [])
                if micro:
                    st.progress(
                        min(len(done) / max(len(micro), 1), 1.0),
                        text=f"{len(done)}/{len(micro)} micro-tasks",
                    )
                if done:
                    st.markdown("**Completed micro-tasks**")
                    for item in done:
                        ok = "✅" if item.get("tests_passed") else "❌"
                        st.markdown(f"- {ok} **{item.get('title')}** — {item.get('summary', '')}")
                        if item.get("files"):
                            st.caption("files: " + ", ".join(item["files"]))
                if state.get("record_paths"):
                    st.markdown("**Obsidian records written**")
                    for p in state["record_paths"]:
                        st.caption(p)
                if state.get("user_prompt"):
                    st.markdown("**Kick-off prompt**")
                    st.text(state["user_prompt"][:5000])
                if state.get("transcript") and st.checkbox(
                    "Show transcript", key=f"tr_{run['run_id']}"
                ):
                    st.text(state["transcript"][:5000])


# --------------------------------------------------------------------------- #
# Chat view
# --------------------------------------------------------------------------- #

def render_chat():
    st.header("💬 Project chat")
    project_id = project_selector("chat_project")
    if not project_id:
        return

    history_key = f"chat_history_{project_id}"
    if history_key not in st.session_state:
        st.session_state[history_key] = []

    for msg in st.session_state[history_key]:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])
            if msg.get("sources"):
                st.caption("sources: " + ", ".join(s for s in msg["sources"] if s))

    question = st.chat_input("Ask about this project…")
    if question:
        st.session_state[history_key].append({"role": "user", "content": question})
        with st.chat_message("user"):
            st.markdown(question)
        with st.chat_message("assistant"):
            with st.spinner("Thinking…"):
                out = api(
                    "POST", "/chat",
                    json={"project_id": project_id, "question": question},
                    timeout=600,
                )
            st.markdown(out["answer"])
            if out.get("sources"):
                st.caption("sources: " + ", ".join(s for s in out["sources"] if s))
        st.session_state[history_key].append(
            {"role": "assistant", "content": out["answer"], "sources": out.get("sources", [])}
        )


# --------------------------------------------------------------------------- #
# Projects view
# --------------------------------------------------------------------------- #

def render_projects():
    st.header("📁 Projects")
    for project in get_projects():
        with st.expander(f"{project['name']} ({project['id']})"):
            st.json(project)
            col1, col2, col3 = st.columns(3)
            with col1:
                if st.button("Index vault + code", key=f"index_{project['id']}"):
                    with st.spinner("Indexing…"):
                        out = api("POST", f"/projects/{project['id']}/index", timeout=1800)
                    st.success(out)
            with col2:
                if st.button("Onboard codebase", key=f"onboard_{project['id']}",
                             help="Analyze the existing code and generate a wikilinked "
                                  "codebase map in the vault (Agent Records/Codebase Map)."):
                    with st.spinner("Reading the codebase and writing notes… (can take several minutes)"):
                        out = api("POST", f"/projects/{project['id']}/onboard", timeout=3600)
                    st.success("Notes written: " + ", ".join(out["notes"]))
                    st.caption(f"vault: {out['vault']}")
            with col3:
                if st.button("Show repo map", key=f"map_{project['id']}"):
                    out = api("GET", f"/projects/{project['id']}/repo-map", timeout=300)
                    st.code(out["repo_map"] or "(empty)", language="text")


# --------------------------------------------------------------------------- #

view = st.sidebar.radio("View", ["Pipeline", "Chat", "Projects"])
st.sidebar.caption(f"Orchestrator: {ORCHESTRATOR}")

try:
    if view == "Pipeline":
        render_pipeline()
    elif view == "Chat":
        render_chat()
    else:
        render_projects()
except requests.RequestException as exc:
    st.error(f"Orchestrator request failed: {exc}")
