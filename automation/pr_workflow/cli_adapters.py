"""CLI adapters for Codex (`codex exec`) and Antigravity (`agy.EXE`)."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import subprocess
import tempfile
from typing import Any, Callable, Sequence
import uuid

from .config import (
    ALLOWED_CODEX_EFFORTS,
    DEFAULT_ANTIGRAVITY_EFFORT,
    DEFAULT_ANTIGRAVITY_MODEL,
    DEFAULT_CODEX_MODEL,
    resolve_antigravity_bin,
    resolve_codex_bin,
)
from .redact import redact_text
from .schemas import (
    INSPECTOR_OUTPUT_SCHEMA,
    MAIN_REVIEW_SCHEMA,
    InspectorOutput,
    MainReviewOutput,
    SchemaValidationError,
    write_schema_file,
)

ALLOWED_CODEX_SANDBOXES: tuple[str, ...] = ("read-only", "workspace-write")
DEFAULT_MAX_INLINE_PROMPT_BYTES = 16 * 1024

SubprocessRunner = Callable[..., subprocess.CompletedProcess[str]]


@dataclass(frozen=True)
class CodexRunResult:
    """Result from invoking the Codex specialist inspector CLI."""

    command: tuple[str, ...]
    returncode: int
    output: InspectorOutput | None
    raw_messages: tuple[str, ...]
    stderr: str
    error: str | None
    usage: dict[str, Any] | None = None


@dataclass(frozen=True)
class AntigravityRunResult:
    """Result from invoking the Antigravity main reviewer CLI."""

    command: tuple[str, ...]
    returncode: int
    output: MainReviewOutput | None
    conversation_id: str | None
    status: str | None
    raw_response: str
    stderr: str
    error: str | None
    usage: dict[str, Any] | None = None
    bundle_path: str | None = None


def _coerce_output_text(value: str | bytes | None) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


def _default_subprocess_run(
    cmd: Sequence[str],
    *,
    input_text: str | None = None,
    cwd: str | Path | None = None,
    timeout: int = 300,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        list(cmd),
        input=input_text,
        cwd=str(cwd) if cwd is not None else None,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )


def _extract_first_json_object(text: str) -> Any:
    """Decode the first JSON value from `text`, tolerating surrounding text."""
    stripped = text.strip()
    if not stripped:
        raise ValueError("Empty text cannot be decoded as JSON.")
    decoder = json.JSONDecoder()
    try:
        obj, _ = decoder.raw_decode(stripped)
        return obj
    except json.JSONDecodeError:
        idx = stripped.find("{")
        if idx < 0:
            raise
        obj, _ = decoder.raw_decode(stripped[idx:])
        return obj


def build_codex_command(
    *,
    codex_bin: str | Path,
    worktree_dir: str | Path,
    schema_path: str | Path,
    model: str = DEFAULT_CODEX_MODEL,
    effort: str = "high",
    sandbox: str = "workspace-write",
    windows_sandbox: str = "elevated",
    ephemeral: bool = True,
) -> list[str]:
    """Build the non-interactive `codex exec` argv list."""
    if effort not in ALLOWED_CODEX_EFFORTS:
        raise ValueError(
            f"Unsupported Codex reasoning effort {effort!r}; "
            f"allowed: {ALLOWED_CODEX_EFFORTS}."
        )
    if sandbox not in ALLOWED_CODEX_SANDBOXES:
        raise ValueError(
            f"Unsupported Codex sandbox mode {sandbox!r}; "
            f"allowed: {ALLOWED_CODEX_SANDBOXES}."
        )

    cmd: list[str] = [
        str(codex_bin),
        "exec",
        "--ignore-user-config",
        "-m",
        model,
        "-c",
        f'model_reasoning_effort="{effort}"',
        "-c",
        'approval_policy="never"',
    ]
    if sandbox == "workspace-write":
        cmd.extend(["-c", f'windows.sandbox="{windows_sandbox}"'])
    cmd.extend(["-s", sandbox, "-C", str(worktree_dir)])
    if ephemeral:
        cmd.append("--ephemeral")
    cmd.extend(["--output-schema", str(schema_path), "--json", "-"])
    return cmd


def _extract_agent_message_text(event: dict[str, Any]) -> str | None:
    event_type = event.get("type")
    if event_type == "item.completed":
        item = event.get("item")
        if isinstance(item, dict) and item.get("type") == "agent_message":
            text = item.get("text")
            if isinstance(text, str):
                return text
            content = item.get("content")
            if isinstance(content, list):
                parts = [
                    str(c.get("text", ""))
                    for c in content
                    if isinstance(c, dict) and isinstance(c.get("text"), str)
                ]
                if parts:
                    return "\n".join(parts)

    msg = event.get("msg")
    if isinstance(msg, dict) and msg.get("type") == "agent_message":
        text = msg.get("message")
        if isinstance(text, str):
            return text

    if isinstance(event.get("last_message"), str):
        return event["last_message"]
    return None


def parse_codex_jsonl(
    stdout: str,
) -> tuple[InspectorOutput | None, list[str], dict[str, Any] | None, str | None]:
    """Parse `codex exec --json` JSONL stream and validate `InspectorOutput`."""
    raw_messages: list[str] = []
    usage: dict[str, Any] | None = None
    stream_errors: list[str] = []

    for raw_line in (stdout or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict):
            continue

        event_type = event.get("type")
        if event_type == "turn.completed" and isinstance(event.get("usage"), dict):
            usage = event["usage"]
        elif event_type == "error":
            err_msg = event.get("message") or str(event)
            stream_errors.append(str(err_msg))
        elif event_type == "turn.failed":
            err_obj = event.get("error")
            if isinstance(err_obj, dict) and err_obj.get("message"):
                stream_errors.append(str(err_obj["message"]))
            else:
                stream_errors.append(str(event))

        msg_text = _extract_agent_message_text(event)
        if msg_text is not None:
            raw_messages.append(msg_text)

    parsed_output: InspectorOutput | None = None
    parse_error: str | None = None

    for candidate in reversed(raw_messages):
        try:
            payload = _extract_first_json_object(candidate)
            parsed_output = InspectorOutput.from_dict(payload)
            parse_error = None
            break
        except (ValueError, json.JSONDecodeError, SchemaValidationError) as exc:
            parse_error = f"Failed to parse Codex InspectorOutput: {exc}"

    if parsed_output is None and parse_error is None:
        if stream_errors:
            parse_error = "; ".join(stream_errors)
        else:
            parse_error = "Codex CLI produced no structured agent_message output."

    redacted_messages = [redact_text(m) for m in raw_messages]
    redacted_error = redact_text(parse_error) if parse_error else None
    return parsed_output, redacted_messages, usage, redacted_error


def run_codex_inspector(
    *,
    prompt: str,
    worktree_dir: str | Path,
    model: str = DEFAULT_CODEX_MODEL,
    effort: str = "high",
    sandbox: str = "workspace-write",
    codex_bin: str | Path | None = None,
    schema_path: str | Path | None = None,
    timeout: int = 600,
    runner: SubprocessRunner | None = None,
) -> CodexRunResult:
    """Invoke `codex exec` in `worktree_dir` with structured output validation."""
    resolved_bin = str(codex_bin) if codex_bin is not None else resolve_codex_bin()
    run_fn = runner or _default_subprocess_run
    redacted_prompt = redact_text(prompt)

    with tempfile.TemporaryDirectory(prefix="codex_schema_") as tmp_dir:
        target_schema = (
            Path(schema_path)
            if schema_path is not None
            else write_schema_file(
                INSPECTOR_OUTPUT_SCHEMA, Path(tmp_dir) / "inspector_schema.json"
            )
        )
        cmd = build_codex_command(
            codex_bin=resolved_bin,
            worktree_dir=worktree_dir,
            schema_path=target_schema,
            model=model,
            effort=effort,
            sandbox=sandbox,
        )
        try:
            proc = run_fn(
                cmd,
                input_text=redacted_prompt,
                cwd=worktree_dir,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired as exc:
            err_msg = redact_text(
                f"codex exec timed out after {timeout}s: {exc}"
            )
            return CodexRunResult(
                command=tuple(cmd),
                returncode=-1,
                output=None,
                raw_messages=(),
                stderr=redact_text(_coerce_output_text(exc.stderr)),
                error=err_msg,
                usage=None,
            )
        except (subprocess.SubprocessError, OSError) as exc:
            err_msg = redact_text(f"codex exec failed to execute: {exc}")
            return CodexRunResult(
                command=tuple(cmd),
                returncode=-1,
                output=None,
                raw_messages=(),
                stderr="",
                error=err_msg,
                usage=None,
            )

    output, raw_messages, usage, parse_error = parse_codex_jsonl(proc.stdout or "")
    redacted_stderr = redact_text(proc.stderr or "")
    error: str | None = None
    if proc.returncode != 0:
        error = parse_error or f"codex exec exited with status {proc.returncode}"
    elif output is None:
        error = parse_error

    return CodexRunResult(
        command=tuple(cmd),
        returncode=proc.returncode,
        output=output,
        raw_messages=tuple(raw_messages),
        stderr=redacted_stderr,
        error=redact_text(error) if error else None,
        usage=usage,
    )


def build_antigravity_command(
    *,
    agy_bin: str | Path,
    prompt: str,
    schema_path: str | Path,
    model: str = DEFAULT_ANTIGRAVITY_MODEL,
    effort: str = DEFAULT_ANTIGRAVITY_EFFORT,
    add_dirs: Sequence[str | Path] = (),
    mode: str = "plan",
    sandbox: bool = True,
    disable_slash_commands: bool = True,
    output_format: str = "json",
) -> list[str]:
    """Build the non-interactive `agy.EXE` argv list (`-p=<prompt>` always attached)."""
    cmd: list[str] = [
        str(agy_bin),
        "--model",
        model,
        "--effort",
        effort,
        "--output-format",
        output_format,
        "--json-schema",
        str(schema_path),
    ]
    if disable_slash_commands:
        cmd.append("--disable-slash-commands")
    if mode:
        cmd.extend(["--mode", mode])
    if sandbox:
        cmd.append("--sandbox")
    for directory in add_dirs:
        cmd.extend(["--add-dir", str(directory)])
    cmd.append(f"-p={prompt}")
    return cmd


def parse_antigravity_json(
    stdout: str,
) -> tuple[
    MainReviewOutput | None,
    str | None,
    str | None,
    str,
    dict[str, Any] | None,
    str | None,
]:
    """Parse `agy.EXE --output-format json --json-schema` output.

    Prefers `structured_output`, falling back to `json.JSONDecoder().raw_decode`
    on `response` only if `structured_output` is absent/None.
    """
    try:
        outer = _extract_first_json_object(stdout or "")
    except (ValueError, json.JSONDecodeError) as exc:
        return None, None, None, redact_text(stdout or ""), None, (
            f"Failed to decode Antigravity JSON output: {exc}"
        )

    if not isinstance(outer, dict):
        return None, None, None, redact_text(stdout or ""), None, (
            "Antigravity CLI JSON output was not an object."
        )

    conversation_id = (
        str(outer["conversation_id"])
        if outer.get("conversation_id") is not None
        else None
    )
    status = str(outer["status"]) if outer.get("status") is not None else None
    raw_response_str = str(outer.get("response") or "")
    usage = outer.get("usage") if isinstance(outer.get("usage"), dict) else None

    candidate_payload: Any = None
    if outer.get("structured_output") is not None:
        candidate_payload = outer["structured_output"]
    elif raw_response_str.strip():
        try:
            candidate_payload = _extract_first_json_object(raw_response_str)
        except (ValueError, json.JSONDecodeError) as exc:
            return (
                None,
                conversation_id,
                status,
                redact_text(raw_response_str),
                usage,
                f"Failed to parse fallback response JSON: {exc}",
            )

    if candidate_payload is None:
        return (
            None,
            conversation_id,
            status,
            redact_text(raw_response_str),
            usage,
            "Antigravity output contained neither structured_output nor response JSON.",
        )

    try:
        parsed_review = MainReviewOutput.from_dict(candidate_payload)
    except SchemaValidationError as exc:
        return (
            None,
            conversation_id,
            status,
            redact_text(raw_response_str),
            usage,
            f"Antigravity MainReviewOutput validation failed: {exc}",
        )

    return (
        parsed_review,
        conversation_id,
        status,
        redact_text(raw_response_str),
        usage,
        None,
    )


def run_antigravity_reviewer(
    *,
    prompt: str,
    repo_root: str | Path | None = None,
    bundle_dir: str | Path | None = None,
    schema_path: str | Path | None = None,
    agy_bin: str | Path | None = None,
    model: str = DEFAULT_ANTIGRAVITY_MODEL,
    effort: str = DEFAULT_ANTIGRAVITY_EFFORT,
    timeout: int = 300,
    max_inline_prompt_bytes: int = DEFAULT_MAX_INLINE_PROMPT_BYTES,
    runner: SubprocessRunner | None = None,
) -> AntigravityRunResult:
    """Invoke `agy.EXE` for Main Agent PR review with bundle fallback for large diffs."""
    resolved_bin = str(agy_bin) if agy_bin is not None else resolve_antigravity_bin()
    run_fn = runner or _default_subprocess_run
    redacted_prompt = redact_text(prompt)

    add_dirs: list[Path] = []
    if repo_root is not None:
        add_dirs.append(Path(repo_root))

    created_bundle_path: str | None = None

    with tempfile.TemporaryDirectory(prefix="agy_review_") as tmp_dir:
        tmp_path = Path(tmp_dir)
        target_schema = (
            Path(schema_path)
            if schema_path is not None
            else write_schema_file(
                MAIN_REVIEW_SCHEMA, tmp_path / "main_review_schema.json"
            )
        )

        effective_prompt = redacted_prompt
        if len(redacted_prompt.encode("utf-8")) > max_inline_prompt_bytes:
            target_bundle_dir = Path(bundle_dir) if bundle_dir is not None else tmp_path
            target_bundle_dir.mkdir(parents=True, exist_ok=True)
            bundle_file = (
                target_bundle_dir / f"review_bundle_{uuid.uuid4().hex[:12]}.md"
            )
            bundle_file.write_text(redacted_prompt, encoding="utf-8")
            created_bundle_path = str(bundle_file)
            if target_bundle_dir not in add_dirs:
                add_dirs.append(target_bundle_dir)
            effective_prompt = (
                f"Review the redacted PR review bundle at {bundle_file} and return "
                "ONLY JSON matching the provided --json-schema."
            )

        cmd = build_antigravity_command(
            agy_bin=resolved_bin,
            prompt=effective_prompt,
            schema_path=target_schema,
            model=model,
            effort=effort,
            add_dirs=add_dirs,
        )
        try:
            proc = run_fn(
                cmd,
                cwd=repo_root,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired as exc:
            err_msg = redact_text(
                f"agy.EXE timed out after {timeout}s: {exc}"
            )
            return AntigravityRunResult(
                command=tuple(cmd),
                returncode=-1,
                output=None,
                conversation_id=None,
                status="ERROR",
                raw_response="",
                stderr=redact_text(_coerce_output_text(exc.stderr)),
                error=err_msg,
                usage=None,
                bundle_path=created_bundle_path,
            )
        except (subprocess.SubprocessError, OSError) as exc:
            err_msg = redact_text(f"agy.EXE failed to execute: {exc}")
            return AntigravityRunResult(
                command=tuple(cmd),
                returncode=-1,
                output=None,
                conversation_id=None,
                status="ERROR",
                raw_response="",
                stderr="",
                error=err_msg,
                usage=None,
                bundle_path=created_bundle_path,
            )

    output, conv_id, status, raw_resp, usage, parse_error = parse_antigravity_json(
        proc.stdout or ""
    )
    redacted_stderr = redact_text(proc.stderr or "")
    error: str | None = None
    if proc.returncode != 0:
        error = parse_error or f"agy.EXE exited with status {proc.returncode}"
    elif status and status.upper() != "SUCCESS":
        error = parse_error or f"Antigravity status was {status}"
    elif output is None:
        error = parse_error

    return AntigravityRunResult(
        command=tuple(cmd),
        returncode=proc.returncode,
        output=output,
        conversation_id=conv_id,
        status=status,
        raw_response=raw_resp,
        stderr=redacted_stderr,
        error=redact_text(error) if error else None,
        usage=usage,
        bundle_path=created_bundle_path,
    )
