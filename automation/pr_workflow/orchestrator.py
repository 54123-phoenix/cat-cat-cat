"""Pipeline orchestration, sync checks, and redacted artifact reporting."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
from typing import Any, Sequence
import uuid

from .cli_adapters import SubprocessRunner
from .config import (
    DEFAULT_ANTIGRAVITY_EFFORT,
    DEFAULT_ANTIGRAVITY_MODEL,
    DEFAULT_CODEX_MODEL,
    DEFAULT_REPO,
    resolve_antigravity_bin,
    resolve_codex_bin,
    resolve_gh_bin,
    resolve_repo_root,
)
from .github_ops import (
    GhRunner,
    GitHubOpsError,
    ensure_labels,
    get_gh_auth_scopes,
    has_workflow_scope as gh_has_workflow_scope,
)
from .inspector_runner import GitRunner, InspectorRunOutcome, run_inspector_for_role
from .redact import redact_text
from .reviewer import ReviewDecision, review_pr
from .roles import InspectorRole, list_roles, resolve_roles


def generate_run_id() -> str:
    """Generate a sortable, collision-resistant run identifier."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return f"{stamp}-{uuid.uuid4().hex[:6]}"


def get_artifact_run_dir(repo_root: Path, run_id: str) -> Path:
    """Return `artifacts/pr_workflow/<run_id>` under `repo_root`."""
    return repo_root / "artifacts" / "pr_workflow" / run_id


def write_redacted_report(
    report: dict[str, Any],
    *,
    repo_root: Path,
    run_id: str,
) -> Path:
    """Serialize `report` to `artifacts/pr_workflow/<run_id>/report.json` with redaction."""
    run_dir = get_artifact_run_dir(repo_root, run_id)
    run_dir.mkdir(parents=True, exist_ok=True)
    report_path = run_dir / "report.json"
    serialized = json.dumps(report, indent=2, ensure_ascii=False) + "\n"
    report_path.write_text(redact_text(serialized), encoding="utf-8")
    return report_path


