"""Secret detection and redaction utilities for logs, diffs, prompts, and PR bodies."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Callable

_REDACTED_MARKER_RE = re.compile(r"\[REDACTED:[A-Z0-9_]+\]")

# Placeholder/empty values that should not trigger false positives in env assignments.
_BENIGN_ENV_VALUES = frozenset(
    {
        '""',
        "''",
        "null",
        "none",
        "undefined",
        "false",
        "true",
        "changeme",
        "change-me",
        "placeholder",
        "example",
        "your_secret_here",
        "your-secret-here",
    }
)

_CODE_EXPR_PREFIXES = (
    "os.environ",
    "os.getenv",
    "process.env",
    "settings.",
    "config.",
    "self.",
    "request.",
    "payload.",
    "form.",
    "user.",
)
_FUNC_CALL_RE = re.compile(
    r"^(?:[A-Za-z_][A-Za-z0-9_.]*\(.*\)|[A-Za-z_][A-Za-z0-9_.]*\([^)]*)$"
)


@dataclass(frozen=True)
class SecretMatch:
    """Non-sensitive metadata describing a detected secret match."""

    rule_name: str
    line_number: int
    redacted_snippet: str


@dataclass(frozen=True)
class _RedactionRule:
    name: str
    pattern: re.Pattern[str]
    replacer: Callable[[re.Match[str]], str]
    validator: Callable[[re.Match[str]], bool] | None = None


def _is_non_empty_env_secret(match: re.Match[str]) -> bool:
    value = match.group(2)
    stripped = value.strip().rstrip(",;")
    if not stripped:
        return False
    if _REDACTED_MARKER_RE.fullmatch(stripped):
        return False
    if stripped.startswith("${") and stripped.endswith("}"):
        return False
    if stripped.startswith("<") and stripped.endswith(">"):
        return False
    lower = stripped.lower()
    if lower in _BENIGN_ENV_VALUES:
        return False
    # Strip matching surrounding quotes to check emptiness or placeholders
    is_quoted = (
        len(stripped) >= 2
        and stripped[0] == stripped[-1]
        and stripped[0] in ('"', "'")
    )
    if is_quoted:
        inner = stripped[1:-1].strip()
        if not inner or inner.lower() in _BENIGN_ENV_VALUES:
            return False
        return True
    # URI credentials (e.g. postgres://user:my(pass)word@host/db) are always secrets,
    # even when the password contains parentheses or brackets.
    if "://" in stripped:
        return True
    # Ignore obvious unquoted code expressions (function calls, grouped literals, env lookups)
    if stripped.startswith(("(", "[", "{")):
        return False
    if _FUNC_CALL_RE.match(stripped):
        return False
    if any(lower.startswith(prefix) for prefix in _CODE_EXPR_PREFIXES):
        return False
    return True


def _replace_full(rule_name: str) -> Callable[[re.Match[str]], str]:
    marker = f"[REDACTED:{rule_name}]"
    return lambda _m: marker


def _replace_env_assignment(match: re.Match[str]) -> str:
    prefix = match.group(1)
    return f"{prefix}[REDACTED:SENSITIVE_ENV_ASSIGNMENT]"


_RULES: tuple[_RedactionRule, ...] = (
    _RedactionRule(
        name="PRIVATE_KEY",
        pattern=re.compile(
            r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----"
            r"(?:(?:(?!-----BEGIN )[\s\S])*?-----END [A-Z0-9 ]*PRIVATE KEY-----)?"
        ),
        replacer=_replace_full("PRIVATE_KEY"),
    ),
    _RedactionRule(
        name="GITHUB_TOKEN",
        pattern=re.compile(r"\b(?:gho|ghp|ghs|github_pat)_[A-Za-z0-9_]+"),
        replacer=_replace_full("GITHUB_TOKEN"),
    ),
    _RedactionRule(
        name="LLM_API_KEY",
        pattern=re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"),
        replacer=_replace_full("LLM_API_KEY"),
    ),
    _RedactionRule(
        name="BEARER_TOKEN",
        pattern=re.compile(r"\bBearer\s+(?!\[REDACTED:)[A-Za-z0-9\-._~+/]+=*"),
        replacer=_replace_full("BEARER_TOKEN"),
    ),
    _RedactionRule(
        name="JWT_TOKEN",
        pattern=re.compile(
            r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"
        ),
        replacer=_replace_full("JWT_TOKEN"),
    ),
    _RedactionRule(
        name="SENSITIVE_ENV_ASSIGNMENT",
        pattern=re.compile(
            r"(?i)(\b(?:JWT_SECRET|ADMIN_PASSWORD|DEMO_PASSWORD|AGENT_API_KEY|"
            r"WECHAT_SECRET|DATABASE_URL|REDIS_URL|PASSWORD|SECRET|TOKEN|API_KEY)"
            r"""\s*(?<![=!<>])=(?![=>])\s*)(?!\[REDACTED:)("[^"\r\n]*"|'[^'\r\n]*'|[^\s#]+)"""
        ),
        replacer=_replace_env_assignment,
        validator=_is_non_empty_env_secret,
    ),
)


def redact_text(text: str) -> str:
    """Mask all known secret and credential patterns with `[REDACTED:<RULE>]`."""
    if not text:
        return text

    result = text
    for rule in _RULES:
        def _sub(match: re.Match[str], r: _RedactionRule = rule) -> str:
            if r.validator is not None and not r.validator(match):
                return match.group(0)
            return r.replacer(match)

        result = rule.pattern.sub(_sub, result)
    return result


def scan_secrets(text: str, *, base_line: int = 1) -> list[SecretMatch]:
    """Scan `text` for unredacted secrets without triggering on `[REDACTED:...]`."""
    if not text:
        return []

    matches: list[SecretMatch] = []
    for offset, line in enumerate(text.splitlines()):
        line_no = base_line + offset
        # Mask already-redacted markers when scanning to prevent false positives,
        # while still preserving rule evaluation on unredacted portions of the line.
        working = line
        for rule in _RULES:
            found_on_rule = False

            def _scan_sub(match: re.Match[str], r: _RedactionRule = rule) -> str:
                nonlocal found_on_rule
                if r.validator is not None and not r.validator(match):
                    return match.group(0)
                found_on_rule = True
                return r.replacer(match)

            next_working = rule.pattern.sub(_scan_sub, working)
            if found_on_rule:
                matches.append(
                    SecretMatch(
                        rule_name=rule.name,
                        line_number=line_no,
                        redacted_snippet=redact_text(line).strip(),
                    )
                )
            working = next_working
    return matches


def scan_diff_added_lines(diff_text: str) -> list[SecretMatch]:
    """Scan only added lines (`+...`, excluding `+++ ...` headers) in a unified diff."""
    if not diff_text:
        return []

    matches: list[SecretMatch] = []
    for idx, raw_line in enumerate(diff_text.splitlines(), start=1):
        if raw_line.startswith("+") and not raw_line.startswith("+++ "):
            added_content = raw_line[1:]
            matches.extend(scan_secrets(added_content, base_line=idx))
    return matches
