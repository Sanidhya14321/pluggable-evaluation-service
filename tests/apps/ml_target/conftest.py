"""ml_target is a separate service; make its package importable for tests."""

import sys
from pathlib import Path

APP = Path(__file__).resolve().parents[3] / "apps" / "ml_target"
sys.path.insert(0, str(APP))
