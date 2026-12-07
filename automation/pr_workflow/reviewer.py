"""Main Reviewer engine: deterministic pre-gate, Antigravity review, fail-closed reconciliation."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
from typing import Any, Sequence

from .cli_adapters import AntigravityRunResult, SubprocessRunner, run_antigravity_reviewer
from .config import (
    DEFAULT_ANTIGRAVITY_EFFORT,
    DEFAULT_ANTIGRAVITY_MODEL,
    DEFAULT_REPO,
    LABEL_BLOCKED,
    LABEL_PASS,
    STATUS_CONTEXT,
    resolve_repo_root,
)
from .github_ops import (
    GhRunner,
    apply_pr_labels,
    get_pr,
    get_pr_diff,
    post_pr_review_comment,
    set_commit_status,
)
from .inspector_runner import count_diff_lines
from .redact import SecretMatch, redact_text, scan_diff_added_lines, scan_secrets
from .roles import normalize_rel_path
from .schemas import MAIN_REVIEW_SCHEMA, MainReviewOutput

MAX_LOW_RISK_FILES = 4
MAX_LOW_RISK_LINES = 120

HIGH_SENSITIVITY_EXACT_PATHS: frozenset[str] = frozenset(
    {
        "cat-backend/app/api/auth.py",
        "cat-backend/app/api/admin.py",
        "automation/pr_workflow/redact.py",
    }
)

HIGH_SENSITIVITY_DIR_PREFIXES: tuple[str, ...] = (
    "cat-backend/app/config/",
    "cat-backend/app/middleware/",
    "cat-backend/alembic/versions/",
    ".github/workflows/",
)

_DANGEROUS_ADDED_LINE_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("debug_auth_bypass", re.compile(r"\bDEBUG_AUTH_BYPASS\b")),
    ("tls_verify_disabled", re.compile(r"\bverify\s*=\s*False\b")),
    ("subprocess_shell_true", re.compile(r"\bshell\s*=\s*True\b")),
    ("dynamic_eval_exec", re.compile(r"\b(?:eval|exec)\s*\(")),
    (
        "cors_wildcard_origin",
        re.compile(r"""allow_origins\s*=\s*\[\s*["']\*["']\s*\]"""),
    ),
    (
        "sql_fstring_interpolation",
        re.compile(
            r"""(?:(?:text|execute)\(\s*f["']|f["']\s*(?:SELECT|INSERT|UPDATE|DELETE|DROP|ALTER)\b)""",
            re.IGNORECASE,
        ),
    ),
    ("react_dangerous_html", re.compile(r"\bdangerouslySetInnerHTML\b")),
    ("os_system_call", re.compile(r"\bos\.system\s*\(")),
    ("unsafe_pickle_load", re.compile(r"\bpickle\.loads?\s*\(")),
    ("chmod_777", re.compile(r"\bchmod\s+777\b")),
)

