"""What a repository name, path or ref may be, and what must never leave in a reply.

These lived in service.py beside thirteen tools. They are not tools: chat.py uses them to decide what
to accept and what to mask before anything reaches the model, and branch_protection.py uses them for the
same reason. A module that holds both a tool and the rule that guards it cannot be deleted when the tool
moves, which is what kept service.py alive after every tool had its own file.
"""

from __future__ import annotations

import re

MAX_REPOSITORY_FILE_BYTES = 50_000
MAX_REPOSITORY_FILE_CHARS = 20_000

_GITHUB_REPO_PATTERN = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_PRIVATE_KEY_RE = re.compile(
    r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----.*?"
    r"-----END (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----",
    re.DOTALL,
)
_TOKEN_REDACTIONS = (
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"), "[REDACTED_GITHUB_TOKEN]"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{20,}\b"), "[REDACTED_GITHUB_TOKEN]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTED_AWS_ACCESS_KEY]"),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"), "[REDACTED_API_KEY]"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{24,}\b"), "[REDACTED_API_KEY]"),
)


def validated_repository(repository: str) -> str:
    normalized = repository.strip()
    if not _GITHUB_REPO_PATTERN.fullmatch(normalized):
        raise ValueError("repository must use owner/name format")
    return normalized


def validated_repository_path(path: str) -> str:
    normalized = path.strip().strip("/")
    if len(normalized) > 1024 or chr(0) in normalized or chr(92) in normalized:
        raise ValueError("repository path is invalid")
    if any(segment in {".", ".."} for segment in normalized.split("/") if segment):
        raise ValueError("repository path cannot contain dot or parent segments")
    return normalized


def validated_repository_ref(ref: str) -> str:
    normalized = ref.strip()
    if not normalized:
        return ""
    if (
        len(normalized) > 128
        # ~ and ^ are how git spells "three commits back" and "the parent", and a person asking what
        # changed since main~3 is naming a real ref. Two dots are refused below because they are the
        # compare separator: a ref containing one would silently become a different comparison.
        or not re.fullmatch(r"[A-Za-z0-9_./~^-]+", normalized)
        or normalized.startswith("/")
        or normalized.endswith("/")
        or ".." in normalized
    ):
        raise ValueError("branch or commit reference is invalid")
    return normalized


def redact_repository_secrets(text: str) -> str:
    redacted = _PRIVATE_KEY_RE.sub("[REDACTED_PRIVATE_KEY]", text)
    for pattern, replacement in _TOKEN_REDACTIONS:
        redacted = pattern.sub(replacement, redacted)
    return redacted


def is_plausible_repository_name(name: str) -> bool:
    """Whether this could be a repository's own name, with the owner left off.

    Separate from validated_repository because the two answer different questions: this one asks
    "could a lookup find anything", and a lookup needs the account's token. A name that fails here
    is answered as a name, before a token is ever read.
    """
    value = (name or "").strip()
    return bool(value) and bool(re.fullmatch(r"[A-Za-z0-9._-]{1,80}", value))
