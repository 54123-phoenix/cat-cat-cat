"""Unit and pipeline tests for Milestone 3: roles, inspector_runner, reviewer, orchestrator, CLI."""

from __future__ import annotations

import io
import json
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

from automation.pr_workflow.__main__ import main as cli_main
from automation.pr_workflow.config import (
    DEFAULT_ANTIGRAVITY_MODEL,
    DEFAULT_CODEX_MODEL,
    LABEL_AUTOMATED,
    LABEL_BLOCKED,
    LABEL_PASS,
    STATUS_CONTEXT,
)
from automation.pr_workflow.inspector_runner import run_inspector_for_role
from automation.pr_workflow.orchestrator import (
    run_inspect_pipeline,
    run_review_pipeline,
    run_sync_check,
)
from automation.pr_workflow.reviewer import (
    PRContext,
    evaluate_deterministic_pre_gate,
    review_pr,
)
from automation.pr_workflow.roles import (
    build_inspector_prompt,
    get_role,
    is_path_allowed,
    list_roles,
    resolve_roles,
)

# Avoid embedding literal secrets in test literals by constructing synthetic test strings dynamically.
_FAKE_SK = "sk-" + "testvalue1234567890abcdef"
_FAKE_GHP = "ghp_" + "TestToken1234567890abcdef"


def _git(repo_dir: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo_dir), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )


def _init_temp_repo_with_bare_remote(base_tmp: Path) -> tuple[Path, Path]:
    bare = base_tmp / "origin.git"
    subprocess.run(["git", "init", "--bare", str(bare)], capture_output=True, check=True)

    work = base_tmp / "repo"
    work.mkdir(parents=True, exist_ok=True)
    _git(work, "init", "-b", "main")
    _git(work, "config", "user.name", "Test Bot")
    _git(work, "config", "user.email", "test@example.com")

    (work / "cat-backend" / "app").mkdir(parents=True, exist_ok=True)
    (work / "cat-backend" / "alembic" / "versions").mkdir(parents=True, exist_ok=True)
    (work / "cat-backend" / "app" / "sample.py").write_text(
        "def add(a: int, b: int) -> int:\n    return a + b\n",
        encoding="utf-8",
    )
    (work / "cat-backend" / "alembic" / "versions" / "001_init.py").write_text(
        "# migration stub\n",
        encoding="utf-8",
    )
    _git(work, "add", "-A")
    _git(work, "commit", "-m", "initial commit")
    _git(work, "remote", "add", "origin", str(bare))
    _git(work, "push", "-u", "origin", "main")
    _git(work, "fetch", "origin")
    return work, bare


def _codex_jsonl_success(
    *,
    summary: str = "Simplify helper return value",
    dimension: str = "code_quality",
    problem: str = "Minor redundant expression",
    fix: str = "Simplified helper function",
    risk: str = "low",
) -> str:
    payload = {
        "summary": summary,
        "dimension": dimension,
        "problem_found": problem,
        "fix_description": fix,
        "risk_self_assessment": risk,
        "verification_commands": ["python -m compileall cat-backend/app/sample.py"],
        "confidence": 0.92,
    }
    events = [
        {"type": "thread.started", "thread_id": "t-1"},
        {
            "type": "item.completed",
            "item": {"type": "agent_message", "text": json.dumps(payload)},
        },
        {"type": "turn.completed", "usage": {"input_tokens": 100, "output_tokens": 40}},
    ]
    return "\n".join(json.dumps(e) for e in events) + "\n"


def _agy_json_response(
    *,
    verdict: str = "PASS",
    risk_level: str = "low",
    has_sec: bool = False,
    is_simple: bool = True,
    rationale: str = "Clean, minimal, low-risk change.",
    security_findings: list[str] | None = None,
) -> str:
    structured = {
        "verdict": verdict,
        "risk_level": risk_level,
        "has_security_or_leak_risk": has_sec,
        "is_obvious_and_simple": is_simple,
        "rationale": rationale,
        "security_findings": security_findings or [],
        "recommended_action": (
            "mark_passed_await_manual_merge"
            if verdict == "PASS"
            else "intercept_needs_human_approval"
        ),
    }
    outer = {
        "conversation_id": "conv-test-123",
        "status": "SUCCESS",
        "response": json.dumps(structured),
        "structured_output": structured,
        "usage": {"total_tokens": 250},
    }
    return json.dumps(outer)