_DIFF_HEADER_FILE_RE = re.compile(r"^\+\+\+\s+b/(.+)$", re.MULTILINE)
_VERIFY_FAILED_BODY_RE = re.compile(
    r"(?:Verification Status\*\*:\s*`?FAILED`?|`FAIL`\s+`[a-zA-Z0-9_-]+`)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class PRContext:
    """Normalized PR metadata + diff input for Main Reviewer evaluation."""

    number: int | str
    title: str
    body: str
    head_ref: str
    head_sha: str
    base_ref: str
    diff_text: str
    changed_files: tuple[str, ...] = ()
    additions: int = 0
    deletions: int = 0
    url: str = ""
    labels: tuple[str, ...] = ()
    merged: bool = False
    verification_failed: bool = False

    @property
    def total_changed_lines(self) -> int:
        if self.additions or self.deletions:
            return self.additions + self.deletions
        adds, dels = count_diff_lines(self.diff_text)
        return adds + dels

    @classmethod
    def from_github(cls, pr_data: dict[str, Any], diff_text: str) -> "PRContext":
        raw_files = pr_data.get("files")
        file_paths: list[str] = []
        if isinstance(raw_files, list):
            for entry in raw_files:
                if isinstance(entry, dict) and isinstance(entry.get("path"), str):
                    try:
                        file_paths.append(normalize_rel_path(entry["path"]))
                    except ValueError:
                        file_paths.append(entry["path"])
        if not file_paths and diff_text:
            seen: set[str] = set()
            for match in _DIFF_HEADER_FILE_RE.finditer(diff_text):
                raw_path = match.group(1).strip()
                if raw_path == "/dev/null":
                    continue
                try:
                    norm = normalize_rel_path(raw_path)
                except ValueError:
                    norm = raw_path
                if norm not in seen:
                    seen.add(norm)
                    file_paths.append(norm)

        raw_labels = pr_data.get("labels")
        label_names: list[str] = []
        if isinstance(raw_labels, list):
            for lbl in raw_labels:
                if isinstance(lbl, dict) and isinstance(lbl.get("name"), str):
                    label_names.append(lbl["name"])
                elif isinstance(lbl, str):
                    label_names.append(lbl)

        adds = int(pr_data.get("additions") or 0)
        dels = int(pr_data.get("deletions") or 0)
        if not adds and not dels and diff_text:
            adds, dels = count_diff_lines(diff_text)

        return cls(
            number=pr_data.get("number", 0),
            title=str(pr_data.get("title") or ""),
            body=str(pr_data.get("body") or ""),
            head_ref=str(pr_data.get("headRefName") or ""),
            head_sha=str(pr_data.get("headRefOid") or ""),
            base_ref=str(pr_data.get("baseRefName") or "main"),
            diff_text=diff_text or "",
            changed_files=tuple(file_paths),
            additions=adds,
            deletions=dels,
            url=str(pr_data.get("url") or ""),
            labels=tuple(label_names),
            merged=bool(pr_data.get("merged")),
            verification_failed=bool(pr_data.get("verification_failed")),
        )


@dataclass(frozen=True)
class PreGateResult:
    """Result of deterministic pre-gate checks prior to/overriding LLM judgment."""

    passed: bool
    reasons: tuple[str, ...]
    secret_matches: tuple[SecretMatch, ...]
    sensitive_paths: tuple[str, ...]
    dangerous_patterns: tuple[str, ...]
    changed_files_count: int
    changed_lines_count: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "reasons": list(self.reasons),
            "secret_matches": [
                {
                    "rule_name": m.rule_name,
                    "line_number": m.line_number,
                    "redacted_snippet": m.redacted_snippet,
                }
                for m in self.secret_matches
            ],
            "sensitive_paths": list(self.sensitive_paths),
            "dangerous_patterns": list(self.dangerous_patterns),
            "changed_files_count": self.changed_files_count,
            "changed_lines_count": self.changed_lines_count,
        }


@dataclass(frozen=True)
class ReviewDecision:
    """Final fail-closed Main Reviewer verdict and GitHub synchronization record."""

    pr_number: int | str
    verdict: str
    passed: bool
    dry_run: bool
    merged: bool
    applied_label: str
    removed_label: str
    commit_status_state: str
    pre_gate: PreGateResult
    llm_output: MainReviewOutput | None
    antigravity_error: str | None
    comment_body: str
    github_applied: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "pr_number": self.pr_number,
            "verdict": self.verdict,
            "passed": self.passed,
            "dry_run": self.dry_run,
            "merged": self.merged,
            "applied_label": self.applied_label,
            "removed_label": self.removed_label,
            "commit_status_state": self.commit_status_state,
            "pre_gate": self.pre_gate.to_dict(),
            "llm_output": self.llm_output.to_dict() if self.llm_output else None,
            "antigravity_error": redact_text(self.antigravity_error)
            if self.antigravity_error
            else None,
            "comment_body": redact_text(self.comment_body),
            "github_applied": self.github_applied,
        }


def is_high_sensitivity_path(rel_path: str) -> bool:
    """Return True if `rel_path` targets an auth, config, migration, CI, or secret file."""
    try:
        norm = normalize_rel_path(rel_path)
    except ValueError:
        return True

    if norm in HIGH_SENSITIVITY_EXACT_PATHS:
        return True
    for prefix in HIGH_SENSITIVITY_DIR_PREFIXES:
        if norm.startswith(prefix):
            return True

    name = PurePosixPath(norm).name
    if name == ".env" or name.startswith(".env."):
        return True
    return False


