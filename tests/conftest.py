import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["DB_PATH"] = str(ROOT / "data" / "test.db")
os.environ["LLM_PROVIDER"] = "offline"  # unit tests never call an LLM