class TestRoles(unittest.TestCase):
    def test_all_seven_roles_models_and_efforts(self) -> None:
        roles = list_roles()
        expected_ids = {
            "code_quality",
            "security_audit",
            "product_ux",
            "frontend_layout",
            "backend_db",
            "test_coverage",
            "perf_a11y_eng",
        }
        self.assertEqual({r.role_id for r in roles}, expected_ids)
        self.assertEqual(len(roles), 7)

        for role in roles:
            self.assertEqual(role.model, DEFAULT_CODEX_MODEL)
            if role.role_id in ("security_audit", "backend_db"):
                self.assertEqual(role.effort, "xhigh")
            else:
                self.assertEqual(role.effort, "high")

    def test_path_scope_enforcement_and_workflow_scope_guard(self) -> None:
        cq = get_role("code_quality")
        self.assertTrue(is_path_allowed(cq, "cat-backend/app/crud.py"))
        self.assertTrue(is_path_allowed(cq, r"cat-frontend\src\api.ts"))
        self.assertFalse(is_path_allowed(cq, "cat-backend/alembic/versions/001.py"))
        self.assertFalse(is_path_allowed(cq, "../outside.py"))
        self.assertFalse(is_path_allowed(cq, "/etc/passwd"))

        sec = get_role("security_audit")
        self.assertTrue(is_path_allowed(sec, ".env.example"))
        self.assertFalse(is_path_allowed(sec, ".env"))
        self.assertFalse(is_path_allowed(sec, ".env.production"))

        eng = get_role("perf_a11y_eng")
        self.assertTrue(is_path_allowed(eng, "scripts/check_assets.py"))
        self.assertFalse(
            is_path_allowed(eng, ".github/workflows/ci.yml", has_workflow_scope=False)
        )
        self.assertTrue(
            is_path_allowed(eng, ".github/workflows/ci.yml", has_workflow_scope=True)
        )

    def test_resolve_roles_and_prompt_guardrails(self) -> None:
        resolved = resolve_roles(["code_quality,security_audit", "code_quality"])
        self.assertEqual([r.role_id for r in resolved], ["code_quality", "security_audit"])
        self.assertEqual(len(resolve_roles(["all"])), 7)

        prompt = build_inspector_prompt(get_role("security_audit"), dry_run=False)
        self.assertIn("ONE concrete", prompt)
        self.assertIn(".env", prompt)
        self.assertIn("git push", prompt)
        self.assertIn("gh pr create", prompt)
        self.assertIn("risk_self_assessment", prompt)