def scan_dangerous_diff_patterns(diff_text: str) -> list[str]:
    """Scan added lines (`+...`) in `diff_text` for high-risk security patterns."""
    hits: list[str] = []
    seen: set[str] = set()
    for line_no, raw_line in enumerate((diff_text or "").splitlines(), start=1):
        if not raw_line.startswith("+") or raw_line.startswith("+++ "):
            continue
        content = raw_line[1:]
        for pattern_name, regex in _DANGEROUS_ADDED_LINE_RULES:
            if regex.search(content):
                label = f"{pattern_name}@line:{line_no}"
                if label not in seen:
                    seen.add(label)
                    hits.append(label)
        # Flag unsafe yaml.load(...) unless SafeLoader is specified on the same line
        if "yaml.load(" in content and "SafeLoader" not in content:
            label = f"unsafe_yaml_load@line:{line_no}"
            if label not in seen:
                seen.add(label)
                hits.append(label)
    return hits


def evaluate_deterministic_pre_gate(ctx: PRContext) -> PreGateResult:
    """Run deterministic security, path-sensitivity, complexity, and verification checks."""
    reasons: list[str] = []

    diff_secrets = scan_diff_added_lines(ctx.diff_text)
    meta_secrets = scan_secrets(f"{ctx.title}\n{ctx.body}")
    all_secrets = tuple([*diff_secrets, *meta_secrets])
    if all_secrets:
        rules = sorted({m.rule_name for m in all_secrets})
        reasons.append(
            f"Secret/credential pattern detected ({', '.join(rules)}; {len(all_secrets)} match(es))."
        )

    sensitive_paths = tuple(
        sorted({p for p in ctx.changed_files if is_high_sensitivity_path(p)})
    )
    if sensitive_paths:
        reasons.append(
            f"High-sensitivity path(s) modified: {', '.join(sensitive_paths)}."
        )

    dangerous_patterns = tuple(scan_dangerous_diff_patterns(ctx.diff_text))
    if dangerous_patterns:
        reasons.append(
            f"Dangerous code pattern(s) detected in diff: {', '.join(dangerous_patterns)}."
        )

    changed_files_count = len(ctx.changed_files)
    changed_lines_count = ctx.total_changed_lines
    if changed_files_count > MAX_LOW_RISK_FILES:
        reasons.append(
            f"Blast radius exceeds low-risk file limit ({changed_files_count} > {MAX_LOW_RISK_FILES})."
        )
    if changed_lines_count > MAX_LOW_RISK_LINES:
        reasons.append(
            f"Blast radius exceeds low-risk line limit ({changed_lines_count} > {MAX_LOW_RISK_LINES})."
        )

    if ctx.verification_failed or _VERIFY_FAILED_BODY_RE.search(ctx.body or ""):
        reasons.append("PR verification checks reported failure.")

    return PreGateResult(
        passed=not reasons,
        reasons=tuple(reasons),
        secret_matches=all_secrets,
        sensitive_paths=sensitive_paths,
        dangerous_patterns=dangerous_patterns,
        changed_files_count=changed_files_count,
        changed_lines_count=changed_lines_count,
    )


def build_reviewer_prompt(ctx: PRContext, pre_gate: PreGateResult) -> str:
    """Build a secret-redacted prompt for Antigravity Main Reviewer (`gemini-4-neon-high`)."""
    safe_title = redact_text(ctx.title)
    safe_body = redact_text(ctx.body)
    safe_diff = redact_text(ctx.diff_text)
    files_list = "\n".join(f"- {p}" for p in ctx.changed_files) or "- (none)"
    pre_gate_json = json.dumps(pre_gate.to_dict(), indent=2, ensure_ascii=False)
    schema_json = json.dumps(MAIN_REVIEW_SCHEMA, indent=2)

    return (
        "You are the Main Reviewer Agent for repository `54123-phoenix/cat-cat-cat`.\n"
        "Apply R3 fail-closed grading rules:\n"
        "- Return `verdict: \"PASS\"` ONLY when the change is obvious, simple, low-risk, "
        "has ZERO security or data-leak risk, and deterministic pre-gate is clear.\n"
        "- Return `verdict: \"BLOCKED\"` for ANY potential security risk, secret/data leak, "
        "auth/DB/CI sensitivity, broad blast radius, or uncertainty.\n"
        "- NEVER assume auto-merge; merge remains strictly manual for the human.\n\n"
        f"PR #{ctx.number}: {safe_title}\n"
        f"Branches: {ctx.head_ref} -> {ctx.base_ref}\n"
        f"Stats: {len(ctx.changed_files)} file(s), +{ctx.additions} / -{ctx.deletions}\n\n"
        "Changed Files:\n"
        f"{files_list}\n\n"
        "Deterministic Pre-Gate Signals:\n"
        f"{pre_gate_json}\n\n"
        "PR Description (Redacted):\n"
        f"{safe_body}\n\n"
        "Unified Diff (Redacted):\n"
        "```diff\n"
        f"{safe_diff}\n"
        "```\n\n"
        "Return ONLY JSON matching this schema:\n"
        f"{schema_json}\n"
    )


