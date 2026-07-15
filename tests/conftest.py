import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# orchestrator exposes package `app`; code_engine exposes package `engine`
sys.path.insert(0, str(ROOT / "orchestrator"))
sys.path.insert(0, str(ROOT / "code_engine"))
