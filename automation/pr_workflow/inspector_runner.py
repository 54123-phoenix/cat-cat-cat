"""Isolated git worktree execution, post-Codex guards, and PR creation for inspectors."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Any, Callable, Sequence

from .cli_adapters import CodexRunResult, SubprocessRunner, run_codex_inspector
from .config import DEFAULT_REPO, LABEL_AUTOMATED, get_worktree_root, resolve_repo_root
from .github_ops import GhRunner, GitHubOpsError, create_pr as gh_create_pr
from .redact import SecretMatch, redact_text, scan_diff_added_lines
from .roles import (
    InspectorRole,
    build_inspector_prompt,
    is_path_allowed,
    normalize_rel_path,
)
from .schemas import InspectorOutput

GitRunner = Callable[..., subprocess.CompletedProcess[str]]


@dataclass(frozen=True)
class VerificationCheckResult:
    """Result of a single lightweight local verification check."""

    name: str
    command: str
    returncode: int
    passed: bool
    skipped: bool = False
    summary: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "command": self.command,
            "returncode": self.returncode,
            "passed": self.passed,
            "skipped": self.skipped,
            "summary": redact_text(self.summary),
        }


@dataclass(frozen=True)
class InspectorRunOutcome:
    """Complete redacted outcome of running one specialist inspector role."""

    run_id: str
    role_id: str
    dimension_zh: str
    dimension_en: str
    model: str
    effort: str
    dry_run: bool
    status: str
    base_ref: str
    branch_name: str | None = None
    worktree_path: str | None = None
    changed_files: tuple[str, ...] = ()
    additions: int = 0
    deletions: int = 0
    codex_output: InspectorOutput | None = None
    verification_checks: tuple[VerificationCheckResult, ...] = ()
    verification_passed: bool = True
    secret_matches: tuple[SecretMatch, ...] = ()
    pr: dict[str, Any] | None = None
    error: str | None = None
    redacted_diff_preview: str = ""
    worktree_cleaned: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "role_id": self.role_id,
            "dimension_zh": self.dimension_zh,
            "dimension_en": self.dimension_en,
            "model": self.model,
            "effort": self.effort,
            "dry_run": self.dry_run,
            "status": self.status,
            "base_ref": self.base_ref,
            "branch_name": self.branch_name,
            "worktree_path": self.worktree_path,
            "changed_files": list(self.changed_files),
            "diff_stats": {
                "changed_files": len(self.changed_files),
                "additions": self.additions,
                "deletions": self.deletions,
                "changed_lines": self.additions + self.deletions,
            },
            "codex_output": self.codex_output.to_dict() if self.codex_output else None,
            "verification_checks": [c.to_dict() for c in self.verification_checks],
            "verification_passed": self.verification_passed,
            "secret_matches": [
                {
                    "rule_name": m.rule_name,
                    "line_number": m.line_number,
                    "redacted_snippet": m.redacted_snippet,
                }
                for m in self.secret_matches
            ],
            "pr": self.pr,
            "error": redact_text(self.error) if self.error else None,
            "worktree_cleaned": self.worktree_cleaned,
        }


def _default_run(
    cmd: Sequence[str],
    *,
    cwd: str | Path | None = None,
    env: dict[str, str] | None = None,
    timeout: int = 120,
) -> subprocess.CompletedProcess[str]:
    merged_env: dict[str, str] | None = None
    if env:
        merged_env = os.environ.copy()
        merged_env.update(env)
    return subprocess.run(
        list(cmd),
        cwd=str(cwd) if cwd is not None else None,
        env=merged_env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )


def _run_git(
    args: Sequence[str],
    *,
    cwd: Path,
    runner: GitRunner | None = None,
    timeout: int = 120,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    run_fn = runner or _default_run
    cmd = ["git", "-C", str(cwd), *args]
    proc = run_fn(cmd, cwd=cwd, timeout=timeout)
    if check and proc.returncode != 0:
        err = redact_text((proc.stderr or proc.stdout or "").strip())
        raise RuntimeError(f"git {' '.join(args)} failed (exit={proc.returncode}): {err}")
    return proc


def parse_git_status_porcelain_z(raw_output: str) -> list[str]:
    """Parse `git status --porcelain -z` into normalized repository-relative paths."""
    if not raw_output:
        return []
    tokens = raw_output.split("\0")
    paths: list[str] = []
    seen: set[str] = set()
    idx = 0
    while idx < len(tokens):
        entry = tokens[idx]
        idx += 1
        if not entry or len(entry) < 4:
            continue
        xy = entry[:2]
        path_part = entry[3:]
        if xy[0] in ("R", "C") or xy[1] in ("R", "C"):
            # Skip the original path token following a rename/copy entry.
            if idx < len(tokens):
                idx += 1
        norm = normalize_rel_path(path_part)
        if norm not in seen:
            seen.add(norm)
            paths.append(norm)
    return paths


def count_diff_lines(diff_text: str) -> tuple[int, int]:
    """Return `(additions, deletions)` from a unified diff."""
    additions = 0
    deletions = 0
    for line in (diff_text or "").splitlines():
        if line.startswith("+++ ") or line.startswith("--- "):
            continue
        if line.startswith("+"):
            additions += 1
        elif line.startswith("-"):
            deletions += 1
    return additions, deletions


def _cleanup_worktree(
    *,
    repo_root: Path,
    worktree_path: Path,
    git_runner: GitRunner | None = None,
) -> bool:
    """Force-remove an ephemeral git worktree and prune stale administrative files."""
    if worktree_path.exists():
        _run_git(
            ["worktree", "remove", "--force", str(worktree_path)],
            cwd=repo_root,
            runner=git_runner,
            check=False,
        )
    if worktree_path.exists():
        shutil.rmtree(worktree_path, ignore_errors=True)
    _run_git(["worktree", "prune"], cwd=repo_root, runner=git_runner, check=False)

    parent = worktree_path.parent
    try:
        if parent.exists() and not any(parent.iterdir()):
            parent.rmdir()
    except OSError:
        pass
    return not worktree_path.exists()


def run_local_verification(
    worktree_path: Path,
    changed_files: Sequence[str],
    *,
    runner: GitRunner | None = None,
) -> tuple[list[VerificationCheckResult], bool]:
    """Run targeted lightweight verification checks for modified paths."""
    run_fn = runner or _default_run
    checks: list[VerificationCheckResult] = []
    all_passed = True

    existing_changed = [
        rel for rel in changed_files if (worktree_path / rel).is_file()
    ]

    py_files = [rel for rel in existing_changed if rel.endswith(".py")]
    if py_files:
        cmd = [sys.executable, "-m", "compileall", "-q", *py_files]
        proc = run_fn(cmd, cwd=worktree_path, timeout=120)
        passed = proc.returncode == 0
        if not passed:
            all_passed = False
        summary = (proc.stderr or proc.stdout or "compileall ok").strip()
        checks.append(
            VerificationCheckResult(
                name="python-compileall",
                command="python -m compileall -q " + " ".join(py_files),
                returncode=proc.returncode,
                passed=passed,
                summary=redact_text(summary)[:400],
            )
        )

    json_files = [rel for rel in existing_changed if rel.endswith(".json")]
    if json_files:
        json_errors: list[str] = []
        for rel in json_files:
            try:
                json.loads((worktree_path / rel).read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                json_errors.append(f"{rel}: {exc}")
        passed = not json_errors
        if not passed:
            all_passed = False
        checks.append(
            VerificationCheckResult(
                name="json-parse",
                command="json.loads on modified .json files",
                returncode=0 if passed else 1,
                passed=passed,
                summary="; ".join(json_errors) if json_errors else f"validated {len(json_files)} JSON file(s)",
            )
        )

    fe_ts_files = [
        rel
        for rel in existing_changed
        if rel.startswith("cat-frontend/")
        and rel.endswith((".ts", ".tsx", ".js", ".jsx"))
    ]
    if fe_ts_files:
        fe_dir = worktree_path / "cat-frontend"
        if (fe_dir / "node_modules").is_dir():
            npm_bin = shutil.which("npm.cmd") or shutil.which("npm") or "npm"
            proc = run_fn([npm_bin, "run", "typecheck"], cwd=fe_dir, timeout=180)
            passed = proc.returncode == 0
            if not passed:
                all_passed = False
            summary = (proc.stdout or proc.stderr or "typecheck ok").strip()
            checks.append(
                VerificationCheckResult(
                    name="cat-frontend-typecheck",
                    command="npm run typecheck (cat-frontend)",
                    returncode=proc.returncode,
                    passed=passed,
                    summary=redact_text(summary)[:400],
                )
            )
        else:
            checks.append(
                VerificationCheckResult(
                    name="cat-frontend-typecheck",
                    command="npm run typecheck (cat-frontend)",
                    returncode=0,
                    passed=True,
                    skipped=True,
                    summary="skipped: cat-frontend/node_modules not present in isolated worktree",
                )
            )

    mp_ts_files = [
        rel
        for rel in existing_changed
        if rel.startswith("cat-miniprogram/")
        and rel.endswith((".ts", ".tsx", ".js", ".jsx"))
    ]
    if mp_ts_files:
        mp_dir = worktree_path / "cat-miniprogram"
        if (mp_dir / "node_modules").is_dir():
            npm_bin = shutil.which("npm.cmd") or shutil.which("npm") or "npm"
            proc = run_fn([npm_bin, "run", "typecheck"], cwd=mp_dir, timeout=180)
            passed = proc.returncode == 0
            if not passed:
                all_passed = False
            summary = (proc.stdout or proc.stderr or "typecheck ok").strip()
            checks.append(
                VerificationCheckResult(
                    name="cat-miniprogram-typecheck",
                    command="npm run typecheck (cat-miniprogram)",
                    returncode=proc.returncode,
                    passed=passed,
                    summary=redact_text(summary)[:400],
                )
            )
        else:
            checks.append(
                VerificationCheckResult(
                    name="cat-miniprogram-typecheck",
                    command="npm run typecheck (cat-miniprogram)",
                    returncode=0,
                    passed=True,
                    skipped=True,
                    summary="skipped: cat-miniprogram/node_modules not present in isolated worktree",
                )
            )

    backend_test_files = [
        rel
        for rel in existing_changed
        if rel.startswith("cat-backend/tests/") and rel.endswith(".py")
    ]
    if backend_test_files:
        rel_inside_backend = [
            rel[len("cat-backend/") :] for rel in backend_test_files
        ]
        cmd = [sys.executable, "-m", "pytest", *rel_inside_backend, "-q"]
        test_env = {
            "DATABASE_URL": "sqlite://",
            "INIT_DEMO_USER": "0",
            "JWT_SECRET": "ci-test-secret",
            "ADMIN_PASSWORD": "ci-admin-pass",
        }
        proc = run_fn(
            cmd,
            cwd=worktree_path / "cat-backend",
            env=test_env,
            timeout=180,
        )
        passed = proc.returncode == 0
        if not passed:
            all_passed = False
        summary = (proc.stdout or proc.stderr or "pytest ok").strip()
        checks.append(
            VerificationCheckResult(
                name="cat-backend-targeted-pytest",
                command="python -m pytest " + " ".join(rel_inside_backend) + " -q",
                returncode=proc.returncode,
                passed=passed,
                summary=redact_text(summary)[:400],
            )
        )

    return checks, all_passed


def _infer_base_branch(base_ref: str) -> str:
    ref = (base_ref or "main").strip()
    if ref.startswith("origin/"):
        return ref[len("origin/") :]
    return ref


def build_inspector_pr_title(role: InspectorRole, output: InspectorOutput) -> str:
    raw = f"[{role.role_id}] {output.summary.strip()}"
    safe = redact_text(raw)
    if len(safe) > 120:
        safe = safe[:117] + "..."
    return safe


def build_inspector_pr_body(
    *,
    role: InspectorRole,
    run_id: str,
    output: InspectorOutput,
    changed_files: Sequence[str],
    additions: int,
    deletions: int,
    verification_checks: Sequence[VerificationCheckResult],
    verification_passed: bool,
) -> str:
    files_md = "\n".join(f"- `{p}`" for p in changed_files) or "- *(none)*"
    if verification_checks:
        checks_md = "\n".join(
            f"- `{'SKIP' if c.skipped else ('PASS' if c.passed else 'FAIL')}` `{c.name}`: {c.summary or c.command}"
            for c in verification_checks
        )
    else:
        checks_md = "- `PASS` no targeted checks required"

    codex_cmds = (
        "\n".join(f"- `{c}`" for c in output.verification_commands)
        or "- *(none reported)*"
    )
    ver_status = "PASSED" if verification_passed else "FAILED"

    body = (
        "## Automated Multi-Role PR Inspection\n\n"
        f"- **Run ID**: `{run_id}`\n"
        f"- **Role**: `{role.role_id}`\n"
        f"- **Dimension**: {role.dimension_zh} ({role.dimension_en})\n"
        f"- **Codex Model**: `{role.model}`\n"
        f"- **Reasoning Effort**: `{role.effort}`\n"
        f"- **Risk Self-Assessment**: `{output.risk_self_assessment}`\n"
        f"- **Confidence**: `{output.confidence:.2f}`\n"
        f"- **Verification Status**: `{ver_status}`\n"
        f"- **Diff Stats**: `{len(changed_files)} file(s), +{additions} / -{deletions}`\n\n"
        "### Problem Found\n"
        f"{output.problem_found}\n\n"
        "### Fix Description\n"
        f"{output.fix_description}\n\n"
        "### Changed Files\n"
        f"{files_md}\n\n"
        "### Local Verification\n"
        f"{checks_md}\n\n"
        "### Inspector Suggested Verification Commands\n"
        f"{codex_cmds}\n\n"
        "> Generated by `automation.pr_workflow` (`codex` specialist inspector). "
        "Requires Main Agent review; auto-merge is disabled.\n"
    )
    return redact_text(body)


def run_inspector_for_role(
    role: InspectorRole,
    *,
    run_id: str,
    repo: str = DEFAULT_REPO,
    repo_root: Path | None = None,
    base_ref: str = "origin/main",
    base_branch: str | None = None,
    dry_run: bool = False,
    create_pr: bool = False,
    has_workflow_scope: bool = False,
    codex_bin: str | Path | None = None,
    gh_bin: str | Path | None = None,
    codex_timeout: int = 600,
    codex_runner: SubprocessRunner | None = None,
    git_runner: GitRunner | None = None,
    gh_runner: GhRunner | None = None,
    verify_runner: GitRunner | None = None,
) -> InspectorRunOutcome:
    """Execute one specialist inspector in an isolated git worktree with cleanup."""
    root = (repo_root or resolve_repo_root()).resolve()
    worktree_path = get_worktree_root(root) / run_id / role.role_id
    branch_name = f"{role.branch_prefix}-{run_id}"
    target_base_branch = base_branch or _infer_base_branch(base_ref)
    sandbox_mode = "read-only" if dry_run else "workspace-write"
    prompt = build_inspector_prompt(
        role,
        dry_run=dry_run,
        has_workflow_scope=has_workflow_scope,
    )

    outcome: InspectorRunOutcome | None = None
    try:
        if worktree_path.exists():
            _cleanup_worktree(
                repo_root=root,
                worktree_path=worktree_path,
                git_runner=git_runner,
            )
        worktree_path.parent.mkdir(parents=True, exist_ok=True)
        _run_git(
            ["worktree", "add", "--detach", str(worktree_path), base_ref],
            cwd=root,
            runner=git_runner,
        )

        codex_res: CodexRunResult = run_codex_inspector(
            prompt=prompt,
            worktree_dir=worktree_path,
            model=role.model,
            effort=role.effort,
            sandbox=sandbox_mode,
            codex_bin=codex_bin,
            timeout=codex_timeout,
            runner=codex_runner,
        )

        status_proc = _run_git(
            ["status", "--porcelain", "-z"],
            cwd=worktree_path,
            runner=git_runner,
        )
        changed_files = tuple(parse_git_status_porcelain_z(status_proc.stdout or ""))

        if dry_run:
            if codex_res.error or codex_res.output is None:
                outcome = InspectorRunOutcome(
                    run_id=run_id,
                    role_id=role.role_id,
                    dimension_zh=role.dimension_zh,
                    dimension_en=role.dimension_en,
                    model=role.model,
                    effort=role.effort,
                    dry_run=dry_run,
                    status="codex_failed",
                    base_ref=base_ref,
                    worktree_path=str(worktree_path),
                    changed_files=changed_files,
                    codex_output=codex_res.output,
                    error=codex_res.error or "Codex inspector did not return valid output.",
                )
            else:
                outcome = InspectorRunOutcome(
                    run_id=run_id,
                    role_id=role.role_id,
                    dimension_zh=role.dimension_zh,
                    dimension_en=role.dimension_en,
                    model=role.model,
                    effort=role.effort,
                    dry_run=dry_run,
                    status="dry_run_ok",
                    base_ref=base_ref,
                    worktree_path=str(worktree_path),
                    changed_files=changed_files,
                    codex_output=codex_res.output,
                )

        elif not changed_files:
            if codex_res.error or codex_res.output is None:
                outcome = InspectorRunOutcome(
                    run_id=run_id,
                    role_id=role.role_id,
                    dimension_zh=role.dimension_zh,
                    dimension_en=role.dimension_en,
                    model=role.model,
                    effort=role.effort,
                    dry_run=dry_run,
                    status="codex_failed",
                    base_ref=base_ref,
                    worktree_path=str(worktree_path),
                    codex_output=codex_res.output,
                    error=codex_res.error or "Codex inspector failed without modifying files.",
                )
            else:
                outcome = InspectorRunOutcome(
                    run_id=run_id,
                    role_id=role.role_id,
                    dimension_zh=role.dimension_zh,
                    dimension_en=role.dimension_en,
                    model=role.model,
                    effort=role.effort,
                    dry_run=dry_run,
                    status="no_change",
                    base_ref=base_ref,
                    worktree_path=str(worktree_path),
                    codex_output=codex_res.output,
                )

        else:
            # Guard 1: Scope enforcement
            out_of_scope = [
                path
                for path in changed_files
                if not is_path_allowed(role, path, has_workflow_scope=has_workflow_scope)
            ]
            if out_of_scope:
                outcome = InspectorRunOutcome(
                    run_id=run_id,
                    role_id=role.role_id,
                    dimension_zh=role.dimension_zh,
                    dimension_en=role.dimension_en,
                    model=role.model,
                    effort=role.effort,
                    dry_run=dry_run,
                    status="scope_violation",
                    base_ref=base_ref,
                    worktree_path=str(worktree_path),
                    changed_files=changed_files,
                    codex_output=codex_res.output,
                    error=(
                        f"Role {role.role_id} modified out-of-scope file(s): "
                        f"{', '.join(out_of_scope)}"
                    ),
                )
            else:
                # Stage intent-to-add so untracked files are visible in unified diff.
                _run_git(
                    ["add", "-N", "--", *changed_files],
                    cwd=worktree_path,
                    runner=git_runner,
                    check=False,
                )
                diff_proc = _run_git(
                    ["diff", "HEAD", "--no-color"],
                    cwd=worktree_path,
                    runner=git_runner,
                )
                raw_diff = diff_proc.stdout or ""
                additions, deletions = count_diff_lines(raw_diff)
                redacted_diff = redact_text(raw_diff)

                # Guard 2: Secret leak detection on added lines
                secret_matches = tuple(scan_diff_added_lines(raw_diff))
                if secret_matches:
                    outcome = InspectorRunOutcome(
                        run_id=run_id,
                        role_id=role.role_id,
                        dimension_zh=role.dimension_zh,
                        dimension_en=role.dimension_en,
                        model=role.model,
                        effort=role.effort,
                        dry_run=dry_run,
                        status="blocked_secret_leak",
                        base_ref=base_ref,
                        worktree_path=str(worktree_path),
                        changed_files=changed_files,
                        additions=additions,
                        deletions=deletions,
                        codex_output=codex_res.output,
                        secret_matches=secret_matches,
                        redacted_diff_preview=redacted_diff[:2000],
                        error=(
                            f"Detected {len(secret_matches)} potential secret/credential leak(s) "
                            "in added lines; aborted commit/push."
                        ),
                    )
                elif codex_res.error or codex_res.output is None:
                    outcome = InspectorRunOutcome(
                        run_id=run_id,
                        role_id=role.role_id,
                        dimension_zh=role.dimension_zh,
                        dimension_en=role.dimension_en,
                        model=role.model,
                        effort=role.effort,
                        dry_run=dry_run,
                        status="codex_failed",
                        base_ref=base_ref,
                        worktree_path=str(worktree_path),
                        changed_files=changed_files,
                        additions=additions,
                        deletions=deletions,
                        codex_output=codex_res.output,
                        redacted_diff_preview=redacted_diff[:2000],
                        error=codex_res.error or "Codex inspector did not return valid JSON output.",
                    )
                else:
                    # Guard 3: Quick local verification
                    checks, verification_passed = run_local_verification(
                        worktree_path,
                        changed_files,
                        runner=verify_runner or git_runner,
                    )
                    if not verification_passed:
                        failed_names = ", ".join(c.name for c in checks if not c.passed)
                        outcome = InspectorRunOutcome(
                            run_id=run_id,
                            role_id=role.role_id,
                            dimension_zh=role.dimension_zh,
                            dimension_en=role.dimension_en,
                            model=role.model,
                            effort=role.effort,
                            dry_run=dry_run,
                            status="verification_failed",
                            base_ref=base_ref,
                            worktree_path=str(worktree_path),
                            changed_files=changed_files,
                            additions=additions,
                            deletions=deletions,
                            codex_output=codex_res.output,
                            verification_checks=tuple(checks),
                            verification_passed=False,
                            redacted_diff_preview=redacted_diff[:2000],
                            error=f"Local verification failed: {failed_names}",
                        )
                    elif not create_pr:
                        outcome = InspectorRunOutcome(
                            run_id=run_id,
                            role_id=role.role_id,
                            dimension_zh=role.dimension_zh,
                            dimension_en=role.dimension_en,
                            model=role.model,
                            effort=role.effort,
                            dry_run=dry_run,
                            status="verified_no_pr",
                            base_ref=base_ref,
                            branch_name=branch_name,
                            worktree_path=str(worktree_path),
                            changed_files=changed_files,
                            additions=additions,
                            deletions=deletions,
                            codex_output=codex_res.output,
                            verification_checks=tuple(checks),
                            verification_passed=True,
                            redacted_diff_preview=redacted_diff[:2000],
                        )
                    else:
                        # Commit, push branch, and create GitHub PR
                        commit_msg = redact_text(
                            f"[{role.role_id}] {codex_res.output.summary.strip()}"
                        )
                        if len(commit_msg) > 100:
                            commit_msg = commit_msg[:97] + "..."

                        _run_git(
                            ["checkout", "-b", branch_name],
                            cwd=worktree_path,
                            runner=git_runner,
                        )
                        _run_git(["add", "-A"], cwd=worktree_path, runner=git_runner)
                        _run_git(
                            ["commit", "-m", commit_msg],
                            cwd=worktree_path,
                            runner=git_runner,
                        )
                        _run_git(
                            ["push", "-u", "origin", branch_name],
                            cwd=worktree_path,
                            runner=git_runner,
                        )

                        pr_title = build_inspector_pr_title(role, codex_res.output)
                        pr_body = build_inspector_pr_body(
                            role=role,
                            run_id=run_id,
                            output=codex_res.output,
                            changed_files=changed_files,
                            additions=additions,
                            deletions=deletions,
                            verification_checks=checks,
                            verification_passed=True,
                        )
                        pr_meta = gh_create_pr(
                            repo=repo,
                            head=branch_name,
                            base=target_base_branch,
                            title=pr_title,
                            body=pr_body,
                            labels=(LABEL_AUTOMATED,),
                            cwd=root,
                            gh_bin=gh_bin,
                            runner=gh_runner,
                        )

                        outcome = InspectorRunOutcome(
                            run_id=run_id,
                            role_id=role.role_id,
                            dimension_zh=role.dimension_zh,
                            dimension_en=role.dimension_en,
                            model=role.model,
                            effort=role.effort,
                            dry_run=dry_run,
                            status="pr_created",
                            base_ref=base_ref,
                            branch_name=branch_name,
                            worktree_path=str(worktree_path),
                            changed_files=changed_files,
                            additions=additions,
                            deletions=deletions,
                            codex_output=codex_res.output,
                            verification_checks=tuple(checks),
                            verification_passed=True,
                            pr=pr_meta,
                            redacted_diff_preview=redacted_diff[:2000],
                        )
    except (GitHubOpsError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
        outcome = InspectorRunOutcome(
            run_id=run_id,
            role_id=role.role_id,
            dimension_zh=role.dimension_zh,
            dimension_en=role.dimension_en,
            model=role.model,
            effort=role.effort,
            dry_run=dry_run,
            status="error",
            base_ref=base_ref,
            branch_name=branch_name,
            worktree_path=str(worktree_path),
            error=redact_text(str(exc)),
        )
    finally:
        worktree_cleaned = _cleanup_worktree(
            repo_root=root,
            worktree_path=worktree_path,
            git_runner=git_runner,
        )

    assert outcome is not None
    return replace(outcome, worktree_cleaned=worktree_cleaned)
