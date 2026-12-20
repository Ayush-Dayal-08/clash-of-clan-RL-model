"""pytest bootstrap: make repo-root imports (`from ranked_rl import ...`) work from
anywhere, load ranked_rl/.env when present, and share small fixture helpers."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from ranked_rl import paths  # noqa: E402

paths.load_env()