class TestInspectorRunner(unittest.TestCase):
    def test_dry_run_uses_read_only_sandbox_and_cleans_worktree(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo_dir, _ = _init_temp_repo_with_bare_remote(Path(tmp))
            seen_cmds: list[list[str]] = []

            def fake_codex(cmd, *, input_text=None, cwd=None, timeout=600):
                seen_cmds.append(list(cmd))
                self.assertIn("-s", cmd)
                s_idx = cmd.index("-s")
                self.assertEqual(cmd[s_idx + 1], "read-only")
                return subprocess.CompletedProcess(
                    cmd, 0, stdout=_codex_jsonl_success(), stderr=""
                )

            outcome = run_inspector_for_role(
                get_role("code_quality"),
                run_id="dryrun1",
                repo_root=repo_dir,
                base_ref="origin/main",
                dry_run=True,
                create_pr=True,  # must be ignored in dry_run
                codex_bin="codex.exe",
                codex_runner=fake_codex,
            )

            self.assertEqual(outcome.status, "dry_run_ok")
            self.assertIsNone(outcome.pr)
            self.assertTrue(outcome.worktree_cleaned)
            self.assertFalse(
                (repo_dir / "artifacts" / "pr_workflow" / "worktrees" / "dryrun1").exists()
            )
            self.assertEqual(len(seen_cmds), 1)

    def test_worktree_cleaned_even_when_codex_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo_dir, _ = _init_temp_repo_with_bare_remote(Path(tmp))

            def exploding_codex(cmd, *, input_text=None, cwd=None, timeout=600):
                raise RuntimeError(f"boom with token {_FAKE_SK}")

            outcome = run_inspector_for_role(
                get_role("code_quality"),
                run_id="err1",
                repo_root=repo_dir,
                base_ref="origin/main",
                dry_run=False,
                codex_bin="codex.exe",
                codex_runner=exploding_codex,
            )

            self.assertEqual(outcome.status, "error")
            self.assertTrue(outcome.worktree_cleaned)
            self.assertNotIn(_FAKE_SK, outcome.error or "")
            self.assertIn("[REDACTED:LLM_API_KEY]", outcome.error or "")
            wt_list = _git(repo_dir, "worktree", "list").stdout
            self.assertNotIn("err1", wt_list)

    def test_scope_violation_rejected_without_push(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo_dir, bare_dir = _init_temp_repo_with_bare_remote(Path(tmp))

            def out_of_scope_codex(cmd, *, input_text=None, cwd=None, timeout=600):
                target = Path(cwd) / "cat-backend" / "alembic" / "versions" / "001_init.py"
                target.write_text("# modified out of scope\n", encoding="utf-8")
                return subprocess.CompletedProcess(
                    cmd, 0, stdout=_codex_jsonl_success(), stderr=""
                )

            outcome = run_inspector_for_role(
                get_role("code_quality"),
                run_id="scope1",
                repo_root=repo_dir,
                base_ref="origin/main",
                dry_run=False,
                create_pr=True,
                codex_bin="codex.exe",
                codex_runner=out_of_scope_codex,
            )

            self.assertEqual(outcome.status, "scope_violation")
            self.assertTrue(outcome.worktree_cleaned)
            self.assertIsNone(outcome.pr)
            branches = _git(bare_dir, "branch").stdout
            self.assertNotIn("inspect/code-quality-scope1", branches)

    def test_secret_leak_aborts_push_and_redacts_match(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo_dir, bare_dir = _init_temp_repo_with_bare_remote(Path(tmp))

            def leaky_codex(cmd, *, input_text=None, cwd=None, timeout=600):
                target = Path(cwd) / "cat-backend" / "app" / "sample.py"
                target.write_text(
                    f'API_TOKEN = "{_FAKE_SK}"\n',
                    encoding="utf-8",
                )
                return subprocess.CompletedProcess(
                    cmd, 0, stdout=_codex_jsonl_success(), stderr=""
                )

            gh_called = False

            def should_not_call_gh(cmd, *, input_text=None, cwd=None, timeout=60):
                nonlocal gh_called
                gh_called = True
                return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

            outcome = run_inspector_for_role(
                get_role("code_quality"),
                run_id="leak1",
                repo_root=repo_dir,
                base_ref="origin/main",
                dry_run=False,
                create_pr=True,
                codex_bin="codex.exe",
                gh_bin="gh.exe",
                codex_runner=leaky_codex,
                gh_runner=should_not_call_gh,
            )

            self.assertEqual(outcome.status, "blocked_secret_leak")
            self.assertFalse(gh_called)
            self.assertTrue(outcome.worktree_cleaned)
            self.assertGreaterEqual(len(outcome.secret_matches), 1)
            serialized = json.dumps(outcome.to_dict())
            self.assertNotIn(_FAKE_SK, serialized)
            branches = _git(bare_dir, "branch").stdout
            self.assertNotIn("inspect/code-quality-leak1", branches)

    def test_valid_fix_commits_pushes_and_opens_pr(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo_dir, bare_dir = _init_temp_repo_with_bare_remote(Path(tmp))
            gh_calls: list[tuple[list[str], str | None]] = []

            def valid_codex(cmd, *, input_text=None, cwd=None, timeout=600):
                target = Path(cwd) / "cat-backend" / "app" / "sample.py"
                target.write_text(
                    'def add(a: int, b: int) -> int:\n    """Return sum of two integers."""\n    return a + b\n',
                    encoding="utf-8",
                )
                return subprocess.CompletedProcess(
                    cmd, 0, stdout=_codex_jsonl_success(), stderr=""
                )

            def fake_gh(cmd, *, input_text=None, cwd=None, timeout=60):
                gh_calls.append((list(cmd), input_text))
                if cmd[1:3] == ["pr", "create"]:
                    return subprocess.CompletedProcess(
                        cmd,
                        0,
                        stdout="https://github.com/54123-phoenix/cat-cat-cat/pull/42\n",
                        stderr="",
                    )
                if cmd[1:3] == ["pr", "view"]:
                    pr_json = {
                        "number": 42,
                        "url": "https://github.com/54123-phoenix/cat-cat-cat/pull/42",
                        "title": "[code_quality] Simplify helper return value",
                        "body": "ok",
                        "state": "OPEN",
                        "closed": False,
                        "mergedAt": None,
                        "headRefName": "inspect/code-quality-ok1",
                        "headRefOid": "abc1234",
                        "baseRefName": "main",
                        "labels": [{"name": LABEL_AUTOMATED}],
                        "changedFiles": 1,
                        "additions": 1,
                        "deletions": 0,
                        "files": [{"path": "cat-backend/app/sample.py"}],
                    }
                    return subprocess.CompletedProcess(
                        cmd, 0, stdout=json.dumps(pr_json), stderr=""
                    )
                raise AssertionError(f"Unexpected gh command: {cmd}")

            outcome = run_inspector_for_role(
                get_role("code_quality"),
                run_id="ok1",
                repo_root=repo_dir,
                base_ref="origin/main",
                dry_run=False,
                create_pr=True,
                codex_bin="codex.exe",
                gh_bin="gh.exe",
                codex_runner=valid_codex,
                gh_runner=fake_gh,
            )

            self.assertEqual(outcome.status, "pr_created")
            self.assertTrue(outcome.worktree_cleaned)
            self.assertTrue(outcome.verification_passed)
            self.assertEqual(outcome.pr["number"], 42)
            branches = _git(bare_dir, "branch").stdout
            self.assertIn("inspect/code-quality-ok1", branches)
            create_cmd, create_body = gh_calls[0]
            self.assertIn(LABEL_AUTOMATED, create_cmd)
            self.assertIn("python-compileall", create_body or "")
            self.assertIn("auto-merge is disabled", (create_body or "").lower())


class TestMainReviewer(unittest.TestCase):
    def _low_risk_ctx(self) -> PRContext:
        return PRContext(
            number=101,
            title="[code_quality] Add docstring to helper",
            body="Verification Status: PASSED",
            head_ref="inspect/code-quality-1",
            head_sha="deadbeef101",
            base_ref="main",
            diff_text=(
                "diff --git a/cat-backend/app/sample.py b/cat-backend/app/sample.py\n"
                "--- a/cat-backend/app/sample.py\n"
                "+++ b/cat-backend/app/sample.py\n"
                "@@ -1,2 +1,3 @@\n"
                " def add(a: int, b: int) -> int:\n"
                '+    """Add two integers."""\n'
                "     return a + b\n"
            ),
            changed_files=("cat-backend/app/sample.py",),
            additions=1,
            deletions=0,
            url="https://github.com/54123-phoenix/cat-cat-cat/pull/101",
        )

    def test_pre_gate_catches_sensitive_paths_secrets_dangerous_patterns_and_blast_radius(
        self,
    ) -> None:
        # 1. Sensitive path
        ctx_auth = PRContext(
            number=1,
            title="Touch auth",
            body="",
            head_ref="h",
            head_sha="sha",
            base_ref="main",
            diff_text="+x = 1\n",
            changed_files=("cat-backend/app/api/auth.py",),
            additions=1,
            deletions=0,
        )
        pg_auth = evaluate_deterministic_pre_gate(ctx_auth)
        self.assertFalse(pg_auth.passed)
        self.assertIn("cat-backend/app/api/auth.py", pg_auth.sensitive_paths)

        # 2. Dangerous pattern + secret leak
        ctx_danger = PRContext(
            number=2,
            title="Bypass",
            body="",
            head_ref="h",
            head_sha="sha",
            base_ref="main",
            diff_text=(
                "+++ b/cat-backend/app/routes.py\n"
                "+DEBUG_AUTH_BYPASS = True\n"
                f'+TOKEN = "{_FAKE_GHP}"\n'
            ),
            changed_files=("cat-backend/app/routes.py",),
            additions=2,
            deletions=0,
        )
        pg_danger = evaluate_deterministic_pre_gate(ctx_danger)
        self.assertFalse(pg_danger.passed)
        self.assertTrue(any("debug_auth_bypass" in p for p in pg_danger.dangerous_patterns))
        self.assertGreaterEqual(len(pg_danger.secret_matches), 1)

        # 3. Blast radius (>4 files or >120 lines)
        ctx_big = PRContext(
            number=3,
            title="Big refactor",
            body="",
            head_ref="h",
            head_sha="sha",
            base_ref="main",
            diff_text="+a\n",
            changed_files=("a.py", "b.py", "c.py", "d.py", "e.py"),
            additions=10,
            deletions=0,
        )
        self.assertFalse(evaluate_deterministic_pre_gate(ctx_big).passed)

        # 4. Verification failed
        ctx_ver = PRContext(
            number=4,
            title="Fix",
            body="- **Verification Status**: `FAILED`",
            head_ref="h",
            head_sha="sha",
            base_ref="main",
            diff_text="+a = 1\n",
            changed_files=("cat-backend/app/sample.py",),
            additions=1,
            deletions=0,
        )
        self.assertFalse(evaluate_deterministic_pre_gate(ctx_ver).passed)

    def test_low_risk_pass_sets_label_comment_success_and_never_merges(self) -> None:
        gh_cmds: list[tuple[list[str], str | None]] = []

        def fake_agy(cmd, *, cwd=None, timeout=300):
            self.assertIn(DEFAULT_ANTIGRAVITY_MODEL, cmd)
            return subprocess.CompletedProcess(
                cmd, 0, stdout=_agy_json_response(verdict="PASS"), stderr=""
            )

        def fake_gh(cmd, *, input_text=None, cwd=None, timeout=60):
            gh_cmds.append((list(cmd), input_text))
            return subprocess.CompletedProcess(cmd, 0, stdout="{}", stderr="")

        decision = review_pr(
            pr_context=self._low_risk_ctx(),
            agy_bin="agy.EXE",
            gh_bin="gh.exe",
            agy_runner=fake_agy,
            gh_runner=fake_gh,
        )

        self.assertEqual(decision.verdict, "PASS")
        self.assertTrue(decision.passed)
        self.assertFalse(decision.merged)
        self.assertEqual(decision.applied_label, LABEL_PASS)
        self.assertEqual(decision.removed_label, LABEL_BLOCKED)
        self.assertEqual(decision.commit_status_state, "success")
        self.assertIn("<!-- main-reviewer:PASS -->", decision.comment_body)
        self.assertIn("Auto-merge is disabled", decision.comment_body)
        self.assertTrue(
            any(
                cmd[1:3] == ["pr", "edit"] and "--add-label" in cmd and LABEL_PASS in cmd
                for cmd, _ in gh_cmds
            )
        )
        self.assertTrue(
            any(
                cmd[1:3] == ["api", "repos/54123-phoenix/cat-cat-cat/statuses/deadbeef101"]
                and "state=success" in cmd
                for cmd, _ in gh_cmds
            )
        )
        # Ensure zero merge commands or endpoints ever issued
        self.assertFalse(
            any(
                cmd[1:3] == ["pr", "merge"] or any("/merge" in arg.lower() for arg in cmd)
                for cmd, _ in gh_cmds
            )
        )

    def test_fail_closed_overrides_optimistic_llm_pass_when_pre_gate_fails(self) -> None:
        gh_cmds: list[tuple[list[str], str | None]] = []

        # LLM optimistically returns PASS, but diff touches auth.py + DEBUG_AUTH_BYPASS
        def optimistic_agy(cmd, *, cwd=None, timeout=300):
            return subprocess.CompletedProcess(
                cmd, 0, stdout=_agy_json_response(verdict="PASS"), stderr=""
            )

        def fake_gh(cmd, *, input_text=None, cwd=None, timeout=60):
            gh_cmds.append((list(cmd), input_text))
            return subprocess.CompletedProcess(cmd, 0, stdout="{}", stderr="")

        risky_ctx = PRContext(
            number=202,
            title="Enable debug auth bypass",
            body="",
            head_ref="inspect/security-202",
            head_sha="badbeef202",
            base_ref="main",
            diff_text=(
                "+++ b/cat-backend/app/api/auth.py\n"
                "+DEBUG_AUTH_BYPASS = True\n"
            ),
            changed_files=("cat-backend/app/api/auth.py",),
            additions=1,
            deletions=0,
        )

        decision = review_pr(
            pr_context=risky_ctx,
            agy_bin="agy.EXE",
            gh_bin="gh.exe",
            agy_runner=optimistic_agy,
            gh_runner=fake_gh,
        )

        self.assertEqual(decision.verdict, "BLOCKED")
        self.assertFalse(decision.passed)
        self.assertFalse(decision.merged)
        self.assertEqual(decision.applied_label, LABEL_BLOCKED)
        self.assertEqual(decision.removed_label, LABEL_PASS)
        self.assertEqual(decision.commit_status_state, "failure")
        self.assertIn("<!-- main-reviewer:BLOCKED -->", decision.comment_body)
        self.assertTrue(
            any(
                cmd[1:3] == ["api", "repos/54123-phoenix/cat-cat-cat/statuses/badbeef202"]
                and "state=failure" in cmd
                for cmd, _ in gh_cmds
            )
        )

    def test_fail_closed_blocks_when_agy_errors_or_returns_medium_risk(self) -> None:
        def failing_agy(cmd, *, cwd=None, timeout=300):
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="agy crashed")

        decision = review_pr(
            pr_context=self._low_risk_ctx(),
            dry_run=True,
            agy_bin="agy.EXE",
            agy_runner=failing_agy,
        )
        self.assertEqual(decision.verdict, "BLOCKED")
        self.assertFalse(decision.passed)
        self.assertFalse(decision.github_applied)

        def medium_agy(cmd, *, cwd=None, timeout=300):
            return subprocess.CompletedProcess(
                cmd,
                0,
                stdout=_agy_json_response(verdict="PASS", risk_level="medium"),
                stderr="",
            )

        decision2 = review_pr(
            pr_context=self._low_risk_ctx(),
            dry_run=True,
            agy_bin="agy.EXE",
            agy_runner=medium_agy,
        )
        self.assertEqual(decision2.verdict, "BLOCKED")
        self.assertFalse(decision2.passed)

    def test_fail_closed_blocks_and_applies_github_state_when_agy_raises_timeout_or_runtime_error(
        self,
    ) -> None:
        for exc_factory in (
            lambda cmd: subprocess.TimeoutExpired(cmd=cmd, timeout=300),
            lambda _cmd: RuntimeError(f"agy binary failed with {_FAKE_SK}"),
        ):
            gh_cmds: list[tuple[list[str], str | None]] = []

            def raising_agy(cmd, *, cwd=None, timeout=300, _factory=exc_factory):
                raise _factory(cmd)

            def fake_gh(cmd, *, input_text=None, cwd=None, timeout=60):
                gh_cmds.append((list(cmd), input_text))
                return subprocess.CompletedProcess(cmd, 0, stdout="{}", stderr="")

            decision = review_pr(
                pr_context=self._low_risk_ctx(),
                dry_run=False,
                agy_bin="agy.EXE",
                gh_bin="gh.exe",
                agy_runner=raising_agy,
                gh_runner=fake_gh,
            )

            self.assertEqual(decision.verdict, "BLOCKED")
            self.assertFalse(decision.passed)
            self.assertFalse(decision.merged)
            self.assertTrue(decision.github_applied)
            self.assertEqual(decision.applied_label, LABEL_BLOCKED)
            self.assertEqual(decision.removed_label, LABEL_PASS)
            self.assertEqual(decision.commit_status_state, "failure")
            self.assertIsNotNone(decision.antigravity_error)
            self.assertNotIn(_FAKE_SK, decision.antigravity_error or "")
            self.assertNotIn(_FAKE_SK, decision.comment_body)
            self.assertIn("<!-- main-reviewer:BLOCKED -->", decision.comment_body)
            self.assertTrue(
                any(
                    cmd[1:3] == ["pr", "edit"]
                    and "--add-label" in cmd
                    and LABEL_BLOCKED in cmd
                    for cmd, _ in gh_cmds
                )
            )
            self.assertTrue(
                any(
                    cmd[1:3]
                    == ["api", "repos/54123-phoenix/cat-cat-cat/statuses/deadbeef101"]
                    and "state=failure" in cmd
                    for cmd, _ in gh_cmds
                )
            )


class TestOrchestratorAndCLI(unittest.TestCase):
    def test_cli_list_roles_json(self) -> None:
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main(["list-roles", "--json"])
        self.assertEqual(rc, 0)
        data = json.loads(buf.getvalue())
        self.assertEqual(data["count"], 7)
        self.assertEqual(len(data["roles"]), 7)

    def test_cli_sync_check_json(self) -> None:
        fake_payload = {
            "repo": "54123-phoenix/cat-cat-cat",
            "repo_root": "E:/ai_test/cat",
            "git": {
                "branch": "feat/pr-workflow",
                "head": "826de7f",
                "clean": True,
                "dirty_entries": [],
                "remotes": ["origin https://github.com/54123-phoenix/cat-cat-cat.git (fetch)"],
            },
            "github_auth": {"scopes": ["gist", "read:org", "repo"], "has_workflow_scope": False, "error": None},
            "models": {
                "inspector_model": DEFAULT_CODEX_MODEL,
                "reviewer_model": DEFAULT_ANTIGRAVITY_MODEL,
                "reviewer_effort": "high",
            },
            "binaries": {"codex": {"available": True, "path": "codex.exe"}},
        }
        buf = io.StringIO()
        with mock.patch("automation.pr_workflow.__main__.run_sync_check", return_value=fake_payload):
            with redirect_stdout(buf):
                rc = cli_main(["sync-check", "--json"])
        self.assertEqual(rc, 0)
        parsed = json.loads(buf.getvalue())
        self.assertEqual(parsed["git"]["branch"], "feat/pr-workflow")

    def test_run_sync_check_with_mocked_runners(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo_dir, _ = _init_temp_repo_with_bare_remote(Path(tmp))

            def fake_gh(cmd, *, input_text=None, cwd=None, timeout=60):
                return subprocess.CompletedProcess(
                    cmd,
                    0,
                    stdout="github.com\n  - Token scopes: 'gist', 'read:org', 'repo'\n",
                    stderr="",
                )

            with (
                mock.patch("automation.pr_workflow.orchestrator.resolve_codex_bin", return_value="codex.exe"),
                mock.patch("automation.pr_workflow.orchestrator.resolve_antigravity_bin", return_value="agy.EXE"),
                mock.patch("automation.pr_workflow.orchestrator.resolve_gh_bin", return_value="gh.exe"),
            ):
                info = run_sync_check(repo_root=repo_dir, gh_bin="gh.exe", gh_runner=fake_gh)

            self.assertEqual(info["git"]["branch"], "main")
            self.assertTrue(info["git"]["clean"])
            self.assertFalse(info["github_auth"]["has_workflow_scope"])
            self.assertEqual(info["github_auth"]["scopes"], ["gist", "read:org", "repo"])

    def test_inspect_and_review_pipelines_write_redacted_reports(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo_dir, _ = _init_temp_repo_with_bare_remote(Path(tmp))

            def fake_codex(cmd, *, input_text=None, cwd=None, timeout=600):
                return subprocess.CompletedProcess(
                    cmd,
                    0,
                    stdout=_codex_jsonl_success(
                        problem=f"Leaked sample {_FAKE_SK} in prompt test"
                    ),
                    stderr="",
                )

            report = run_inspect_pipeline(
                role_ids=["code_quality"],
                repo_root=repo_dir,
                base_ref="origin/main",
                dry_run=True,
                run_id="pipe1",
                has_workflow_scope=False,
                codex_bin="codex.exe",
                codex_runner=fake_codex,
            )
            report_path = Path(report["report_path"])
            self.assertTrue(report_path.is_file())
            raw_report = report_path.read_text(encoding="utf-8")
            self.assertNotIn(_FAKE_SK, raw_report)
            self.assertIn("[REDACTED:LLM_API_KEY]", raw_report)

            def fake_gh(cmd, *, input_text=None, cwd=None, timeout=60):
                if cmd[1:3] == ["pr", "view"]:
                    return subprocess.CompletedProcess(
                        cmd,
                        0,
                        stdout=json.dumps(
                            {
                                "number": 77,
                                "url": "https://github.com/54123-phoenix/cat-cat-cat/pull/77",
                                "title": "Simple fix",
                                "body": "",
                                "state": "OPEN",
                                "closed": False,
                                "mergedAt": None,
                                "headRefName": "inspect/code-quality-1",
                                "headRefOid": "sha77",
                                "baseRefName": "main",
                                "labels": [],
                                "changedFiles": 1,
                                "additions": 1,
                                "deletions": 0,
                                "files": [{"path": "cat-backend/app/sample.py"}],
                            }
                        ),
                        stderr="",
                    )
                if cmd[1:3] == ["pr", "diff"]:
                    return subprocess.CompletedProcess(
                        cmd,
                        0,
                        stdout="+++ b/cat-backend/app/sample.py\n+x = 1\n",
                        stderr="",
                    )
                raise AssertionError(f"Unexpected gh command in dry-run review: {cmd}")

            def fake_agy(cmd, *, cwd=None, timeout=300):
                return subprocess.CompletedProcess(
                    cmd, 0, stdout=_agy_json_response(verdict="PASS"), stderr=""
                )

            rev_report = run_review_pipeline(
                pr_number=77,
                repo_root=repo_dir,
                dry_run=True,
                run_id="rev1",
                agy_bin="agy.EXE",
                gh_bin="gh.exe",
                agy_runner=fake_agy,
                gh_runner=fake_gh,
            )
            rev_path = Path(rev_report["report_path"])
            self.assertTrue(rev_path.is_file())
            self.assertEqual(rev_report["review"]["verdict"], "PASS")
            self.assertFalse(rev_report["review"]["merged"])

    def test_powershell_wrapper_exists_and_targets_module(self) -> None:
        repo_root = Path(__file__).resolve().parents[3]
        ps1 = repo_root / "scripts" / "run_pr_workflow.ps1"
        self.assertTrue(ps1.is_file())
        content = ps1.read_text(encoding="utf-8")
        self.assertIn("automation.pr_workflow", content)
        self.assertIn(r"E:\Python\python.exe", content)


class TestStaticNoMergeInvariant(unittest.TestCase):
    def test_no_merge_operations_in_workflow_package_or_ps1(self) -> None:
        pkg_dir = Path(__file__).resolve().parents[1]
        repo_root = pkg_dir.parents[1]
        ps1 = repo_root / "scripts" / "run_pr_workflow.ps1"

        forbidden_patterns = (
            re.compile(r"\bgh\s+pr\s+merge\b", re.IGNORECASE),
            re.compile(r"""["']pr["']\s*,\s*["']merge["']"""),
            re.compile(r"""pulls/[^"']*/merge\b"""),
            re.compile(r"""["']/merge["']"""),
        )

        targets = [
            p
            for p in pkg_dir.rglob("*.py")
            if "tests" not in p.relative_to(pkg_dir).parts
        ]
        targets.append(ps1)

        for path in targets:
            text = path.read_text(encoding="utf-8")
            for pat in forbidden_patterns:
                self.assertIsNone(
                    pat.search(text),
                    f"Forbidden merge pattern {pat.pattern!r} found in {path}",
                )


if __name__ == "__main__":
    unittest.main()