def _run_git_readonly(
    args: Sequence[str],
    *,
    cwd: Path,
    runner: GitRunner | None = None,
) -> subprocess.CompletedProcess[str]:
    if runner is not None:
        return runner(["git", "-C", str(cwd), *args], cwd=cwd, timeout=30)
    return subprocess.run(
        ["git", "-C", str(cwd), *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        check=False,
    )


def run_sync_check(
    *,
    repo: str = DEFAULT_REPO,
    repo_root: Path | None = None,
    gh_bin: str | Path | None = None,
    git_runner: GitRunner | None = None,
    gh_runner: GhRunner | None = None,
) -> dict[str, Any]:
    """Inspect local Git state, GitHub CLI auth scopes, and required CLI binaries."""
    root = (repo_root or resolve_repo_root()).resolve()

    remote_proc = _run_git_readonly(["remote", "-v"], cwd=root, runner=git_runner)
    branch_proc = _run_git_readonly(
        ["rev-parse", "--abbrev-ref", "HEAD"], cwd=root, runner=git_runner
    )
    head_proc = _run_git_readonly(["rev-parse", "HEAD"], cwd=root, runner=git_runner)
    status_proc = _run_git_readonly(
        ["status", "--porcelain"], cwd=root, runner=git_runner
    )

    binaries: dict[str, dict[str, Any]] = {}
    for key, resolver in (
        ("codex", resolve_codex_bin),
        ("antigravity", resolve_antigravity_bin),
        ("gh", resolve_gh_bin),
    ):
        try:
            resolved = resolver()
            binaries[key] = {"available": True, "path": resolved}
        except Exception as exc:  # noqa: BLE001
            binaries[key] = {"available": False, "error": redact_text(str(exc))}

    scopes: list[str] = []
    workflow_scope = False
    gh_auth_error: str | None = None
    try:
        scope_set = get_gh_auth_scopes(gh_bin=gh_bin, runner=gh_runner)
        scopes = sorted(scope_set)
        workflow_scope = "workflow" in scope_set
    except (GitHubOpsError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
        gh_auth_error = redact_text(str(exc))

    dirty_lines = [
        line for line in (status_proc.stdout or "").splitlines() if line.strip()
    ]
    remotes = [
        redact_text(line.strip())
        for line in (remote_proc.stdout or "").splitlines()
        if line.strip()
    ]

    return {
        "repo": repo,
        "repo_root": str(root),
        "git": {
            "branch": (branch_proc.stdout or "").strip(),
            "head": (head_proc.stdout or "").strip(),
            "clean": len(dirty_lines) == 0,
            "dirty_entries": [redact_text(line) for line in dirty_lines],
            "remotes": remotes,
        },
        "github_auth": {
            "scopes": scopes,
            "has_workflow_scope": workflow_scope,
            "error": gh_auth_error,
        },
        "models": {
            "inspector_model": DEFAULT_CODEX_MODEL,
            "reviewer_model": DEFAULT_ANTIGRAVITY_MODEL,
            "reviewer_effort": DEFAULT_ANTIGRAVITY_EFFORT,
        },
        "binaries": binaries,
    }


def list_roles_payload(*, has_workflow_scope: bool = False) -> dict[str, Any]:
    """Return a JSON-serializable summary of all 7 configured inspector roles."""
    roles = list_roles()
    return {
        "count": len(roles),
        "roles": [
            role.to_dict(has_workflow_scope=has_workflow_scope) for role in roles
        ],
    }


def run_inspect_pipeline(
    *,
    role_ids: Sequence[str] | None = None,
    repo: str = DEFAULT_REPO,
    repo_root: Path | None = None,
    base_ref: str = "origin/main",
    base_branch: str | None = None,
    dry_run: bool = False,
    create_pr: bool = False,
    review: bool = False,
    run_id: str | None = None,
    has_workflow_scope: bool | None = None,
    codex_bin: str | Path | None = None,
    agy_bin: str | Path | None = None,
    gh_bin: str | Path | None = None,
    codex_runner: SubprocessRunner | None = None,
    agy_runner: SubprocessRunner | None = None,
    git_runner: GitRunner | None = None,
    gh_runner: GhRunner | None = None,
    verify_runner: GitRunner | None = None,
) -> dict[str, Any]:
    """Run selected specialist inspectors, optionally open PRs & review, and save report."""
    root = (repo_root or resolve_repo_root()).resolve()
    effective_run_id = run_id or generate_run_id()
    selected_roles: list[InspectorRole] = resolve_roles(role_ids)
    effective_create_pr = bool(create_pr and not dry_run)

    if has_workflow_scope is None:
        try:
            effective_workflow_scope = gh_has_workflow_scope(
                gh_bin=gh_bin, runner=gh_runner
            )
        except (GitHubOpsError, RuntimeError, OSError, subprocess.SubprocessError):
            effective_workflow_scope = False
    else:
        effective_workflow_scope = has_workflow_scope

    if effective_create_pr or (review and not dry_run):
        ensure_labels(repo=repo, gh_bin=gh_bin, runner=gh_runner)

    run_dir = get_artifact_run_dir(root, effective_run_id)
    inspector_outcomes: list[InspectorRunOutcome] = []
    review_decisions: list[ReviewDecision] = []

    for role in selected_roles:
        outcome = run_inspector_for_role(
            role,
            run_id=effective_run_id,
            repo=repo,
            repo_root=root,
            base_ref=base_ref,
            base_branch=base_branch,
            dry_run=dry_run,
            create_pr=effective_create_pr,
            has_workflow_scope=effective_workflow_scope,
            codex_bin=codex_bin,
            gh_bin=gh_bin,
            codex_runner=codex_runner,
            git_runner=git_runner,
            gh_runner=gh_runner,
            verify_runner=verify_runner,
        )
        inspector_outcomes.append(outcome)

        if review and not dry_run and outcome.pr and outcome.pr.get("number"):
            decision = review_pr(
                pr_number=outcome.pr["number"],
                repo=repo,
                repo_root=root,
                bundle_dir=run_dir,
                dry_run=False,
                agy_bin=agy_bin,
                gh_bin=gh_bin,
                agy_runner=agy_runner,
                gh_runner=gh_runner,
            )
            review_decisions.append(decision)

    report: dict[str, Any] = {
        "mode": "inspect",
        "run_id": effective_run_id,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "repo": repo,
        "base_ref": base_ref,
        "dry_run": dry_run,
        "create_pr": effective_create_pr,
        "review": review,
        "has_workflow_scope": effective_workflow_scope,
        "roles_requested": [r.role_id for r in selected_roles],
        "inspectors": [o.to_dict() for o in inspector_outcomes],
        "reviews": [d.to_dict() for d in review_decisions],
    }
    report_path = write_redacted_report(
        report, repo_root=root, run_id=effective_run_id
    )
    report["report_path"] = str(report_path)
    return report


def run_review_pipeline(
    *,
    pr_number: int | str,
    repo: str = DEFAULT_REPO,
    repo_root: Path | None = None,
    dry_run: bool = False,
    run_id: str | None = None,
    agy_bin: str | Path | None = None,
    gh_bin: str | Path | None = None,
    agy_runner: SubprocessRunner | None = None,
    gh_runner: GhRunner | None = None,
) -> dict[str, Any]:
    """Run Main Reviewer on `pr_number`, apply fail-closed GitHub state, and save report."""
    root = (repo_root or resolve_repo_root()).resolve()
    effective_run_id = run_id or generate_run_id()
    run_dir = get_artifact_run_dir(root, effective_run_id)

    if not dry_run:
        ensure_labels(repo=repo, gh_bin=gh_bin, runner=gh_runner)

    decision = review_pr(
        pr_number=pr_number,
        repo=repo,
        repo_root=root,
        bundle_dir=run_dir,
        dry_run=dry_run,
        agy_bin=agy_bin,
        gh_bin=gh_bin,
        agy_runner=agy_runner,
        gh_runner=gh_runner,
    )

    report: dict[str, Any] = {
        "mode": "review",
        "run_id": effective_run_id,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "repo": repo,
        "dry_run": dry_run,
        "review": decision.to_dict(),
    }
    report_path = write_redacted_report(
        report, repo_root=root, run_id=effective_run_id
    )
    report["report_path"] = str(report_path)
    return report
