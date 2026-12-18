"""Active runtime supervisors for security, connectors, and operations.

These are guarded backend services, not competing language-model planners.
Future plugins register through app.ai.execution.tool_registry.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

_DIRECTORY = Path(__file__).resolve().parent
_cache: dict[str, ModuleType] = {}


def load(name: str) -> ModuleType:
    if name in _cache:
        return _cache[name]
    path = _DIRECTORY / f"{name}.py"
    if not path.is_file():
        raise ImportError(f"unknown runtime supervisor: {name}")
    spec = importlib.util.spec_from_file_location(f"app.agents.{name}", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load runtime supervisor: {name}")
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault(spec.name, module)
    spec.loader.exec_module(module)
    _cache[name] = module
    return module


def gatekeeper() -> ModuleType:
    # Moved to app/server/rate_limit.py. It is server plumbing - a rate limiter that refuses a flood
    # before any buffer is built - not one of the planning steps this package wraps.
    from app.server import rate_limit

    return rate_limit


def sentinel() -> ModuleType:
    # Moved to app/server/injection_guard.py. It reads a request for prompt injection - normalise,
    # detect, judge - which is ingress defence, the same work as the rate limiter beside it.
    from app.server import injection_guard

    return injection_guard


def vault() -> ModuleType:
    # Moved to app/shared/redaction.py - both sides mask Aadhaar and card numbers.
    from app.shared import redaction as _redaction

    return _redaction


def marshal() -> ModuleType:
    # Moved to app/ai/language/detector.py. Naming the script, the dialect and the tone is language
    # work, and it sits beside the rest of it now.
    from app.ai.language import detector

    return detector


def intent() -> ModuleType:
    # Moved to app/ai/language/intent.py.
    from app.ai.language import intent as _intent

    return _intent


def treasury() -> ModuleType:
    return load("treasury_cache")


def condenser() -> ModuleType:
    # Moved to app/ai/memory/condenser.py, beside the history it shortens.
    from app.ai.memory import condenser as _condenser

    return _condenser


def arbiter() -> ModuleType:
    # Moved to app/ai/execution/budget.py, beside the loop that spends it.
    from app.ai.execution import budget

    return budget


def model_arbiter() -> ModuleType:
    # Moved to app/ai/execution/answer.py, beside the loop that produces the answer.
    from app.ai.execution import answer

    return answer


def github_supervisor() -> ModuleType:
    # Moved to app/user/plugins/inbuilt/github/supervisor.py, in the plugin it guards.
    from app.user.plugins.inbuilt.github import supervisor

    return supervisor


def mail_supervisor() -> ModuleType:
    # Moved to app/user/plugins/inbuilt/email/supervisor.py, in the plugin it guards.
    from app.user.plugins.inbuilt.email import supervisor

    return supervisor


def web_supervisor() -> ModuleType:
    # Moved to app/tools/web_research/supervisor.py, with the tool it guards.
    from app.tools.web_research import supervisor

    return supervisor


def code_sandbox() -> ModuleType:
    # Moved to app/tools/code_sandbox.py. Running arithmetic is a tool every user gets.
    from app.tools import code_sandbox

    return code_sandbox


def quota_guard() -> ModuleType:
    # Moved to app/shared/quota_guard.py - both sides read the same usage window.
    from app.shared import quota_guard as _quota

    return _quota


def kingdom_auditor() -> ModuleType:
    # Moved to app/server/health.py. "Is the system well?" is a server question.
    from app.server import health

    return health


def capability_gate() -> ModuleType:
    # Moved to app/ai/execution/capability_gate.py. Three callers say capability_gate().wants(...) -
    # the function returns the module, so they keep working untouched while the file moves.
    from app.ai.execution import capability_gate as _gate

    return _gate