def format_review_comment(
    *,
    verdict: str,
    pre_gate: PreGateResult,
    llm_output: MainReviewOutput | None,
    antigravity_error: str | None,
) -> str:
    """Format the redacted GitHub PR review comment with machine-readable marker."""
    if verdict == "PASS":
        banner = "✅ MAIN AGENT REVIEW: PASSED (Awaiting Manual Merge)"
        marker = "<!-- main-reviewer:PASS -->"
        merge_notice = (
            "**Human Gate**: Auto-merge is disabled. "
            "Main Agent marked this low-risk PR as passed; manual human confirmation is required to merge."
        )
    else:
        banner = "🛑 MAIN AGENT REVIEW: BLOCKED — NEEDS HUMAN APPROVAL"
        marker = "<!-- main-reviewer:BLOCKED -->"
        merge_notice = (
            "**Human Gate**: Auto-merge is disabled. "
            "This PR is blocked and MUST NOT be marked passed or merged without explicit human approval."
        )

    pre_gate_lines = (
        "\n".join(f"- {r}" for r in pre_gate.reasons)
        if pre_gate.reasons
        else "- Clear (no deterministic risk triggers)"
    )

    if llm_output is not None:
        sec_findings = (
            "\n".join(f"- {f}" for f in llm_output.security_findings)
            if llm_output.security_findings
            else "- None reported"
        )
        llm_block = (
            f"- **Model**: `{DEFAULT_ANTIGRAVITY_MODEL}` (effort: `{DEFAULT_ANTIGRAVITY_EFFORT}`)\n"
            f"- **LLM Verdict**: `{llm_output.verdict}` | **Risk**: `{llm_output.risk_level}` | "
            f"**Security/Leak Risk**: `{llm_output.has_security_or_leak_risk}` | "
            f"**Obvious & Simple**: `{llm_output.is_obvious_and_simple}`\n"
            f"- **Rationale**: {llm_output.rationale}\n\n"
            "#### Security Findings\n"
            f"{sec_findings}"
        )
    else:
        llm_block = (
            f"- **Model**: `{DEFAULT_ANTIGRAVITY_MODEL}` (effort: `{DEFAULT_ANTIGRAVITY_EFFORT}`)\n"
            f"- **LLM Status**: Failed/unavailable (fail-closed -> BLOCKED)\n"
            f"- **Error**: {antigravity_error or 'No structured review output returned.'}"
        )

    comment = (
        f"{marker}\n"
        f"### {banner}\n\n"
        f"{merge_notice}\n\n"
        "#### Deterministic Pre-Gate\n"
        f"- **Status**: `{'CLEAR' if pre_gate.passed else 'TRIGGERED'}` "
        f"(`{pre_gate.changed_files_count}` file(s), `{pre_gate.changed_lines_count}` line(s))\n"
        f"{pre_gate_lines}\n\n"
        "#### Antigravity Main Reviewer Assessment\n"
        f"{llm_block}\n"
    )
    return redact_text(comment)


