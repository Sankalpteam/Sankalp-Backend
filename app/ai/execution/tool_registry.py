"""Single source of truth for every tool the AI can call.

This module is the ONE place a tool is defined. To add a tool, add one
``ToolSpec`` entry below: its name, description, model-facing parameter
schema, governance (risk / approval / connector / capability / limits), and
where its executor lives. Nothing else in the codebase should define a tool.

Everything downstream reads from here:

* ``TOOL_SPECS``                 -- the catalogue (used by the dispatcher,
                                    approval policy and connector checks).
* ``function_declarations()``    -- the model-facing function-calling schemas.
* ``GITHUB_TOOL_DECLARATIONS``   -- the read-only GitHub declarations, derived
                                    from the specs (no hand-kept duplicate).
* ``EMAIL_TOOL_DECLARATIONS``    -- the email plugin declarations, kept here so
                                    every tool definition lives in one file.

The email plugin exposes its ``*_email*`` / ``*_draft*`` tools in
``EMAIL_TOOL_DECLARATIONS``, listed here so every tool definition lives in one
file.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any


# --------------------------------------------------------------------------- #
# Tool spec
# --------------------------------------------------------------------------- #

@dataclass(frozen=True)
class ToolSpec:
    """One callable tool.

    ``parameters`` is the model-facing JSON schema of the arguments.
    Backend-injected fields (for example ``user_id``) are never listed there --
    the executor adds them from the authenticated request.
    """

    name: str
    description: str
    parameters: dict[str, Any] = field(default_factory=dict)
    # How the executor receives input: "json" (object) or "text" (raw string).
    payload_style: str = "json"
    # Governance.
    risk: str = "read"
    requires_approval: bool = False
    timeout_seconds: float = 20.0
    max_output_chars: int = 20_000
    categories: tuple[str, ...] = ()
    connector_id: str | None = None
    capability: str | None = None
    # Where the executor lives, for maintainers.
    module: str = "app.ai.execution.tools"
    # Whether the model may be offered this tool. False for a tool whose input the
    # model cannot have -- a client-supplied contact snapshot, which the model
    # must never invent -- so it is left out of the model catalogue but stays
    # reachable from the deterministic agent path and the client API.
    model_facing: bool = True


def _object(properties: dict[str, Any], required: tuple[str, ...] = ()) -> dict[str, Any]:
    schema: dict[str, Any] = {"type": "OBJECT", "properties": properties}
    if required:
        schema["required"] = list(required)
    return schema


_STRING = {"type": "STRING"}
_INTEGER = {"type": "INTEGER"}
# Contact records are client-supplied objects. Gemini requires `items` on every
# ARRAY parameter, so the element schema is declared once and reused.

# The coding executors (app/tools/coding/__init__.py, app/tools/coding/sandbox_request.py) take a JSON
# payload of {language, code} -- never a bare code string -- so every coding
# tool declares `language` and sends it as JSON. The list mirrors
# app.tools.coding.SUPPORTED_LANGUAGES.
_CODE_LANGUAGE = {
    "type": "STRING",
    "description": "Language of the code.",
    "enum": ["python", "javascript", "typescript", "java", "kotlin", "c", "cpp", "go", "rust", "bash", "sql"],
}


# --------------------------------------------------------------------------- #
# The catalogue
# --------------------------------------------------------------------------- #

# Web search is not a registry ToolSpec: it returns evidence rather than a resource and
# is dispatched by the tool loop to the public-research provider. Its declaration still
# lives here, because this module is the one place a tool is described - and because
# discovery has to be able to find it.
SEARCH_WEB_DECLARATION: dict[str, Any] = {
    "name": "search_web",
    "description": (
        "Search public web sources only when the user needs current or recent facts, "
        "today's date or a date that changes every year (a festival, holiday or muhurta), "
        "latest news, prices, or availability, or explicitly asks for online research. "
        "Do not use it for stable evergreen questions. Never search private data such as "
        "email addresses, passwords, API keys, access tokens, or secrets."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "query": {"type": "STRING", "description": "A concise public web query."},
            "site": {
                "type": "STRING",
                "description": "The website to search inside, when the user names one - "
                "for example ai.google.dev for the Gemini docs, or docs.sarvam.ai. "
                "Leave it out when no site is named.",
            },
        },
        "required": ["query"],
    },
}


# Reading a public web page is not a registry ToolSpec either: it is a bounded fetch of a
# user-supplied link, owned by the web research supervisor. Its declaration lives here for the
# same reason as search_web: this module is the one place a tool is described.
WEB_FETCH_DECLARATION: dict[str, Any] = {
    "name": "web_fetch_page",
    "description": (
        "Read the readable text of a public web page from a link the user gives. Use when the "
        "user provides a URL and asks to read, summarize, translate, extract information from, "
        "verify, or answer a question from that page. Pass the full public http or https URL. "
        "Never use it for private network addresses or local links."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "url": {
                "type": "STRING",
                "description": "Full public http or https URL of the page to read.",
            },
            "extract_main_text": {
                "type": "BOOLEAN",
                "description": "Keep only the page's main text. Default true.",
                "default": True,
            },
        },
        "required": ["url"],
    },
}


from app.tools.coding import declaration as _code_tool
from app.user.plugins.inbuilt.github import declaration as _github_tool
from app.channels.instagram import declaration as _instagram_tool

def _connector_parameter_union(prefix: str) -> dict[str, Any]:
    """Every parameter any handler with this prefix reads.

    Derived for the same reason as the GitHub union: a hand-kept copy lost five parameters there,
    and one of them made a capability impossible to call.
    """
    union: dict[str, Any] = {}
    for spec in TOOL_SPECS:
        if not spec.name.startswith(prefix):
            continue
        for name, definition in (spec.parameters.get("properties") or {}).items():
            union.setdefault(name, definition)
    return union


def _github_parameter_union() -> dict[str, Any]:
    """Every parameter any of the seventeen GitHub handlers reads.

    Derived from the specs on purpose. The collapsed tool's schema was written out by hand first,
    and it lost five parameters - title, body, create, method and page - which made
    create_pull_request impossible to call and a file creation fail. A union that is computed
    cannot drift from what the handlers actually read.
    """
    union: dict[str, Any] = {}
    for spec in TOOL_SPECS:
        if not spec.name.startswith("github_"):
            continue
        for name, definition in (spec.parameters.get("properties") or {}).items():
            union.setdefault(name, definition)
    return union


TOOL_SPECS: tuple[ToolSpec, ...] = (
    # ---- discovery -------------------------------------------------------- #
    # The catalogue is no longer sent whole: the model gets a handful of tools and this
    # one, and asks for anything else. See app/ai/execution/tool_search.py.
    # Hidden from the model. It searches the same catalogue the model is already holding - since
    # the tool loop started offering every tool on every round, find_tools cannot return anything
    # the model does not already have. It cost 114 tokens on every round and a whole extra round
    # whenever the model took the prompt's advice to call it first, and it answered with names of
    # tools the model was looking at.
    #
    # Kept in the registry because the deterministic agent path and the client API still resolve it
    # by name; the loop simply stops offering it.
    ToolSpec(
        "find_tools",
        "Find the tools that can do something the tools you already have cannot. "
        "Ask with a short English query, for example 'list github repositories' or "
        "'read unread email'. Returns tool names with a one-line description; call "
        "them on the next turn.",
        parameters=_object(
            {"query": {"type": "STRING", "description": "A short English description of the capability needed."}},
            ("query",),
        ),
        payload_style="text",
        categories=("reasoning",),
        model_facing=False,
    ),
    # ---- local reasoning / text ------------------------------------------ #
    ToolSpec(
        "calculator",
        "Calculate the value of an arithmetic expression.",
        parameters=_object(
            {"expression": {"type": "STRING", "description": "Arithmetic expression, e.g. 12*(3+4)."}},
            ("expression",),
        ),
        payload_style="text",
        categories=("reasoning",),
    ),
    ToolSpec(
        "text_stats",
        "Count text characters, words, and lines.",
        parameters=_object({"text": {"type": "STRING", "description": "Text to measure."}}, ("text",)),
        payload_style="text",
        categories=("text",),
    ),
    ToolSpec(
        "festival_lookup",
        "The date of an Indian festival or public holiday, from a checked calendar file. "
        "Use this rather than recalling a date: the dates follow a lunar calendar and a state "
        "gazette, and a date from memory is often wrong.",
        parameters=_object(
            {
                "festival": {
                    "type": "STRING",
                    "description": "Festival or holiday name, for example Deepavali or Ugadi.",
                },
                "year": {"type": "INTEGER", "description": "Year; omit for the nearest."},
                "state": {
                    "type": "STRING",
                    "description": "Indian state or union territory the user is in, for example "
                    "Karnataka or Tamil Nadu. Omit when the user did not say.",
                },
            },
            ("festival",),
        ),
        categories=("calendar",),
    ),
    ToolSpec(
        "current_time",
        "The current date and time in a city or timezone. Use when the user asks what "
        "time or date it is now, or the time in another place. Empty place means India time.",
        parameters=_object(
            {
                "place": {
                    "type": "STRING",
                    "description": "City or timezone, e.g. Bengaluru, London or Asia/Tokyo; omit for India time.",
                },
            },
        ),
        categories=("calendar",),
    ),
    ToolSpec(
        "unit_convert",
        "Convert between units: length (mm, cm, m, km), weight (mg, g, kg) and temperature (c, f, k).",
        parameters=_object(
            {
                "value": {"type": "NUMBER", "description": "The number to convert."},
                "from_unit": {"type": "STRING", "description": "Unit to convert from, e.g. km."},
                "to_unit": {"type": "STRING", "description": "Unit to convert to, e.g. m."},
                "category": {"type": "STRING", "description": "length, weight or temperature."},
            },
            ("value", "from_unit", "to_unit", "category"),
        ),
        categories=("reasoning",),
    ),
    ToolSpec(
        "date_calc",
        "Date arithmetic: the day of the week, the days between two dates, or a date some days away.",
        parameters=_object(
            {
                "target_date": {"type": "STRING", "description": "A date as YYYY-MM-DD."},
                "action": {"type": "STRING", "description": "day_of_week, days_between or add_days."},
                "n": {"type": "INTEGER", "description": "Days to add or subtract, for add_days."},
            },
            ("target_date", "action"),
        ),
        categories=("calendar",),
    ),
    ToolSpec(
        "finance_calc",
        "Simple and compound interest: the maturity amount for a principal, rate and term.",
        parameters=_object(
            {
                "principal": {"type": "NUMBER", "description": "Amount invested or borrowed."},
                "rate_percent": {"type": "NUMBER", "description": "Yearly rate, in percent."},
                "years": {"type": "NUMBER", "description": "Term in years."},
                "compound": {"type": "BOOLEAN", "description": "True for compound interest."},
            },
            ("principal", "rate_percent", "years"),
        ),
        categories=("reasoning",),
    ),
    ToolSpec(
        "weather",
        "Current weather and today's forecast for a city: temperature, feels-like "
        "temperature, humidity, wind, condition, high, low and rain chance. Use it for "
        "any question about today's weather in a place.",
        parameters=_object(
            {
                "city": {
                    "type": "STRING",
                    "description": "City name, for example Bengaluru, London or Mysuru.",
                },
            },
            ("city",),
        ),
        categories=("weather",),
    ),
    ToolSpec(
        "json_summary",
        "Summarize the top-level JSON structure.",
        parameters=_object({"json": {"type": "STRING", "description": "JSON document to summarize."}}, ("json",)),
        payload_style="text",
        categories=("data",),
    ),
    # ---- coding ----------------------------------------------------------- #
    ToolSpec(
        "code_analysis",
        "Perform safe static code analysis.",
        parameters=_object(
            {
                "language": _CODE_LANGUAGE,
                "code": {"type": "STRING", "description": "Source code to analyze."},
            },
            ("language", "code"),
        ),
        categories=("coding",),
    ),
    ToolSpec(
        "code_fix_suggestions",
        "Suggest fixes for code problems found by static analysis.",
        parameters=_object(
            {
                "language": _CODE_LANGUAGE,
                "code": {"type": "STRING", "description": "Source code to repair."},
            },
            ("language", "code"),
        ),
        categories=("coding",),
    ),
    ToolSpec(
        "code_transform",
        "Apply deterministic code transformations.",
        parameters=_object(
            {
                "language": _CODE_LANGUAGE,
                "code": {"type": "STRING", "description": "Source code to transform."},
                "operation": {
                    "type": "STRING",
                    "description": "Transformation to apply. Defaults to normalize.",
                    "enum": ["normalize", "strip_trailing_whitespace", "ensure_final_newline"],
                },
            },
            ("language", "code"),
        ),
        categories=("coding",),
    ),
    ToolSpec(
        "sandbox_execution",
        "Execute guarded code in the sandbox.",
        parameters=_object(
            {
                "language": _CODE_LANGUAGE,
                "code": {"type": "STRING", "description": "Code to run in the sandbox."},
            },
            ("language", "code"),
        ),
        risk="execution",
        requires_approval=True,
        categories=("coding", "execution"),
    ),
    # ---- contacts / phone ------------------------------------------------- #
    # ---- GitHub ----------------------------------------------------------- #
    ToolSpec(
        "github_list_repositories",
        "List repositories accessible to the authenticated GitHub user, ordered by recent update.",
        parameters=_object(
            {
                "page": {"type": "INTEGER", "description": "Page number, starting at 1."},
                "per_page": {"type": "INTEGER", "description": "Number of repositories, 1 through 30."},
            },
        ),
        categories=("github", "external"),
        connector_id="github",
        capability="repos.read",
    ),
    # ---- GitHub: the rest of the flow ------------------------------------- #
    # Reading a branch, a pull request's files, the checks and one commit. These
    # are read-only, so they need no approval and belong in the list the model may
    # call on its own.
    ToolSpec(
        "github_list_branches",
        "List a repository's branches, so work can be started from the right one.",
        parameters=_object(
            {
                # A branch question is asked by name - "how many branches in
                # indoone?" - and the user rarely types owner/name. `repository` is
                # therefore not required: with a hint and no exact name, the
                # executor resolves the hint against the user's repositories and
                # asks which one when the match is ambiguous. Requiring the exact
                # owner/name made the model invent one, and a wrong owner is a wrong
                # branch list.
                "repository": {"type": "STRING", "description": "Exact repository as owner/name, if known."},
                "repository_hint": {"type": "STRING", "description": "Repository name the user mentioned, when the owner is unknown."},
                "per_page": {"type": "INTEGER", "description": "Number of branches, 1 through 100."},
            },
        ),
        categories=("github", "external"),
        connector_id="github",
        capability="repos.read",
    ),
    ToolSpec(
        "github_list_pull_request_files",
        "The diff of a pull request: which files changed, how much, and the patch for each.",
        parameters=_object(
            {
                "repository": {"type": "STRING", "description": "Repository as owner/name."},
                "number": {"type": "INTEGER", "description": "Pull request number."},
                "per_page": {"type": "INTEGER", "description": "Number of files, 1 through 100."},
            },
            ("repository", "number"),
        ),
        categories=("github", "external"),
        connector_id="github",
        capability="repos.read",
    ),
    ToolSpec(
        "github_list_check_runs",
        "The CI status for a branch or commit, so a change is not merged before it is green. Reports an overall conclusion: success, failure, running or none.",
        parameters=_object(
            {
                "repository": {"type": "STRING", "description": "Repository as owner/name."},
                "ref": {"type": "STRING", "description": "Branch name or commit sha. Omit for the default branch."},
            },
            required=("repository",),
        ),
        categories=("github", "external"),
        connector_id="github",
        capability="repos.read",
    ),
    ToolSpec(
        "github_get_commit",
        "One commit: its message, author, and the files it touched with their patches.",
        parameters=_object(
            {
                "repository": {"type": "STRING", "description": "Repository as owner/name."},
                "sha": {"type": "STRING", "description": "The commit id, 7 to 40 hex characters."},
            },
            ("repository", "sha"),
        ),
        categories=("github", "external"),
        connector_id="github",
        capability="repos.read",
    ),
    # ---- GitHub: the writes the model may propose ------------------------- #
    # Each of these changes a repository, so requires_approval is set. The model
    # proposes; the user confirms. They are never reached without it.
    ToolSpec(
        "github_create_branch",
        "Create a branch from a ref, so a change can be made without touching the default branch.",
        parameters=_object(
            {
                "repository": {"type": "STRING", "description": "Repository as owner/name."},
                "branch": {"type": "STRING", "description": "The new branch name."},
                "from_ref": {"type": "STRING", "description": "Branch or commit to start from. Defaults to the default branch."},
            },
            ("repository", "branch"),
        ),
        risk="write",
        categories=("github", "external", "write"),
        connector_id="github",
        capability="branches.write",
    ),
    ToolSpec(
        "github_delete_branch",
        "Delete one or more branches. Requires the user's explicit approval. "
        "To delete every branch except one, pass keep with that branch's name and the rest are "
        "removed in this single call - do not call this once per branch.",
        parameters=_object(
            {
                "repository": {"type": "STRING", "description": "Repository as owner/name."},
                "branch": {"type": "STRING", "description": "A single branch to delete."},
                "branches": {
                    "type": "ARRAY",
                    "items": {"type": "STRING"},
                    "description": "Several branches to delete in one call.",
                },
                "keep": {
                    "type": "STRING",
                    "description": "Delete every branch except this one. Use for \"all except main\".",
                },
            },
            ("repository",),
        ),
        risk="write",
        requires_approval=True,
        categories=("github", "external", "write"),
        connector_id="github",
        capability="branches.write",
    ),
    ToolSpec(
        "github_create_pull_request",
        "Open a pull request from one branch into another.",
        parameters=_object(
            {
                "repository": {"type": "STRING", "description": "Repository as owner/name."},
                "title": {"type": "STRING", "description": "The pull request title."},
                "head": {"type": "STRING", "description": "The branch with the change."},
                "base": {"type": "STRING", "description": "The branch to merge into. Defaults to main."},
                "body": {"type": "STRING", "description": "The description."},
            },
            ("repository", "title", "head"),
        ),
        risk="write",
        categories=("github", "external", "write"),
        connector_id="github",
        capability="pull_requests.write",
    ),
    ToolSpec(
        "github_merge_pull_request",
        "Merge a pull request, squash by default. Only when its checks are green. Requires the user's explicit approval.",
        parameters=_object(
            {
                "repository": {"type": "STRING", "description": "Repository as owner/name."},
                "number": {"type": "INTEGER", "description": "The pull request number."},
                "method": {"type": "STRING", "enum": ["squash", "merge", "rebase"], "description": "Merge method. Defaults to squash."},
            },
            ("repository", "number"),
        ),
        risk="write",
        requires_approval=True,
        categories=("github", "external", "write"),
        connector_id="github",
        capability="pull_requests.write",
    ),
    ToolSpec(
        "github_list_assigned_issues",
        "List open issues assigned to the authenticated GitHub user.",
        parameters=_object(
            {
                "page": {"type": "INTEGER", "description": "Page number, starting at 1."},
                "per_page": {"type": "INTEGER", "description": "Number of issues, 1 through 30."},
            },
        ),
        categories=("github", "external"),
        connector_id="github",
        capability="issues.read",
    ),
    ToolSpec(
        "github_list_pull_requests",
        "List open pull requests for a repository the authenticated GitHub user can access.",
        parameters=_object(
            {
                "repository": {"type": "STRING", "description": "Exact repository owner/name, when known."},
                "repository_hint": {"type": "STRING", "description": "Repository name the user mentioned, when known."},
                "page": {"type": "INTEGER", "description": "Page number, starting at 1."},
                "per_page": {"type": "INTEGER", "description": "Number of pull requests, 1 through 30."},
            },
        ),
        categories=("github", "external"),
        connector_id="github",
        capability="pull_requests.read",
    ),
    ToolSpec(
        "github_list_repository_contents",
        "List folders and files under a path in a GitHub repository.",
        parameters=_object(
            {
                "repository": {"type": "STRING", "description": "Exact repository owner/name, if known."},
                "repository_hint": {"type": "STRING", "description": "Repository name mentioned by the user, if known."},
                "path": {"type": "STRING", "description": "Folder path; empty means repository root."},
                "ref": {"type": "STRING", "description": "Optional branch or commit."},
            },
        ),
        categories=("github", "external"),
        connector_id="github",
        capability="repo.contents.read",
    ),
    ToolSpec(
        "github_read_repository_file",
        "Read a bounded text file from an accessible GitHub repository; known credential formats are redacted.",
        parameters=_object(
            {
                "repository": {"type": "STRING", "description": "Exact repository owner/name, if known."},
                "repository_hint": {"type": "STRING", "description": "Repository name mentioned by the user, if known."},
                "path": {"type": "STRING", "description": "File path inside the repository."},
                "ref": {"type": "STRING", "description": "Optional branch or commit."},
            },
            ("path",),
        ),
        max_output_chars=32000,
        timeout_seconds=30.0,
        categories=("github", "external"),
        connector_id="github",
        capability="repo.files.read",
    ),
    ToolSpec(
        "github_search_repository_code",
        "Search code in a selected accessible GitHub repository.",
        parameters=_object(
            {
                "repository": {"type": "STRING", "description": "Exact repository owner/name, if known."},
                "repository_hint": {"type": "STRING", "description": "Repository name mentioned by the user, if known."},
                "query": {"type": "STRING", "description": "Function, symbol, or text to search for."},
                "per_page": {"type": "INTEGER", "description": "Number of results, 1 through 30."},
            },
            ("query",),
        ),
        max_output_chars=24000,
        categories=("github", "external"),
        connector_id="github",
        capability="repo.code.search",
    ),
    ToolSpec(
        "github_list_repository_commits",
        "List recent commits, optionally filtered by repository path.",
        parameters=_object(
            {
                "repository": {"type": "STRING", "description": "Exact repository owner/name, if known."},
                "repository_hint": {"type": "STRING", "description": "Repository name mentioned by the user, if known."},
                "path": {"type": "STRING", "description": "Optional file path."},
                "per_page": {"type": "INTEGER", "description": "Number of commits, 1 through 30."},
            },
        ),
        categories=("github", "external"),
        connector_id="github",
        capability="repo.history.read",
    ),
    ToolSpec(
        "github_compare_repository_commits",
        "Compare two branches or commits and list changed files.",
        parameters=_object(
            {
                "repository": {"type": "STRING", "description": "Exact repository owner/name, if known."},
                "repository_hint": {"type": "STRING", "description": "Repository name mentioned by the user, if known."},
                "base": {"type": "STRING", "description": "Base branch or commit."},
                "head": {"type": "STRING", "description": "Branch or commit to compare with base."},
            },
            ("base", "head"),
        ),
        max_output_chars=24000,
        categories=("github", "external"),
        connector_id="github",
        capability="repo.compare.read",
    ),
    ToolSpec(
        "github_update_repository_file",
        "Commit a text-file change to a GitHub repository. Held for the user's approval unless "
        "they asked for it in their own message.",
        parameters=_object(
            {
                "repository": {"type": "STRING", "description": "Exact repository owner/name."},
                "path": {"type": "STRING", "description": "File path inside the repository."},
                "content": {"type": "STRING", "description": "New file content."},
                "message": {"type": "STRING", "description": "Commit message."},
                "sha": {"type": "STRING", "description": "Blob SHA of the file being replaced, for updates."},
                "create": {"type": "BOOLEAN", "description": "True to create a new file."},
                "branch": {"type": "STRING", "description": "Target branch; defaults to the default branch."},
            },
            ("repository", "path", "content", "message"),
        ),
        # risk stays "external", not "write", on purpose: this deployment holds only the
        # irreversible writes at the registry gate - a deleted branch takes its commits with it,
        # a merged pull request cannot be un-merged, and a file can be written again. The hold
        # that matters for a commit is in the plugin (see _WRITE_TOOLS), where a model-proposed
        # change waits and an explicitly requested one runs.
        risk="external",
        max_output_chars=4000,
        categories=("github", "external", "write"),
        connector_id="github",
        capability="repo.files.write",
    ),
    # ---- Google Calendar -------------------------------------------------- #
    # ---- Google Drive ----------------------------------------------------- #
    # ---- Google Photos ---------------------------------------------------- #
    # ---- YouTube ---------------------------------------------------------- #
    # ---- Instagram -------------------------------------------------------- #
    ToolSpec(
        "instagram_get_profile",
        "Read the authenticated Instagram profile.",
        parameters={},
        categories=("instagram", "external"),
        connector_id="instagram",
        capability="profile.read",
    ),
    ToolSpec(
        "instagram_list_media",
        "List the authenticated Instagram account's media.",
        parameters=_object(
            {
                "limit": {"type": "INTEGER", "description": "Number of items, 1 through 100."},
                "after": {"type": "STRING", "description": "Pagination cursor from a prior result."},
            },
        ),
        categories=("instagram", "external"),
        connector_id="instagram",
        capability="media.read",
    ),
    ToolSpec(
        "instagram_get_media_details",
        "Read details for one Instagram media item.",
        parameters=_object({"media_id": {"type": "STRING", "description": "Instagram media id."}}, ("media_id",)),
        categories=("instagram", "external"),
        connector_id="instagram",
        capability="media.read",
    ),
    # ---- Facebook --------------------------------------------------------- #
    # ---- Canva ------------------------------------------------------------ #
    # ---- Local helpers ---------------------------------------------------- #
    ToolSpec(
        "data_analysis",
        "Analyze a dataset in CSV, JSON, or TSV: row count, numeric statistics, duplicates.",
        parameters=_object(
            {
                "content": {"type": "STRING", "description": "The CSV/JSON/TSV text."},
                "filename": {"type": "STRING", "description": "File name; its extension selects the parser (e.g. data.csv)."},
            },
            ("content",),
        ),
        categories=("data",),
    ),
    ToolSpec(
        "task_schedule_build",
        "Validate and normalize a schedule specification before it is stored.",
        parameters=_object(
            {
                "schedule": {"type": "STRING", "description": "Schedule expression or description."},
                "timezone": {"type": "STRING", "description": "IANA timezone; defaults to UTC."},
                "retry_limit": {"type": "INTEGER", "description": "Retries, 0 through 20."},
                "misfire_policy": {"type": "STRING", "enum": ["skip", "run_once"]},
            },
            ("schedule",),
        ),
        categories=("productivity",),
    ),
)

# ---- one GitHub tool, not seventeen --------------------------------------- #
#
# The seventeen handlers above are unchanged and still reachable by name: the approval rules, the
# supervisor and every test key that names one. What changes is what the model is offered. It gets
# a single `github` tool with an `action`, because seventeen near-identical names is a choice the
# model has to make on every repository question, and 2,122 tokens on every round of every
# message. See app/user/plugins/inbuilt/github/declaration.py.
TOOL_SPECS = (
    tuple(
        # The seventeen stay in the catalogue - the dispatcher, the approval rules and the
        # supervisor all resolve them by name - but they are no longer offered to the model.
        replace(spec, model_facing=False)
        if spec.name.startswith(("github_", "instagram_", "code_"))
        else spec
        for spec in TOOL_SPECS
    )
    + (
        ToolSpec(
            "github",
            # The capability words are in the sentence on purpose. find_tools searches names and
            # descriptions, and a user asking about "branch" or "commit" has to reach this tool
            # now that there is no tool called github_list_branches for the name to match.
            "Read or change a GitHub repository: repositories, branches, branch, pull requests, "
            "pull request, commits, commit, checks, CI, files, file contents, issues, assigned "
            "issues, code search, diff, compare, merge. Pick the action first. A change is "
            "held for the user's approval before it runs.",
            # The union of what the seventeen tools needed, built from them rather than
            # written out again: a hand-kept copy lost title, body, create, method and page,
            # which made create_pull_request impossible and a file creation fail.
            parameters={
                "type": "OBJECT",
                "properties": {
                    "action": {
                        "type": "STRING",
                        "enum": list(_github_tool.ACTIONS),
                        "description": "What to do: " + ", ".join(_github_tool.ACTIONS) + ".",
                    },
                    **{
                        name: definition
                        for name, definition in _github_parameter_union().items()
                    },
                },
                "required": ["action"],
            },
            categories=("github", "external"),
            connector_id="github",
            # The floor every action needs: a connected GitHub with read scope. The per-action
            # capability - repo.files.write, pull_requests.write - is checked on the internal
            # name, after github_tool.expand, because that is where the specific handler is
            # known. "github.call" was here first and is not a capability the connector
            # registers, so it would have failed closed if this tool ever took the ordinary
            # authorization path instead of the expansion one.
            capability="repos.read",
            module="app.user.plugins.inbuilt.github.declaration",
        ),
        ToolSpec(
            "instagram",
            "Read an Instagram account: profile, media list, one media item's details. "
            "Pick the action first.",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "action": {
                        "type": "STRING",
                        "enum": list(_instagram_tool.ACTIONS),
                        "description": "What to do: " + ", ".join(_instagram_tool.ACTIONS) + ".",
                    },
                    **_connector_parameter_union("instagram_"),
                },
                "required": ["action"],
            },
            categories=("instagram", "external"),
            connector_id="instagram",
            capability="profile.read",
            module="app.channels.instagram.declaration",
        ),
        ToolSpec(
            "code",
            "Read or change a code snippet: analyse it, suggest fixes, or transform it. "
            "Pick the action first.",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "action": {
                        "type": "STRING",
                        "enum": list(_code_tool.ACTIONS),
                        "description": "What to do: " + ", ".join(_code_tool.ACTIONS) + ".",
                    },
                    **_connector_parameter_union("code_"),
                },
                "required": ["action"],
            },
            categories=("code",),
            module="app.tools.coding.declaration",
        ),
    )
)


# --------------------------------------------------------------------------- #
# Lookups and policy helpers
# --------------------------------------------------------------------------- #

def get_tool_spec(name: str) -> ToolSpec | None:
    normalized = name.strip().lower()
    return next((item for item in TOOL_SPECS if item.name == normalized), None)


def tool_names() -> frozenset[str]:
    return frozenset(item.name for item in TOOL_SPECS)


def auto_approved_tool_names() -> frozenset[str]:
    return frozenset(item.name for item in TOOL_SPECS if not item.requires_approval)


def requires_approval(name: str) -> bool:
    spec = get_tool_spec(name)
    return True if spec is None else spec.requires_approval


def describe_tools() -> list[dict[str, Any]]:
    return [
        {
            "name": item.name,
            "description": item.description,
            "parameters": dict(item.parameters),
            "payload_style": item.payload_style,
            "risk": item.risk,
            "requires_approval": item.requires_approval,
            "timeout_seconds": item.timeout_seconds,
            "max_output_chars": item.max_output_chars,
            "categories": list(item.categories),
            "connector_id": item.connector_id,
            "capability": item.capability,
            "module": item.module,
            "model_facing": item.model_facing,
        }
        for item in TOOL_SPECS
    ]


# --------------------------------------------------------------------------- #
# Model-facing function declarations
# --------------------------------------------------------------------------- #

def tool_declaration(spec: ToolSpec) -> dict[str, Any]:
    """One model-facing declaration for a tool (parameters omitted when empty)."""
    declaration: dict[str, Any] = {"name": spec.name, "description": spec.description}
    if spec.parameters:
        declaration["parameters"] = dict(spec.parameters)
    return declaration


def function_declarations(
    names: tuple[str, ...] | None = None,
    *,
    connector_id: str | None = None,
    read_only: bool = False,
) -> list[dict[str, Any]]:
    """Return Gemini ``functionDeclarations`` built from the catalogue.

    ``names``        restrict to these tool names (in catalogue order).
    ``connector_id`` restrict to tools for one connector.
    ``read_only``    exclude tools that change something, whether or not they
                     are held for approval.
    """
    wanted = set(names) if names is not None else None
    declarations: list[dict[str, Any]] = []
    for spec in TOOL_SPECS:
        if wanted is not None and spec.name not in wanted:
            continue
        if connector_id is not None and spec.connector_id != connector_id:
            continue
        # "read-only" is about whether the tool changes anything, not about whether it
        # asks first. A branch create no longer asks, and it is still not read-only.
        if read_only and (spec.requires_approval or spec.risk != "read"):
            continue
        declarations.append(tool_declaration(spec))
    return declarations


# The read-only GitHub tools the model may call. Derived from the catalogue so
# the schema can never drift from the spec.
GITHUB_TOOL_DECLARATIONS: list[dict[str, Any]] = function_declarations(
    connector_id="github", read_only=True
)


# The GitHub writes the model may propose. requires_approval is set on each spec,
# so function_declarations(read_only=True) above cannot pick them up by accident:
# they live in their own list and are only ever reached through the approval path.
GITHUB_WRITE_TOOL_DECLARATIONS: list[dict[str, Any]] = function_declarations(
    names=(
        "github_create_branch",
        "github_delete_branch",
        "github_create_pull_request",
        "github_merge_pull_request",
        # The commit is the middle of the flow. Its spec and executor existed but
        # it was in neither declaration list, so the model was never offered it -
        # the app could make a branch and open a pull request with nothing in it.
        "github_update_repository_file",
    ),
    connector_id="github",
    read_only=False,
)


# --------------------------------------------------------------------------- #
# Email plugin declarations
# --------------------------------------------------------------------------- #
# Kept here so every tool definition lives in one file. The email plugin
# imports this list rather than defining its own copy.

EMAIL_TOOL_DECLARATIONS: list[dict[str, Any]] = [
    {
        "name": "list_recent_emails",
        "description": "Get the newest messages in the selected mailbox Inbox. Use for requests such as check my mail, show latest/recent emails, or what arrived recently. This is read-only.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "provider": {"type": "STRING", "enum": ["zoho_mail"], "description": "Mailbox to use when clear from the user's request; omit if not specified."},
                "limit": {"type": "INTEGER", "description": "Number of messages to return, between 1 and 200. Defaults to 200 unless the user asks for fewer."},
            },
        },
    },
    {
        "name": "count_inbox_emails",
        "description": "Count the messages in the selected mailbox Inbox independently of the displayed list limit. Use whenever the user asks how many emails/messages are in the Inbox. Return the exact count only when exact is true; if exact is false, report the count as a lower bound and say the mailbox is larger than the checked range. This is read-only.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "provider": {"type": "STRING", "enum": ["zoho_mail"], "description": "Mailbox to count when clear from the user's request; omit if not specified."},
            },
        },
    },
    {
        "name": "search_emails",
        "description": "Search a connected mailbox for emails matching a subject, sender, topic, or keyword. Use the user's specific search words. This is read-only.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query": {"type": "STRING", "description": "A concise search phrase, subject, sender, or topic."},
                "provider": {"type": "STRING", "enum": ["zoho_mail"]},
                "limit": {"type": "INTEGER", "description": "Number of matching messages, between 1 and 200. Defaults to 200 unless the user asks for fewer."},
            },
            "required": ["query"],
        },
    },
    {
        "name": "read_email",
        "description": "Read the full body of a particular email. Prefer message_id from prior tool results; otherwise search by a specific subject/sender phrase. If multiple matches exist, ask the user to disambiguate instead of choosing arbitrarily.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query": {"type": "STRING", "description": "Specific subject or sender phrase to identify the email."},
                "message_id": {"type": "STRING", "description": "Exact message id from a prior email tool result, if known."},
                "account_id": {"type": "STRING", "description": "Account id returned by an earlier result; required with folder_id for reading a Zoho message by id."},
                "folder_id": {"type": "STRING", "description": "Folder id returned by an earlier result; required with account_id for reading a Zoho message by id."},
                "provider": {"type": "STRING", "enum": ["zoho_mail"]},
            },
        },
    },
    {
        "name": "prepare_email_reply",
        "description": "Prepare a reply to one specific Zoho Mail message and wait for the user's explicit CONFIRM. Search by a specific subject, sender, or topic. Never send without confirmation.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "provider": {"type": "STRING", "enum": ["zoho_mail"]},
                "query": {"type": "STRING", "description": "Specific subject, sender, or phrase identifying exactly one email to reply to."},
                "body": {"type": "STRING", "description": "The reply body to show the user before confirmation."},
            },
            "required": ["query", "body"],
        },
    },
    {
        "name": "list_email_drafts",
        "description": "List saved drafts in the connected Zoho Mail account. This is read-only.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "provider": {"type": "STRING", "enum": ["zoho_mail"]},
                "limit": {"type": "INTEGER", "description": "Number of drafts to return, between 1 and 20."},
            },
        },
    },
    {
        "name": "create_email_draft",
        "description": "Save a new email draft. This does not send an email. Use the user's requested recipient, subject, and message, and ask for missing details in the final answer when needed.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "provider": {"type": "STRING", "enum": ["zoho_mail"]},
                "to": {"type": "STRING", "description": "Recipient email address, if provided."},
                "subject": {"type": "STRING", "description": "Email subject."},
                "body": {"type": "STRING", "description": "Draft email body."},
            },
            "required": ["body"],
        },
    },
    {
        "name": "update_email_draft",
        "description": "Update an existing draft matching a specific subject or phrase. Use only when the user asks to edit/change a draft. If the match is ambiguous, do not modify anything and ask which draft.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "provider": {"type": "STRING", "enum": ["zoho_mail"]},
                "query": {"type": "STRING", "description": "Specific subject or phrase to find the existing draft."},
                "instructions": {"type": "STRING", "description": "Requested changes to the existing draft."},
            },
            "required": ["query", "instructions"],
        },
    },
    {
        "name": "prepare_email_to_send",
        "description": "Prepare an email and ask for explicit confirmation. This tool must never send directly. Use only when the user explicitly asks to send an email; show recipient, subject, and full body and wait for CONFIRM.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "provider": {"type": "STRING", "enum": ["zoho_mail"]},
                "to": {"type": "STRING", "description": "One recipient email address."},
                "subject": {"type": "STRING", "description": "Email subject."},
                "body": {"type": "STRING", "description": "Email body."},
            },
            "required": ["to", "subject", "body"],
        },
    },
    {
        "name": "prepare_email_deletion",
        "description": "Find matching emails and prepare a deletion-to-Trash confirmation preview. Never delete directly. Use only when the user explicitly asks to delete/remove email; ask for a filter if their request is broad.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "provider": {"type": "STRING", "enum": ["zoho_mail"]},
                "query": {"type": "STRING", "description": "Specific subject, sender, topic, or other limiting search phrase. Must not be empty or a broad all-mail request."},
                "limit": {"type": "INTEGER", "description": "Maximum number of matching messages to include in the preview, between 1 and 20."},
            },
            "required": ["query"],
        },
    },
    {
        "name": "prepare_email_draft_deletion",
        "description": "Find one saved draft by a specific subject or phrase and prepare deletion. Never delete directly; the user must confirm.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "provider": {"type": "STRING", "enum": ["zoho_mail"]},
                "query": {"type": "STRING", "description": "Specific draft subject or phrase. Broad all-drafts requests are not allowed."},
            },
            "required": ["query"],
        },
    },
]
