"""Make the project folders importable in tests (quality/, privacy/, ingest/)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for sub in ("quality", "privacy", "ingest", "matching"):
    sys.path.insert(0, str(ROOT / sub))
