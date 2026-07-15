"""Run a project's test command inside the code-engine container."""

from __future__ import annotations

import subprocess
from pathlib import Path

TIMEOUT_S = 900
MAX_OUTPUT_CHARS = 20000


def run_tests(root: Path, command: str) -> dict:
    try:
        proc = subprocess.run(
            command,
            shell=True,
            cwd=root,
            capture_output=True,
            text=True,
            timeout=TIMEOUT_S,
        )
        output = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
        return {
            "passed": proc.returncode == 0,
            "exit_code": proc.returncode,
            "output": output[-MAX_OUTPUT_CHARS:],
        }
    except subprocess.TimeoutExpired:
        return {
            "passed": False,
            "exit_code": -1,
            "output": f"test command timed out after {TIMEOUT_S}s",
        }
