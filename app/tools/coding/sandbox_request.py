from __future__ import annotations

from dataclasses import asdict, dataclass

from app.tools.coding import MAX_CODE_LENGTH, SUPPORTED_LANGUAGES

MAX_EXECUTION_SECONDS = 5
MAX_OUTPUT_BYTES = 16_384
MAX_MEMORY_MB = 128


@dataclass(frozen=True)
class SandboxRequest:
    language: str
    code: str
    timeout_seconds: int = MAX_EXECUTION_SECONDS
    max_output_bytes: int = MAX_OUTPUT_BYTES
    max_memory_mb: int = MAX_MEMORY_MB


def build_sandbox_request(language: str, code: str) -> dict[str, object]:
    language = language.strip().lower()
    if language not in SUPPORTED_LANGUAGES:
        raise ValueError(
            f"I can run Python, JavaScript, TypeScript, Java, Kotlin, Go, Rust, C, C++ and SQL. "
            f"Tell me which one, or send the code with its language. (got: {language or 'nothing'})"
        )
    if len(code) > MAX_CODE_LENGTH:
        raise ValueError(f"code exceeds {MAX_CODE_LENGTH} characters")
    if not code.strip():
        raise ValueError("code must not be empty")
    request = SandboxRequest(language=language, code=code)
    return {**asdict(request), "execution": "disabled", "reason": "No runtime is enabled in this contract."}


def sandbox_execution_tool(payload: str) -> str:
    """Run the code, through agent 15.

    This used to end at build_sandbox_request, which validates the language and returns a
    description of what would be run. So the tool named "sandbox_execution" never executed
    anything: the model asked it to run code and got a JSON echo, and the AST whitelist, the CPU
    limit and the no-network rule were never reached.

    The runner is the same one the internal `execute_python_snippet` name uses. Only Python has a
    runner; another language says so plainly rather than returning a request object.
    """
    import json

    data = json.loads(payload)
    language = str(data.get("language") or "python").strip().lower()
    code = data.get("code", "")
    if not isinstance(code, str):
        raise ValueError("code must be a string")

    if language not in {"python", "py", "python3"}:
        return json.dumps(
            {
                "error": (
                    f"There is no runner for {language} here. Python runs; for anything else, "
                    "write the equivalent Python or run it yourself."
                )
            },
            ensure_ascii=False,
        )

    from app.tools.coding import sandbox as code_sandbox

    runner = code_sandbox
    outcome = runner.validate_and_execute(
        runner.SandboxToolCall("execute_python_snippet", {"code": code})
    )
    envelope = runner.envelope(outcome)
    return json.dumps(envelope.get("payload") or envelope, ensure_ascii=False)
