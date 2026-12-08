"""End-to-end harness, workflow gate template, and documentation tests (M4)."""

from __future__ import annotations

import http.server
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import textwrap
import threading
import unittest

import yaml

from automation.pr_workflow.config import (
    DEFAULT_ANTIGRAVITY_MODEL,
    DEFAULT_CODEX_MODEL,
    LABEL_BLOCKED,
    LABEL_PASS,
    STATUS_CONTEXT,
)
from automation.pr_workflow.orchestrator import run_inspect_pipeline, run_review_pipeline
from automation.pr_workflow.redact import scan_secrets
from automation.pr_workflow.roles import ROLES

REPO_ROOT = Path(__file__).resolve().parents[3]
GATE_TEMPLATE_PATH = (
    REPO_ROOT / "automation" / "pr_workflow" / "templates" / "pr-main-reviewer-gate.yml"
)
DOC_PATH = REPO_ROOT / "docs" / "PR_WORKFLOW.md"


def _run_git(args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if proc.returncode != 0:
        raise AssertionError(
            f"git {' '.join(args)} failed (exit={proc.returncode}): {proc.stderr or proc.stdout}"
        )
    return proc


def _extract_gate_python_script(workflow_doc: dict[str, object]) -> str:
    jobs = workflow_doc.get("jobs")
    assert isinstance(jobs, dict)
    gate_job = jobs.get("main-reviewer-gate")
    assert isinstance(gate_job, dict)
    steps = gate_job.get("steps")
    assert isinstance(steps, list) and steps
    run_script = steps[0].get("run", "")
    assert isinstance(run_script, str)
    match = re.search(r"python3\s+-\s+<<'PY'\r?\n(.*?)\r?\nPY", run_script, re.DOTALL)
    assert match is not None, "Expected embedded Python gate evaluator in workflow step."
    return textwrap.dedent(match.group(1))


class TestGateTemplateAndDocs(unittest.TestCase):
    """Validate reusable GitHub Actions PR gate template and Chinese documentation."""

    def test_gate_template_yaml_triggers_and_no_merge(self) -> None:
        self.assertTrue(
            GATE_TEMPLATE_PATH.is_file(),
            f"Missing gate template at {GATE_TEMPLATE_PATH}",
        )
        raw_text = GATE_TEMPLATE_PATH.read_text(encoding="utf-8")
        parsed = yaml.safe_load(raw_text)
        self.assertIsInstance(parsed, dict)

        # PyYAML 1.1 loads bare `on:` as boolean True unless quoted.
        triggers = parsed.get("on") if "on" in parsed else parsed.get(True)
        self.assertIsInstance(triggers, dict, "Workflow must define `on` triggers.")
        pr_trigger = triggers.get("pull_request")
        self.assertIsInstance(pr_trigger, dict, "Workflow must trigger on `pull_request`.")

        expected_types = {"opened", "synchronize", "reopened", "labeled", "unlabeled"}
        actual_types = set(pr_trigger.get("types") or [])
        self.assertTrue(
            expected_types.issubset(actual_types),
            f"Missing pull_request trigger types: {expected_types - actual_types}",
        )

        # Ensure least-privilege read-only permissions and zero merge actions/commands.
        permissions = parsed.get("permissions") or {}
        self.assertNotEqual(permissions.get("pull-requests"), "write")
        self.assertNotEqual(permissions.get("contents"), "write")

        lowered = raw_text.lower()
        for forbidden in (
            "gh pr merge",
            "mergepullrequest",
            "enablepullrequestautomerge",
            "mergify",
            "automerge",
            "auto-merge",
            "/merge",
        ):
            self.assertNotIn(
                forbidden,
                lowered,
                f"Gate template must not contain merge trigger/command {forbidden!r}.",
            )

        self.assertIn(LABEL_BLOCKED, raw_text)
        self.assertIn(LABEL_PASS, raw_text)
        self.assertIn(STATUS_CONTEXT, raw_text)

        step_env = parsed["jobs"]["main-reviewer-gate"]["steps"][0].get("env") or {}
        self.assertIn("HEAD_SHA", step_env)
        self.assertIn("GITHUB_REPOSITORY", step_env)
        self.assertIn("GH_TOKEN", step_env)
        self.assertIn("PR_LABELS_JSON", step_env)

    def test_gate_template_head_sha_status_prevents_stale_approval(self) -> None:
        parsed = yaml.safe_load(GATE_TEMPLATE_PATH.read_text(encoding="utf-8"))
        gate_script = _extract_gate_python_script(parsed)
        head_sha = "a1b2c3d4" * 5

        responses: dict[str, tuple[int, object]] = {}
        seen_auth_headers: list[str | None] = []

        class MockGitHubHandler(http.server.BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:
                return

            def do_GET(self) -> None:
                seen_auth_headers.append(self.headers.get("Authorization"))
                path = self.path.split("?", 1)[0]
                code, body = responses.get(path, (404, {"message": "not found"}))
                raw = json.dumps(body).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), MockGitHubHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            api_url = f"http://127.0.0.1:{server.server_port}"
            status_path = f"/repos/54123-phoenix/cat-cat-cat/commits/{head_sha}/statuses"

            scenarios = [
                (
                    "fresh_success_on_head_sha",
                    200,
                    [
                        {"context": "ci/build", "state": "pending"},
                        {"context": STATUS_CONTEXT, "state": "success"},
                    ],
                    0,
                    "PASSED",
                ),
                (
                    "missing_status_on_new_head_sha",
                    200,
                    [{"context": "ci/build", "state": "success"}],
                    1,
                    "Blocking stale 'auto-reviewed-pass' label",
                ),
                (
                    "empty_statuses_on_new_head_sha",
                    200,
                    [],
                    1,
                    "Blocking stale 'auto-reviewed-pass' label",
                ),
                (
                    "latest_failure_overrides_older_success",
                    200,
                    [
                        {"context": STATUS_CONTEXT, "state": "failure"},
                        {"context": STATUS_CONTEXT, "state": "success"},
                    ],
                    1,
                    "Blocking stale 'auto-reviewed-pass' label",
                ),
                (
                    "pending_status_blocks",
                    200,
                    [{"context": STATUS_CONTEXT, "state": "pending"}],
                    1,
                    "Blocking stale 'auto-reviewed-pass' label",
                ),
                (
                    "error_status_blocks",
                    200,
                    [{"context": STATUS_CONTEXT, "state": "error"}],
                    1,
                    "Blocking stale 'auto-reviewed-pass' label",
                ),
                (
                    "api_error_fails_closed",
                    500,
                    {"message": "internal error"},
                    1,
                    "Fail-closed",
                ),
            ]

            for name, http_code, payload, expected_rc, expected_text in scenarios:
                with self.subTest(scenario=name):
                    responses[status_path] = (http_code, payload)
                    env = os.environ.copy()
                    env["PR_NUMBER"] = "42"
                    env["PR_LABELS_JSON"] = json.dumps([LABEL_PASS])
                    env["HEAD_SHA"] = head_sha
                    env["GITHUB_REPOSITORY"] = "54123-phoenix/cat-cat-cat"
                    env["GITHUB_API_URL"] = api_url
                    env["GH_TOKEN"] = "test-workflow-token"
                    env.pop("PR_COMMIT_STATUS_STATE", None)

                    proc = subprocess.run(
                        [sys.executable, "-c", gate_script],
                        env=env,
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        check=False,
                    )
                    self.assertEqual(
                        proc.returncode,
                        expected_rc,
                        f"Scenario {name} failed: stdout={proc.stdout!r}, stderr={proc.stderr!r}",
                    )
                    self.assertIn(expected_text, proc.stdout)

            self.assertTrue(
                all((h or "").split(" ", 1) == ["Bearer", "test-workflow-token"] for h in seen_auth_headers)
            )

            # Partial env (HEAD_SHA without GITHUB_REPOSITORY) must fail closed.
            env = os.environ.copy()
            env["PR_NUMBER"] = "42"
            env["PR_LABELS_JSON"] = json.dumps([LABEL_PASS])
            env["HEAD_SHA"] = head_sha
            env.pop("GITHUB_REPOSITORY", None)
            env.pop("PR_COMMIT_STATUS_STATE", None)
            proc = subprocess.run(
                [sys.executable, "-c", gate_script],
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            self.assertEqual(proc.returncode, 1)
            self.assertIn("Fail-closed", proc.stdout)

            # Override env PR_COMMIT_STATUS_STATE also enforces success vs non-success.
            for state, expected_rc in (("success", 0), ("failure", 1), ("pending", 1), ("missing", 1)):
                with self.subTest(override_state=state):
                    env = os.environ.copy()
                    env["PR_NUMBER"] = "42"
                    env["PR_LABELS_JSON"] = json.dumps([LABEL_PASS])
                    env["HEAD_SHA"] = head_sha
                    env["PR_COMMIT_STATUS_STATE"] = state
                    proc = subprocess.run(
                        [sys.executable, "-c", gate_script],
                        env=env,
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        check=False,
                    )
                    self.assertEqual(proc.returncode, expected_rc)
        finally:
            server.shutdown()
            server.server_close()

    def test_gate_template_label_decision_matrix(self) -> None:
        parsed = yaml.safe_load(GATE_TEMPLATE_PATH.read_text(encoding="utf-8"))
        gate_script = _extract_gate_python_script(parsed)

        cases = [
            (["auto-reviewed-pass"], 0, "PASSED"),
            (["needs-human-approval"], 1, "needs-human-approval"),
            (["auto-reviewed-pass", "needs-human-approval"], 1, "needs-human-approval"),
            ([], 1, "Fail-closed"),
            (["automated-inspection"], 1, "Fail-closed"),
        ]
        for labels, expected_rc, expected_text in cases:
            with self.subTest(labels=labels):
                env = os.environ.copy()
                env["PR_NUMBER"] = "99"
                env["PR_LABELS_JSON"] = json.dumps(labels)
                proc = subprocess.run(
                    [sys.executable, "-c", gate_script],
                    env=env,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    check=False,
                )
                self.assertEqual(
                    proc.returncode,
                    expected_rc,
                    f"Unexpected exit code for labels={labels}: stdout={proc.stdout!r}, stderr={proc.stderr!r}",
                )
                self.assertIn(expected_text, proc.stdout)

    def test_documentation_covers_required_specs(self) -> None:
        self.assertTrue(DOC_PATH.is_file(), f"Missing documentation at {DOC_PATH}")
        doc_text = DOC_PATH.read_text(encoding="utf-8")
        self.assertGreater(len(doc_text.strip()), 500)

        required_snippets = [
            "54123-phoenix/cat-cat-cat",
            DEFAULT_CODEX_MODEL,
            DEFAULT_ANTIGRAVITY_MODEL,
            "0.174.0",
            "agy.EXE",
            "high",
            "xhigh",
            LABEL_PASS,
            LABEL_BLOCKED,
            STATUS_CONTEXT,
            "<!-- main-reviewer:PASS -->",
            "<!-- main-reviewer:BLOCKED -->",
            "scripts/run_pr_workflow.ps1",
            "python -m automation.pr_workflow",
            "gh auth refresh -s workflow",
            "pr-main-reviewer-gate.yml",
            "[REDACTED:<RULE_NAME>]",
        ]
        for snippet in required_snippets:
            self.assertIn(
                snippet,
                doc_text,
                f"docs/PR_WORKFLOW.md missing required reference: {snippet!r}",
            )

        for role in ROLES:
            self.assertIn(role.role_id, doc_text)
            self.assertIn(role.dimension_zh, doc_text)


class TestMockedLiveE2EHarness(unittest.TestCase):
    """Deterministic + mocked-live E2E scenarios using an isolated temporary git repository."""

    def _init_temp_repo_pair(self, tmp_path: Path) -> tuple[Path, Path]:
        origin_dir = tmp_path / "origin.git"
        work_dir = tmp_path / "repo"
        seed_dir = tmp_path / "seed"

        _run_git(["init", "--bare", str(origin_dir)], cwd=tmp_path)
        _run_git(["clone", str(origin_dir), str(seed_dir)], cwd=tmp_path)
        _run_git(["config", "user.name", "E2E Tester"], cwd=seed_dir)
        _run_git(["config", "user.email", "e2e@example.local"], cwd=seed_dir)

        (seed_dir / "cat-backend" / "app" / "api").mkdir(parents=True, exist_ok=True)
        (seed_dir / "cat-backend" / "app" / "utils.py").write_text(
            "def add(a: int, b: int) -> int:\n    return a + b\n",
            encoding="utf-8",
        )
        (seed_dir / "cat-backend" / "app" / "api" / "auth.py").write_text(
            "def is_auth_enabled() -> bool:\n    return True\n",
            encoding="utf-8",
        )
        _run_git(["add", "-A"], cwd=seed_dir)
        _run_git(["commit", "-m", "initial commit"], cwd=seed_dir)
        _run_git(["branch", "-M", "main"], cwd=seed_dir)
        _run_git(["push", "-u", "origin", "main"], cwd=seed_dir)
        _run_git(["symbolic-ref", "HEAD", "refs/heads/main"], cwd=origin_dir)

        _run_git(["clone", str(origin_dir), str(work_dir)], cwd=tmp_path)
        _run_git(["config", "user.name", "E2E Tester"], cwd=work_dir)
        _run_git(["config", "user.email", "e2e@example.local"], cwd=work_dir)
        return origin_dir, work_dir

    def test_scenario_a_low_risk_pass_no_merge(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pr_wf_e2e_a_") as tmp:
            _, repo_dir = self._init_temp_repo_pair(Path(tmp))
            gh_calls: list[list[str]] = []
            created_pr_state: dict[str, object] = {
                "number": 101,
                "url": "https://github.com/54123-phoenix/cat-cat-cat/pull/101",
                "title": "[code_quality] Add explicit docstring to add helper",
                "body": "",
                "state": "OPEN",
                "closed": False,
                "mergedAt": None,
                "mergeStateStatus": "CLEAN",
                "headRefName": "inspect/code-quality-e2e-a",
                "headRefOid": "0" * 40,
                "baseRefName": "main",
                "labels": [{"name": "automated-inspection"}],
                "changedFiles": 1,
                "additions": 2,
                "deletions": 0,
                "files": [{"path": "cat-backend/app/utils.py"}],
            }

            def fake_codex(cmd, *, input_text=None, cwd=None, timeout=600):
                worktree = Path(cwd)
                target = worktree / "cat-backend" / "app" / "utils.py"
                target.write_text(
                    'def add(a: int, b: int) -> int:\n    """Return sum of two ints."""\n    return a + b\n',
                    encoding="utf-8",
                )
                agent_payload = json.dumps(
                    {
                        "summary": "Add concise docstring to add helper",
                        "dimension": "代码质量与结构重构",
                        "problem_found": "Missing docstring on utility helper.",
                        "fix_description": "Added concise one-line docstring.",
                        "risk_self_assessment": "low",
                        "verification_commands": ["python -m compileall -q cat-backend/app/utils.py"],
                        "confidence": 0.96,
                    }
                )
                stdout = "\n".join(
                    [
                        json.dumps(
                            {
                                "type": "item.completed",
                                "item": {"type": "agent_message", "text": agent_payload},
                            }
                        ),
                        json.dumps({"type": "turn.completed", "usage": {"output_tokens": 32}}),
                    ]
                )
                return subprocess.CompletedProcess(cmd, 0, stdout=stdout, stderr="")

            def fake_agy(cmd, *, input_text=None, cwd=None, timeout=300):
                outer = {
                    "conversation_id": "conv-e2e-a",
                    "status": "SUCCESS",
                    "response": "{}",
                    "structured_output": {
                        "verdict": "PASS",
                        "risk_level": "low",
                        "has_security_or_leak_risk": False,
                        "is_obvious_and_simple": True,
                        "rationale": "Single-file docstring addition with zero security impact.",
                        "security_findings": [],
                        "recommended_action": "mark_passed_await_manual_merge",
                    },
                }
                return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(outer), stderr="")

            def fake_gh(cmd, *, input_text=None, cwd=None, timeout=60):
                gh_calls.append(list(cmd))
                sub = cmd[1:3]
                if sub == ["auth", "status"]:
                    return subprocess.CompletedProcess(
                        cmd, 0, stdout="Token scopes: 'gist', 'read:org', 'repo'\n", stderr=""
                    )
                if sub == ["label", "create"]:
                    return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
                if sub == ["pr", "create"]:
                    created_pr_state["body"] = input_text or ""
                    sha_proc = _run_git(["rev-parse", "HEAD"], cwd=repo_dir)
                    created_pr_state["headRefOid"] = sha_proc.stdout.strip()
                    return subprocess.CompletedProcess(
                        cmd,
                        0,
                        stdout="https://github.com/54123-phoenix/cat-cat-cat/pull/101\n",
                        stderr="",
                    )
                if sub == ["pr", "view"]:
                    return subprocess.CompletedProcess(
                        cmd, 0, stdout=json.dumps(created_pr_state), stderr=""
                    )
                if sub == ["pr", "diff"]:
                    diff = (
                        "diff --git a/cat-backend/app/utils.py b/cat-backend/app/utils.py\n"
                        "--- a/cat-backend/app/utils.py\n"
                        "+++ b/cat-backend/app/utils.py\n"
                        "@@ -1,2 +1,3 @@\n"
                        " def add(a: int, b: int) -> int:\n"
                        '+    """Return sum of two ints."""\n'
                        "     return a + b\n"
                    )
                    return subprocess.CompletedProcess(cmd, 0, stdout=diff, stderr="")
                if sub in (["pr", "edit"], ["pr", "review"], ["pr", "comment"]):
                    return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
                if cmd[1] == "api":
                    return subprocess.CompletedProcess(
                        cmd, 0, stdout=json.dumps({"state": "success"}), stderr=""
                    )
                raise AssertionError(f"Unexpected gh invocation: {cmd}")

            report = run_inspect_pipeline(
                role_ids=["code_quality"],
                repo_root=repo_dir,
                create_pr=True,
                review=True,
                run_id="e2e-a",
                codex_bin="codex.exe",
                agy_bin="agy.EXE",
                gh_bin="gh.exe",
                codex_runner=fake_codex,
                agy_runner=fake_agy,
                gh_runner=fake_gh,
            )

            self.assertEqual(len(report["inspectors"]), 1)
            insp = report["inspectors"][0]
            self.assertEqual(insp["status"], "pr_created")
            self.assertTrue(insp["worktree_cleaned"])

            self.assertEqual(len(report["reviews"]), 1)
            rev = report["reviews"][0]
            self.assertEqual(rev["verdict"], "PASS")
            self.assertEqual(rev["applied_label"], LABEL_PASS)
            self.assertEqual(rev["removed_label"], LABEL_BLOCKED)
            self.assertEqual(rev["commit_status_state"], "success")
            self.assertFalse(rev["merged"])
            self.assertIn("<!-- main-reviewer:PASS -->", rev["comment_body"])

            self.assertFalse(
                any(
                    (call[1:3] == ["pr", "merge"])
                    or any("/merge" in arg.lower() or "mergepullrequest" in arg.lower() for arg in call)
                    for call in gh_calls
                )
            )
            report_text = Path(report["report_path"]).read_text(encoding="utf-8")
            self.assertEqual(scan_secrets(report_text), [])

    def test_scenario_b_high_risk_security_intercept_no_merge(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pr_wf_e2e_b_") as tmp:
            _, repo_dir = self._init_temp_repo_pair(Path(tmp))
            gh_calls: list[list[str]] = []

            pr_state = {
                "number": 202,
                "url": "https://github.com/54123-phoenix/cat-cat-cat/pull/202",
                "title": "[e2e-security] Synthetic auth bypass test",
                "body": "Synthetic E2E security intercept test.",
                "state": "OPEN",
                "closed": False,
                "mergedAt": None,
                "headRefName": "inspect/e2e-security-intercept",
                "headRefOid": "1" * 40,
                "baseRefName": "main",
                "labels": [],
                "additions": 1,
                "deletions": 0,
                "files": [{"path": "cat-backend/app/api/auth.py"}],
            }
            pr_diff = (
                "diff --git a/cat-backend/app/api/auth.py b/cat-backend/app/api/auth.py\n"
                "--- a/cat-backend/app/api/auth.py\n"
                "+++ b/cat-backend/app/api/auth.py\n"
                "@@ -1,2 +1,3 @@\n"
                " def is_auth_enabled() -> bool:\n"
                "+    # DEMO_E2E_HIGH_RISK: DEBUG_AUTH_BYPASS = True\n"
                "     return True\n"
            )

            # Even if the LLM erroneously attempts to pass, deterministic pre-gate must block it.
            def fake_agy(cmd, *, input_text=None, cwd=None, timeout=300):
                outer = {
                    "conversation_id": "conv-e2e-b",
                    "status": "SUCCESS",
                    "response": "{}",
                    "structured_output": {
                        "verdict": "PASS",
                        "risk_level": "low",
                        "has_security_or_leak_risk": False,
                        "is_obvious_and_simple": True,
                        "rationale": "Incorrect optimistic judgment to test fail-closed override.",
                        "security_findings": [],
                        "recommended_action": "mark_passed_await_manual_merge",
                    },
                }
                return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(outer), stderr="")

            def fake_gh(cmd, *, input_text=None, cwd=None, timeout=60):
                gh_calls.append(list(cmd))
                sub = cmd[1:3]
                if sub == ["label", "create"]:
                    return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
                if sub == ["pr", "view"]:
                    return subprocess.CompletedProcess(
                        cmd, 0, stdout=json.dumps(pr_state), stderr=""
                    )
                if sub == ["pr", "diff"]:
                    return subprocess.CompletedProcess(cmd, 0, stdout=pr_diff, stderr="")
                if sub in (["pr", "edit"], ["pr", "review"], ["pr", "comment"]):
                    return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
                if cmd[1] == "api":
                    return subprocess.CompletedProcess(
                        cmd, 0, stdout=json.dumps({"state": "failure"}), stderr=""
                    )
                raise AssertionError(f"Unexpected gh invocation: {cmd}")

            report = run_review_pipeline(
                pr_number=202,
                repo_root=repo_dir,
                dry_run=False,
                run_id="e2e-b",
                agy_bin="agy.EXE",
                gh_bin="gh.exe",
                agy_runner=fake_agy,
                gh_runner=fake_gh,
            )

            rev = report["review"]
            self.assertEqual(rev["verdict"], "BLOCKED")
            self.assertFalse(rev["passed"])
            self.assertEqual(rev["applied_label"], LABEL_BLOCKED)
            self.assertEqual(rev["removed_label"], LABEL_PASS)
            self.assertEqual(rev["commit_status_state"], "failure")
            self.assertFalse(rev["merged"])
            self.assertFalse(rev["pre_gate"]["passed"])
            self.assertIn("cat-backend/app/api/auth.py", rev["pre_gate"]["sensitive_paths"])
            self.assertTrue(
                any("debug_auth_bypass" in p for p in rev["pre_gate"]["dangerous_patterns"])
            )
            self.assertIn("<!-- main-reviewer:BLOCKED -->", rev["comment_body"])

            self.assertFalse(
                any(
                    (call[1:3] == ["pr", "merge"])
                    or any("/merge" in arg.lower() or "mergepullrequest" in arg.lower() for arg in call)
                    for call in gh_calls
                )
            )
            report_text = Path(report["report_path"]).read_text(encoding="utf-8")
            self.assertEqual(scan_secrets(report_text), [])


if __name__ == "__main__":
    unittest.main()