def review_pr(
    *,
    pr_number: int | str | None = None,
    pr_context: PRContext | None = None,
    repo: str = DEFAULT_REPO,
    repo_root: Path | None = None,
    bundle_dir: Path | None = None,
    dry_run: bool = False,
    agy_bin: str | Path | None = None,
    gh_bin: str | Path | None = None,
    agy_timeout: int = 300,
    agy_runner: SubprocessRunner | None = None,
    gh_runner: GhRunner | None = None,
) -> ReviewDecision:
    """Evaluate a PR with Deterministic Pre-Gate + Antigravity and apply fail-closed GitHub state."""
    root = (repo_root or resolve_repo_root()).resolve()

    if pr_context is None:
        if pr_number is None:
            raise ValueError("Either `pr_number` or `pr_context` must be provided.")
        pr_data = get_pr(
            repo=repo,
            pr_number=pr_number,
            gh_bin=gh_bin,
            runner=gh_runner,
        )
        diff_text = get_pr_diff(
            repo=repo,
            pr_number=pr_number,
            gh_bin=gh_bin,
            runner=gh_runner,
        )
        ctx = PRContext.from_github(pr_data, diff_text)
    else:
        ctx = pr_context

    pre_gate = evaluate_deterministic_pre_gate(ctx)
    prompt = build_reviewer_prompt(ctx, pre_gate)

    agy_res: AntigravityRunResult | None = None
    llm_output: MainReviewOutput | None = None
    antigravity_error: str | None = None
    try:
        agy_res = run_antigravity_reviewer(
            prompt=prompt,
            repo_root=root,
            bundle_dir=bundle_dir,
            agy_bin=agy_bin,
            model=DEFAULT_ANTIGRAVITY_MODEL,
            effort=DEFAULT_ANTIGRAVITY_EFFORT,
            timeout=agy_timeout,
            runner=agy_runner,
        )
        llm_output = agy_res.output
        antigravity_error = agy_res.error
        if agy_res.returncode != 0 and not antigravity_error:
            antigravity_error = f"Antigravity exited with status {agy_res.returncode}"
    except (subprocess.SubprocessError, OSError, RuntimeError) as exc:
        antigravity_error = redact_text(
            f"Antigravity reviewer failed ({type(exc).__name__}): {exc}"
        )
        llm_output = None

    # Fail-closed final reconciliation (R3)
    final_passed = bool(
        pre_gate.passed
        and agy_res is not None
        and agy_res.returncode == 0
        and not antigravity_error
        and llm_output is not None
        and llm_output.verdict == "PASS"
        and llm_output.risk_level == "low"
        and (not llm_output.has_security_or_leak_risk)
        and llm_output.is_obvious_and_simple
    )
    verdict = "PASS" if final_passed else "BLOCKED"

    applied_label = LABEL_PASS if final_passed else LABEL_BLOCKED
    removed_label = LABEL_BLOCKED if final_passed else LABEL_PASS
    commit_status_state = "success" if final_passed else "failure"
    status_desc = (
        f"Main Reviewer ({DEFAULT_ANTIGRAVITY_MODEL}) passed; manual merge required"
        if final_passed
        else "Intercepted: security/data-leak/high-risk/uncertain; needs human approval"
    )

    comment_body = format_review_comment(
        verdict=verdict,
        pre_gate=pre_gate,
        llm_output=llm_output,
        antigravity_error=antigravity_error,
    )

    github_applied = False
    if not dry_run:
        apply_pr_labels(
            repo=repo,
            pr_number=ctx.number,
            add_labels=(applied_label,),
            remove_labels=(removed_label,),
            gh_bin=gh_bin,
            runner=gh_runner,
        )
        post_pr_review_comment(
            repo=repo,
            pr_number=ctx.number,
            body=comment_body,
            gh_bin=gh_bin,
            runner=gh_runner,
        )
        if ctx.head_sha:
            set_commit_status(
                repo=repo,
                sha=ctx.head_sha,
                state=commit_status_state,
                description=status_desc,
                context=STATUS_CONTEXT,
                target_url=ctx.url or None,
                gh_bin=gh_bin,
                runner=gh_runner,
            )
        github_applied = True

    return ReviewDecision(
        pr_number=ctx.number,
        verdict=verdict,
        passed=final_passed,
        dry_run=dry_run,
        merged=False,
        applied_label=applied_label,
        removed_label=removed_label,
        commit_status_state=commit_status_state,
        pre_gate=pre_gate,
        llm_output=llm_output,
        antigravity_error=antigravity_error,
        comment_body=comment_body,
        github_applied=github_applied,
    )
