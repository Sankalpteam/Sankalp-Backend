"""Roll the prompt back, or forward, without a deploy.

    python scripts/ops/prompt_rollback.py --show
    python scripts/ops/prompt_rollback.py --to tools-2026-11-c
    python scripts/ops/prompt_rollback.py --clear

The override is a file the turn reads on every message, so the change takes effect on the next
one. Nothing restarts, and the code keeps its own version as the default if the file is missing
or malformed.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.ai.execution import prompt_registry  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Show or change the active prompt version.")
    parser.add_argument("--show", action="store_true", help="print the active version")
    parser.add_argument("--to", default="", help="switch to this version")
    parser.add_argument("--clear", action="store_true", help="drop the override")
    args = parser.parse_args(argv)

    if args.clear:
        prompt_registry.clear_rollback()
        print(f"override cleared; now {prompt_registry.active_version()}")
        return 0

    if args.to.strip():
        prompt_registry.rollback_to(args.to)
        print(f"now {prompt_registry.active_version()}")
        return 0

    print(f"active: {prompt_registry.active_version()}")
    print(f"in code: {prompt_registry.CURRENT_PROMPT_VERSION}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
