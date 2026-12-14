"""Print per-tool health and exit non-zero when a tool is failing.

    python scripts/ops/tool_health.py
    python scripts/ops/tool_health.py --hours 6 --json
    python scripts/ops/tool_health.py --alert-only

Exit codes: 0 when every tool is inside its failure threshold, 1 when one is not, 2 when the
check itself could not run. A monitoring check that reports "fine" because it could not read the
data is worse than one that reports nothing.

Wire it to whatever pages you: a cron with `--alert-only` prints nothing while the system is
healthy, so the only output is the one that matters.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.ai.execution import tool_health  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Per-tool health from the turn trace.")
    parser.add_argument("--hours", type=int, default=24, help="window to look at")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument(
        "--alert-only",
        action="store_true",
        help="print nothing unless a tool is failing",
    )
    args = parser.parse_args(argv)

    try:
        report = tool_health.summary(since_hours=args.hours)
    except Exception as exc:  # noqa: BLE001 - a check that cannot run must say so
        print(f"tool_health could not read the trace: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    elif not args.alert_only or report["alerting"]:
        if not report["tools"]:
            print(f"no tool calls in the last {args.hours}h")
        for tool in report["tools"]:
            # Three states, not two. "ok" next to "1 failed 100%" is the report contradicting
            # itself on one line: the threshold decides ALERT, but a tool that failed every time
            # it ran is not ok just because it ran once.
            if tool["alerting"]:
                mark = "ALERT"
            elif tool["failed"]:
                mark = "WARN "
            else:
                mark = "ok   "
            print(
                f"{mark} {tool['tool']:<34} {tool['turns']:>5} turns "
                f"{tool['failed']:>4} failed  {tool['failure_rate']:.0%}  "
                f"{tool['avg_latency_ms']:>5}ms  {tool['cost_paise']:.2f}p"
            )

    if report["alerting"]:
        print(
            f"FAILING: {', '.join(report['alerting'])} above the failure threshold",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
