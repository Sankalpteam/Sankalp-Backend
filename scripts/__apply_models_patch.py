#!/usr/bin/env python3
"""Apply the model registry changes on the branch from CI. Temporary helper."""

from __future__ import annotations

import base64
import json
import subprocess
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(*args: str, input_text: str | None = None) -> None:
    subprocess.run(args, cwd=ROOT, check=True, text=True, input=input_text)


def apply_diff(rel: str, diff_text: str) -> None:
    lines = diff_text.splitlines(keepends=True)
    if len(lines) < 2:
        raise SystemExit(f"bad diff for {rel}")
    lines[0] = f"--- a/{rel}\n"
    lines[1] = f"+++ b/{rel}\n"
    run("git", "apply", "-", input_text="".join(lines))


BLOB = "".join(
    "".join(path.read_text().split())
    for path in sorted((ROOT / ".patchparts").glob("part*.txt"))
)
payload = json.loads(zlib.decompress(base64.b64decode(BLOB)))

(ROOT / "app/ai/models/gemini").mkdir(parents=True, exist_ok=True)
(ROOT / "app/ai/models/sarvam").mkdir(parents=True, exist_ok=True)
run("git", "mv", "app/ai/gateway/gemini_service.py", "app/ai/models/gemini/client.py")
run("git", "mv", "app/ai/gateway/sarvam_service.py", "app/ai/models/sarvam/client.py")

for rel, content in payload["files"].items():
    target = ROOT / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")

apply_diff("app/ai/models/gemini/client.py", payload["gemini_diff"])
apply_diff("app/ai/models/sarvam/client.py", payload["sarvam_diff"])
run("git", "apply", "-", input_text=payload["small_patch"])

print("Models registry patch applied.")
