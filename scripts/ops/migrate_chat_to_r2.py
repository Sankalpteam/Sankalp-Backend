#!/usr/bin/env python3
"""Move existing Firestore chat history into Cloudflare R2.

The command is safe to run again: already-moved conversations are skipped and a failed
conversation leaves its Firestore documents in place. It never prints credential values.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.ai.memory.chat_migration import migrate_firestore_chat_to_r2
from app.ai.memory.r2_conversations import R2ConversationStore
from app.storage.r2 import missing_r2_settings
from app.user.integrations.token_store import firebase_configured


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Migrate Firestore chat history to Cloudflare R2.")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Read Firestore and report what would move; write and delete nothing.",
    )
    parser.add_argument(
        "--index-db",
        default=None,
        help="Optional path for the disposable SQLite FTS5 index.",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    missing = missing_r2_settings()
    if missing:
        raise SystemExit("Cloudflare R2 is not configured; missing: " + ", ".join(missing))
    if not firebase_configured():
        raise SystemExit(
            "Firebase credentials are not configured; Firestore chat history cannot be read."
        )

    store = R2ConversationStore.from_env(index_path=args.index_db)
    summary = migrate_firestore_chat_to_r2(store, dry_run=args.dry_run)
    print("migration summary:", " ".join(f"{key}={summary[key]}" for key in sorted(summary)))
    return 1 if summary["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
