"""Independent black-box acceptance tests for the PR workflow (M2 + M3 + M4).

Derived strictly from ``ORIGINAL_REQUEST.md`` and ``SPEC.md`` contracts.
"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automation.pr_workflow import (
    cli_adapters,
    config,
    github_ops,
    redact,
    reviewer,
    roles,
    schemas,
)


def _fake_runner_for_versions(version_map: dict[str, str]):
    def _runner(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        exe = str(cmd[0])
        if exe in version_map:
            return subprocess.CompletedProcess(
                args=cmd,
                returncode=0,
                stdout=version_map[exe],
                stderr="",
            )
        return subprocess.CompletedProcess(
            args=cmd,
            returncode=1,
            stdout="",
            stderr="unknown binary",
        )

    return _runner


def _sample_review_dict(
    *,
    verdict: str = "PASS",
    risk_level: str = "low",
    has_security_or_leak_risk: bool = False,
    is_obvious_and_simple: bool = True,
    recommended_action: str = "mark_passed_await_manual_merge",
    rationale: str = "Simple low-risk change.",
    security_findings: list[str] | None = None,
) -> dict[str, object]:
    return {
        "verdict": verdict,
        "risk_level": risk_level,
        "has_security_or_leak_risk": has_security_or_leak_risk,
        "is_obvious_and_simple": is_obvious_and_simple,
        "rationale": rationale,
        "security_findings": [] if security_findings is None else security_findings,
        "recommended_action": recommended_action,
    }


class TestBinaryResolutionContracts(unittest.TestCase):
    """R4 & SPEC §4.1/4.2 binary resolution contracts."""

    def test_resolve_codex_bin_rejects_old_version_and_accepts_supported(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            old_bin = root / "old_codex.exe"
            new_bin = root / "new_codex.exe"
            old_bin.write_text("stub", encoding="utf-8")
            new_bin.write_text("stub", encoding="utf-8")

            runner = _fake_runner_for_versions(
                {
                    str(old_bin): "codex-cli 0.144.4\n",
                    str(new_bin): "codex-cli 0.174.0-alpha.17\n",
                }
            )

            self.assertFalse(config.is_codex_version_supported(old_bin, runner=runner))
            self.assertTrue(config.is_codex_version_supported(new_bin, runner=runner))

            # Old CODEX_BIN must be rejected; fallback to valid which() binary succeeds.
            with mock.patch.dict(os.environ, {"CODEX_BIN": str(old_bin)}, clear=False):
                resolved = config.resolve_codex_bin(
                    runner=runner,
                    which_fn=lambda name: str(new_bin) if name in ("codex", "codex.exe") else None,
                    config_path=root / "nonexistent_config.toml",
                )
            self.assertEqual(Path(resolved), new_bin)

            # Explicit valid CODEX_BIN resolves directly.
            with mock.patch.dict(os.environ, {"CODEX_BIN": str(new_bin)}, clear=False):
                resolved_direct = config.resolve_codex_bin(
                    runner=runner,
                    which_fn=lambda _name: None,
                    config_path=root / "nonexistent_config.toml",
                )
            self.assertEqual(Path(resolved_direct), new_bin)

    def test_resolve_codex_bin_raises_when_only_unsupported_binary_exists(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            old_bin = root / "codex_0_144_4.exe"
            old_bin.write_text("stub", encoding="utf-8")
            runner = _fake_runner_for_versions({str(old_bin): "codex-cli 0.144.4\n"})

            # Force Windows PowerShell Appx lookup to return nothing by mocking non-existent config
            # and overriding env + runner returning non-0.174 path.
            with mock.patch.dict(os.environ, {"CODEX_BIN": str(old_bin)}, clear=False):
                with mock.patch("automation.pr_workflow.config.subprocess.run", side_effect=runner):
                    with self.assertRaises((RuntimeError, FileNotFoundError, ValueError)):
                        config.resolve_codex_bin(
                            runner=runner,
                            which_fn=lambda _name: str(old_bin),
                            config_path=root / "missing.toml",
                        )

    def test_resolve_antigravity_bin_resolves_agy_exe_and_rejects_gui_launcher(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            agy_exe = root / "agy.EXE"
            gui_cmd = root / "antigravity-ide.cmd"
            agy_exe.write_text("stub", encoding="utf-8")
            gui_cmd.write_text("stub", encoding="utf-8")

            def _which(name: str) -> str | None:
                if name.lower() in ("agy.exe", "agy"):
                    return str(agy_exe)
                if "ide" in name.lower():
                    return str(gui_cmd)
                return None

            with mock.patch.dict(os.environ, {"ANTIGRAVITY_BIN": ""}, clear=False):
                resolved = config.resolve_antigravity_bin(which_fn=_which)
            self.assertEqual(Path(resolved), agy_exe)
            self.assertNotIn("antigravity-ide", resolved.lower())

            with mock.patch.dict(os.environ, {"ANTIGRAVITY_BIN": str(agy_exe)}, clear=False):
                resolved_env = config.resolve_antigravity_bin(which_fn=lambda _name: None)
            self.assertEqual(Path(resolved_env), agy_exe)


class TestCliCommandBuilderContracts(unittest.TestCase):
    """R4 & SPEC §4.1/4.2 CLI flag and security contracts."""

    def test_build_codex_command_enforces_required_flags_and_never_trust(self) -> None:
        for effort in ("high", "xhigh"):
            cmd = cli_adapters.build_codex_command(
                codex_bin="C:/codex/codex.exe",
                worktree_dir="E:/ai_test/cat/artifacts/wt1",
                schema_path="E:/ai_test/cat/schema.json",
                model="gpt-6.2-astra",
                effort=effort,
                sandbox="workspace-write",
            )
            self.assertEqual(cmd[0], "C:/codex/codex.exe")
            self.assertEqual(cmd[1], "exec")
            self.assertIn("--ignore-user-config", cmd)
            self.assertNotIn("--trust", cmd)
            self.assertEqual(cmd[-1], "-")

            # Model flag: -m gpt-6.2-astra
            m_idx = cmd.index("-m")
            self.assertEqual(cmd[m_idx + 1], "gpt-6.2-astra")

            # -c overrides for effort, approval_policy, windows.sandbox
            c_values = [cmd[i + 1] for i, tok in enumerate(cmd) if tok == "-c" and i + 1 < len(cmd)]
            self.assertIn(f'model_reasoning_effort="{effort}"', c_values)
            self.assertIn('approval_policy="never"', c_values)
            self.assertIn('windows.sandbox="elevated"', c_values)

            # Sandbox and schema
            s_idx = cmd.index("-s")
            self.assertEqual(cmd[s_idx + 1], "workspace-write")
            self.assertIn("--ephemeral", cmd)
            self.assertIn("--json", cmd)
            self.assertIn("--output-schema", cmd)

    def test_build_codex_command_defaults_to_astra_and_rejects_disallowed_effort_or_sandbox(self) -> None:
        default_cmd = cli_adapters.build_codex_command(
            codex_bin="codex.exe",
            worktree_dir=".",
            schema_path="schema.json",
        )
        m_idx = default_cmd.index("-m")
        self.assertEqual(default_cmd[m_idx + 1], "gpt-6.2-astra")

        with self.assertRaises(ValueError):
            cli_adapters.build_codex_command(
                codex_bin="codex.exe",
                worktree_dir=".",
                schema_path="schema.json",
                effort="low",
            )
        with self.assertRaises(ValueError):
            cli_adapters.build_codex_command(
                codex_bin="codex.exe",
                worktree_dir=".",
                schema_path="schema.json",
                sandbox="danger-full-access",
            )

    def test_build_antigravity_command_enforces_flags_and_equals_prompt(self) -> None:
        prompt_text = "--model evil-override\nInspect PR diff safely."
        cmd = cli_adapters.build_antigravity_command(
            agy_bin="D:/Tools/agy/bin/agy.EXE",
            prompt=prompt_text,
            schema_path="E:/ai_test/cat/review_schema.json",
        )
        self.assertEqual(cmd[0], "D:/Tools/agy/bin/agy.EXE")

        def _flag_val(flag: str) -> str:
            idx = cmd.index(flag)
            return cmd[idx + 1]

        self.assertEqual(_flag_val("--model"), "gemini-4-neon-high")
        self.assertEqual(_flag_val("--effort"), "high")
        self.assertEqual(_flag_val("--output-format"), "json")
        self.assertEqual(_flag_val("--mode"), "plan")
        self.assertIn("--disable-slash-commands", cmd)
        self.assertIn("--sandbox", cmd)
        self.assertIn("--json-schema", cmd)

        # -p=... must be attached with '=' and never passed as separate '-p', prompt tokens
        self.assertNotIn("-p", cmd)
        self.assertIn(f"-p={prompt_text}", cmd)


class TestAntigravityParsingAndSchemaContracts(unittest.TestCase):
    """SPEC §4.2 item 5 & §5.3 schema/parsing contracts."""

    def test_parse_antigravity_json_prefers_structured_output_over_duplicate_response(self) -> None:
        structured = _sample_review_dict(
            verdict="PASS",
            risk_level="low",
            has_security_or_leak_risk=False,
            is_obvious_and_simple=True,
            recommended_action="mark_passed_await_manual_merge",
            rationale="Clean single-line typo fix.",
        )
        stale_dup = _sample_review_dict(
            verdict="BLOCKED",
            risk_level="high",
            has_security_or_leak_risk=True,
            is_obvious_and_simple=False,
            recommended_action="intercept_needs_human_approval",
            rationale="Stale duplicate turn text.",
        )
        payload = {
            "conversation_id": "conv-123",
            "status": "SUCCESS",
            "response": json.dumps(stale_dup) + "\n" + json.dumps(stale_dup) + "\n",
            "structured_output": structured,
            "usage": {"total_tokens": 42},
        }
        parsed, conv_id, status, _raw_resp, usage, error = cli_adapters.parse_antigravity_json(
            json.dumps(payload)
        )
        self.assertIsNone(error)
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed.verdict, "PASS")
        self.assertEqual(parsed.rationale, "Clean single-line typo fix.")
        self.assertEqual(conv_id, "conv-123")
        self.assertEqual(status, "SUCCESS")
        self.assertEqual(usage, {"total_tokens": 42})

    def test_parse_antigravity_json_falls_back_via_raw_decode_on_concatenated_response(self) -> None:
        obj = _sample_review_dict(
            verdict="BLOCKED",
            risk_level="high",
            has_security_or_leak_risk=True,
            is_obvious_and_simple=False,
            recommended_action="intercept_needs_human_approval",
            rationale="Detected auth bypass.",
            security_findings=["Modifies auth middleware"],
        )
        concatenated = json.dumps(obj) + "\n" + json.dumps(obj) + "\n"
        payload = {
            "conversation_id": "conv-456",
            "status": "SUCCESS",
            "response": concatenated,
        }
        parsed, conv_id, status, _raw_resp, _usage, error = cli_adapters.parse_antigravity_json(
            json.dumps(payload)
        )
        self.assertIsNone(error)
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed.verdict, "BLOCKED")
        self.assertTrue(parsed.has_security_or_leak_risk)
        self.assertEqual(parsed.security_findings, ("Modifies auth middleware",))
        self.assertEqual(conv_id, "conv-456")
        self.assertEqual(status, "SUCCESS")

    def test_schema_validation_rejects_invalid_enum_or_missing_field(self) -> None:
        bad = _sample_review_dict(verdict="MAYBE")
        with self.assertRaises(schemas.SchemaValidationError):
            schemas.MainReviewOutput.from_dict(bad)

        incomplete = {"summary": "only summary"}
        with self.assertRaises(schemas.SchemaValidationError):
            schemas.InspectorOutput.from_dict(incomplete)


class TestRedactionAndDiffScanContracts(unittest.TestCase):
    """SPEC §5.4 secret redaction and diff scanning contracts."""

    def _build_synthetic_secrets(self) -> list[tuple[str, str]]:
        # Construct tokens dynamically so static source files never hold literal patterns.
        return [
            ("ghp", "ghp_" + "AbCdEfGhIjKlMnOpQrStUvWxYz1234567890"),
            ("gho", "gho_" + "ZxCvBnMaSdFgHjKlQwErTyUiOp0987654321"),
            ("github_pat", "github_pat_" + "11AAAAAA_BBBBBBBBBBBBBBBBBBBBBBBBBB"),
            ("sk", "sk-" + "projTestKeyValue1234567890ABCDEF"),
            ("jwt", "eyJ" + "hbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9." + "eyJzdWIiOiIxMjM0NTY3ODkwIn0." + "SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c"),
            ("bearer", "Bearer " + "superSecretTokenValue9876543210"),
            ("private_key", "-----BEGIN " + "RSA PRIVATE KEY-----"),
            ("jwt_secret_env", "JWT_SECRET=" + "my_super_secret_jwt_value"),
            ("admin_password_env", "ADMIN_PASSWORD=" + "TopSecretAdminPass!"),
        ]

    def test_redact_text_masks_all_required_secret_classes_and_ignores_placeholders(self) -> None:
        for label, secret in self._build_synthetic_secrets():
            with self.subTest(secret_class=label):
                redacted = redact.redact_text(f"prefix {secret} suffix")
                self.assertNotIn(secret, redacted)
                self.assertIn("[REDACTED:", redacted)
                # Re-running redaction/scanning on already redacted text must remain idempotent
                # and must not report new matches for [REDACTED:...] placeholders.
                self.assertEqual(redact.redact_text(redacted), redacted)
                self.assertEqual(redact.scan_secrets(redacted), [])

        placeholder_line = "token=[REDACTED:GITHUB_TOKEN] pass=[REDACTED:SENSITIVE_ENV]"
        self.assertEqual(redact.scan_secrets(placeholder_line), [])
        self.assertEqual(redact.redact_text(placeholder_line), placeholder_line)

    def test_scan_diff_added_lines_catches_added_secrets_and_ignores_placeholders(self) -> None:
        secrets_list = self._build_synthetic_secrets()
        added_lines = "\n".join(f"+{label}_val = {secret}" for label, secret in secrets_list)
        diff_text = (
            "diff --git a/app/config.py b/app/config.py\n"
            "--- a/app/config.py\n"
            "+++ b/app/config.py\n"
            "@@ -1,2 +1,12 @@\n"
            "-# removed secret\n"
            " safe_placeholder = [REDACTED:GITHUB_TOKEN]\n"
            "+safe_added = '[REDACTED:LLM_API_KEY]'\n"
            f"{added_lines}\n"
        )
        matches = redact.scan_diff_added_lines(diff_text)
        self.assertGreaterEqual(len(matches), len(secrets_list))
        for match in matches:
            self.assertIn("[REDACTED:", match.redacted_snippet)
            for _label, secret in secrets_list:
                self.assertNotIn(secret, match.redacted_snippet)


class TestGitHubOpsNoMergeAndRedactionContracts(unittest.TestCase):
    """R3 & SPEC §5.3/5.4 GitHub operations contracts."""

    def test_no_merge_apis_or_calls_exist_in_pr_workflow_package(self) -> None:
        pkg_dir = Path(github_ops.__file__).resolve().parent
        # Check github_ops has no merge function attribute
        public_funcs = [name for name in dir(github_ops) if "merge" in name.lower()]
        self.assertEqual(public_funcs, [], f"Forbidden merge symbols in github_ops: {public_funcs}")

        # Static AST + literal check across non-test module files under automation/pr_workflow/
        for py_file in pkg_dir.glob("*.py"):
            source = py_file.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.FunctionDef) and "merge" in node.name.lower():
                    self.fail(f"Forbidden merge function {node.name} in {py_file.name}")
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    lowered = node.value.lower()
                    self.assertNotIn("gh pr merge", lowered, f"Forbidden command in {py_file.name}")
                    if "/pulls/" in lowered or "/repos/" in lowered:
                        self.assertNotIn("/merge", lowered, f"Forbidden merge endpoint in {py_file.name}")

    def test_github_ops_redacts_secrets_from_pr_bodies_and_comments_before_invoking_gh(self) -> None:
        captured_cmds: list[list[str]] = []

        def _fake_gh_runner(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
            captured_cmds.append(list(cmd))
            # Return valid JSON when create_pr calls gh pr create / gh pr view
            if "pr" in cmd and "create" in cmd:
                return subprocess.CompletedProcess(cmd, 0, stdout="https://github.com/54123-phoenix/cat-cat-cat/pull/99\n", stderr="")
            if "pr" in cmd and "view" in cmd:
                return subprocess.CompletedProcess(
                    cmd,
                    0,
                    stdout=json.dumps({"number": 99, "url": "https://github.com/54123-phoenix/cat-cat-cat/pull/99", "merged": False}),
                    stderr="",
                )
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

        fake_ghp = "ghp_" + "SecretTokenShouldNotLeak1234567890"
        fake_sk = "sk-" + "SecretLlmKeyShouldNotLeak12345678"
        fake_env = "JWT_SECRET=" + "DoNotLeakJwtSecretValue"

        pr_meta = github_ops.create_pr(
            head="inspect/test-branch",
            base="main",
            title=f"Fix config token {fake_ghp}",
            body=f"Details:\n- key: {fake_sk}\n- env: {fake_env}\n",
            gh_bin="gh.exe",
            runner=_fake_gh_runner,
        )
        self.assertFalse(pr_meta.get("merged", False))

        github_ops.post_pr_review_comment(
            pr_number=99,
            body=f"Review comment saw {fake_ghp} and {fake_env}",
            gh_bin="gh.exe",
            runner=_fake_gh_runner,
        )

        self.assertGreaterEqual(len(captured_cmds), 2)
        all_args_text = "\n".join(" ".join(c) for c in captured_cmds)
        for raw_secret in (fake_ghp, fake_sk, fake_env):
            self.assertNotIn(raw_secret, all_args_text)
        self.assertIn("[REDACTED:", all_args_text)


class TestRolesAndDimensionsContracts(unittest.TestCase):
    """R2, R4 & SPEC §5.2 7-dimension inspector role contracts."""

    EXPECTED_ROLES = {
        "code_quality",
        "security_audit",
        "product_ux",
        "frontend_layout",
        "backend_db",
        "test_coverage",
        "perf_a11y_eng",
    }

    def test_all_seven_r2_dimensions_configured_with_gpt_6_2_astra(self) -> None:
        all_roles = roles.list_roles()
        role_ids = {r.role_id for r in all_roles}
        self.assertEqual(role_ids, self.EXPECTED_ROLES)

        for role_id in self.EXPECTED_ROLES:
            role = roles.get_role(role_id)
            self.assertEqual(role.model, "gpt-6.2-astra")
            self.assertIn(role.effort, ("high", "xhigh"))
            self.assertTrue(role.branch_prefix.startswith("inspect/"))
            self.assertTrue(role.dimension_zh.strip())
            self.assertGreater(len(role.allowed_path_prefixes), 0)

        with self.assertRaises((KeyError, ValueError)):
            roles.get_role("nonexistent_dimension")

    def test_is_path_allowed_blocks_traversal_and_out_of_scope_edits(self) -> None:
        code_role = roles.get_role("code_quality")
        self.assertTrue(roles.is_path_allowed(code_role, "cat-backend/app/crud.py"))
        self.assertTrue(roles.is_path_allowed(code_role, "cat-frontend/src/api.ts"))

        # Path traversal & absolute paths must be rejected
        for bad_path in (
            "../cat-backend/app/crud.py",
            "cat-backend/app/../../etc/passwd",
            "..\\cat-backend\\app\\crud.py",
            "/etc/passwd",
            "",
            ".env",
            "cat-backend/alembic/versions/001_init.py",
            "docs/README.md",
        ):
            with self.subTest(path=bad_path):
                self.assertFalse(roles.is_path_allowed(code_role, bad_path))

    def test_perf_a11y_eng_workflow_scope_gating(self) -> None:
        perf_role = roles.get_role("perf_a11y_eng")
        self.assertTrue(roles.is_path_allowed(perf_role, "scripts/check_assets.py"))
        self.assertFalse(
            roles.is_path_allowed(perf_role, ".github/workflows/ci.yml", has_workflow_scope=False)
        )
        self.assertTrue(
            roles.is_path_allowed(perf_role, ".github/workflows/ci.yml", has_workflow_scope=True)
        )


class TestMainReviewerFailClosedGatingContracts(unittest.TestCase):
    """R3 & SPEC §5.3 Main Reviewer tiered gating & fail-closed pre-gate contracts."""

    def _make_agy_runner(self, review_payload: dict[str, object], recorded_cmds: list[list[str]]):
        def _runner(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
            recorded_cmds.append(list(cmd))
            envelope = {
                "conversation_id": "conv-accept-1",
                "status": "SUCCESS",
                "response": json.dumps(review_payload),
                "structured_output": review_payload,
                "usage": {"total_tokens": 100},
            }
            return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(envelope), stderr="")

        return _runner

    def _make_gh_runner(self, recorded_cmds: list[list[str]]):
        def _runner(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
            recorded_cmds.append(list(cmd))
            return subprocess.CompletedProcess(cmd, 0, stdout="{}", stderr="")

        return _runner

    def _base_low_risk_ctx(self, **overrides: object) -> reviewer.PRContext:
        defaults: dict[str, object] = {
            "number": 42,
            "title": "Fix minor typo in Home page copy",
            "body": "Simple wording fix.",
            "head_ref": "inspect/code-quality-1",
            "head_sha": "deadbeef1234567890",
            "base_ref": "main",
            "diff_text": (
                "diff --git a/cat-frontend/src/pages/Home.tsx b/cat-frontend/src/pages/Home.tsx\n"
                "--- a/cat-frontend/src/pages/Home.tsx\n"
                "+++ b/cat-frontend/src/pages/Home.tsx\n"
                "@@ -10,1 +10,1 @@\n"
                "-const label = 'Helo';\n"
                "+const label = 'Hello';\n"
            ),
            "changed_files": ("cat-frontend/src/pages/Home.tsx",),
            "additions": 1,
            "deletions": 1,
            "url": "https://github.com/54123-phoenix/cat-cat-cat/pull/42",
            "labels": ("automated-inspection",),
            "merged": False,
            "verification_failed": False,
        }
        defaults.update(overrides)
        return reviewer.PRContext(**defaults)  # type: ignore[arg-type]

    def test_low_risk_simple_pr_passes_and_never_merges(self) -> None:
        agy_cmds: list[list[str]] = []
        gh_cmds: list[list[str]] = []
        ctx = self._base_low_risk_ctx()
        optimistic_pass = _sample_review_dict(
            verdict="PASS",
            risk_level="low",
            has_security_or_leak_risk=False,
            is_obvious_and_simple=True,
            recommended_action="mark_passed_await_manual_merge",
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            decision = reviewer.review_pr(
                pr_context=ctx,
                repo_root=Path(tmpdir),
                bundle_dir=Path(tmpdir) / "bundles",
                dry_run=False,
                agy_bin="agy.EXE",
                gh_bin="gh.exe",
                agy_runner=self._make_agy_runner(optimistic_pass, agy_cmds),
                gh_runner=self._make_gh_runner(gh_cmds),
            )

        self.assertTrue(decision.passed)
        self.assertEqual(decision.verdict, "PASS")
        self.assertFalse(decision.merged)
        self.assertEqual(decision.applied_label, "auto-reviewed-pass")
        self.assertEqual(decision.removed_label, "needs-human-approval")
        self.assertEqual(decision.commit_status_state, "success")
        self.assertIn("<!-- main-reviewer:PASS -->", decision.comment_body)

        gh_flat = "\n".join(" ".join(c) for c in gh_cmds)
        self.assertIn("auto-reviewed-pass", gh_flat)
        self.assertIn("main-reviewer/antigravity", gh_flat)
        self.assertIn("success", gh_flat)
        self.assertNotIn("gh pr merge", gh_flat.lower())
        self.assertNotIn("/merge", gh_flat.lower())

    def test_deterministic_pre_gate_overrides_optimistic_llm_pass(self) -> None:
        fake_ghp = "ghp_" + "BlockedSecretToken1234567890"
        cases: list[tuple[str, dict[str, object]]] = [
            (
                "secret_in_diff",
                {
                    "diff_text": (
                        "diff --git a/cat-frontend/src/api.ts b/cat-frontend/src/api.ts\n"
                        "--- a/cat-frontend/src/api.ts\n"
                        "+++ b/cat-frontend/src/api.ts\n"
                        "@@ -1,1 +1,2 @@\n"
                        f"+const tok = '{fake_ghp}';\n"
                    ),
                    "changed_files": ("cat-frontend/src/api.ts",),
                },
            ),
            (
                "high_sensitivity_auth_path",
                {
                    "changed_files": ("cat-backend/app/api/auth.py",),
                },
            ),
            (
                "high_sensitivity_admin_path",
                {
                    "changed_files": ("cat-backend/app/api/admin.py",),
                },
            ),
            (
                "high_sensitivity_redact_path",
                {
                    "changed_files": ("automation/pr_workflow/redact.py",),
                },
            ),
            (
                "high_sensitivity_env_path",
                {
                    "changed_files": (".env.production",),
                },
            ),
            (
                "dangerous_debug_auth_bypass",
                {
                    "diff_text": (
                        "diff --git a/cat-backend/app/utils.py b/cat-backend/app/utils.py\n"
                        "--- a/cat-backend/app/utils.py\n"
                        "+++ b/cat-backend/app/utils.py\n"
                        "@@ -1,1 +1,2 @@\n"
                        "+DEBUG_AUTH_BYPASS = True\n"
                    ),
                    "changed_files": ("cat-backend/app/utils.py",),
                },
            ),
            (
                "dangerous_verify_false",
                {
                    "diff_text": (
                        "diff --git a/cat-backend/app/client.py b/cat-backend/app/client.py\n"
                        "--- a/cat-backend/app/client.py\n"
                        "+++ b/cat-backend/app/client.py\n"
                        "@@ -1,1 +1,2 @@\n"
                        "+requests.get(url, verify=False)\n"
                    ),
                    "changed_files": ("cat-backend/app/client.py",),
                },
            ),
            (
                "dangerous_shell_true",
                {
                    "diff_text": (
                        "diff --git a/scripts/helper.py b/scripts/helper.py\n"
                        "--- a/scripts/helper.py\n"
                        "+++ b/scripts/helper.py\n"
                        "@@ -1,1 +1,2 @@\n"
                        "+subprocess.run(cmd, shell=True)\n"
                    ),
                    "changed_files": ("scripts/helper.py",),
                },
            ),
            (
                "too_many_changed_files",
                {
                    "changed_files": (
                        "cat-frontend/src/a.ts",
                        "cat-frontend/src/b.ts",
                        "cat-frontend/src/c.ts",
                        "cat-frontend/src/d.ts",
                        "cat-frontend/src/e.ts",
                    ),
                },
            ),
            (
                "too_many_changed_lines",
                {
                    "additions": 121,
                    "deletions": 0,
                },
            ),
            (
                "verification_failed",
                {
                    "verification_failed": True,
                },
            ),
        ]

        optimistic_pass = _sample_review_dict(
            verdict="PASS",
            risk_level="low",
            has_security_or_leak_risk=False,
            is_obvious_and_simple=True,
            recommended_action="mark_passed_await_manual_merge",
        )

        for label, overrides in cases:
            with self.subTest(case=label):
                agy_cmds: list[list[str]] = []
                gh_cmds: list[list[str]] = []
                ctx = self._base_low_risk_ctx(**overrides)
                with tempfile.TemporaryDirectory() as tmpdir:
                    decision = reviewer.review_pr(
                        pr_context=ctx,
                        repo_root=Path(tmpdir),
                        bundle_dir=Path(tmpdir) / "bundles",
                        dry_run=False,
                        agy_bin="agy.EXE",
                        gh_bin="gh.exe",
                        agy_runner=self._make_agy_runner(optimistic_pass, agy_cmds),
                        gh_runner=self._make_gh_runner(gh_cmds),
                    )

                self.assertFalse(decision.passed)
                self.assertEqual(decision.verdict, "BLOCKED")
                self.assertFalse(decision.merged)
                self.assertEqual(decision.applied_label, "needs-human-approval")
                self.assertEqual(decision.removed_label, "auto-reviewed-pass")
                self.assertEqual(decision.commit_status_state, "failure")
                self.assertIn("<!-- main-reviewer:BLOCKED -->", decision.comment_body)
                self.assertNotIn(fake_ghp, decision.comment_body)

                gh_flat = "\n".join(" ".join(c) for c in gh_cmds)
                self.assertIn("needs-human-approval", gh_flat)
                self.assertIn("failure", gh_flat)
                self.assertNotIn(fake_ghp, gh_flat)
                self.assertNotIn("gh pr merge", gh_flat.lower())
                self.assertNotIn("/merge", gh_flat.lower())

    def test_llm_medium_risk_or_non_simple_also_fails_closed(self) -> None:
        for bad_llm in (
            _sample_review_dict(verdict="PASS", risk_level="medium", is_obvious_and_simple=True),
            _sample_review_dict(verdict="PASS", risk_level="low", is_obvious_and_simple=False),
            _sample_review_dict(verdict="PASS", risk_level="low", has_security_or_leak_risk=True),
        ):
            agy_cmds: list[list[str]] = []
            gh_cmds: list[list[str]] = []
            ctx = self._base_low_risk_ctx()
            with tempfile.TemporaryDirectory() as tmpdir:
                decision = reviewer.review_pr(
                    pr_context=ctx,
                    repo_root=Path(tmpdir),
                    bundle_dir=Path(tmpdir) / "bundles",
                    dry_run=False,
                    agy_bin="agy.EXE",
                    gh_bin="gh.exe",
                    agy_runner=self._make_agy_runner(bad_llm, agy_cmds),
                    gh_runner=self._make_gh_runner(gh_cmds),
                )
            self.assertFalse(decision.passed)
            self.assertEqual(decision.verdict, "BLOCKED")
            self.assertEqual(decision.applied_label, "needs-human-approval")
            self.assertFalse(decision.merged)


class TestCliAndPowerShellBlackBoxContracts(unittest.TestCase):
    """CLI entrypoint & PowerShell wrapper black-box contracts."""

    REPO_ROOT = Path(__file__).resolve().parents[3]

    def test_python_cli_help_list_roles_and_sync_check(self) -> None:
        for args in (
            ["-m", "automation.pr_workflow", "--help"],
            ["-m", "automation.pr_workflow", "list-roles"],
            ["-m", "automation.pr_workflow", "sync-check"],
        ):
            with self.subTest(args=args):
                proc = subprocess.run(
                    [sys.executable, *args],
                    cwd=self.REPO_ROOT,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=60,
                )
                self.assertEqual(proc.returncode, 0, msg=f"stderr={proc.stderr}\nstdout={proc.stdout}")
                if args[-1] == "list-roles":
                    for role_id in TestRolesAndDimensionsContracts.EXPECTED_ROLES:
                        self.assertIn(role_id, proc.stdout)
                    self.assertIn("gpt-6.2-astra", proc.stdout)

    def test_powershell_wrapper_list_roles(self) -> None:
        if os.name != "nt":
            self.skipTest("PowerShell wrapper test requires Windows")
        proc = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                "scripts/run_pr_workflow.ps1",
                "list-roles",
            ],
            cwd=self.REPO_ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
        )
        self.assertEqual(proc.returncode, 0, msg=f"stderr={proc.stderr}\nstdout={proc.stdout}")
        for role_id in TestRolesAndDimensionsContracts.EXPECTED_ROLES:
            self.assertIn(role_id, proc.stdout)


class TestActionsGateTemplateContract(unittest.TestCase):
    """M4 Actions gate template contract (`pr-main-reviewer-gate.yml`)."""

    REPO_ROOT = Path(__file__).resolve().parents[3]
    TEMPLATE_PATH = REPO_ROOT / "automation" / "pr_workflow" / "templates" / "pr-main-reviewer-gate.yml"

    def test_actions_gate_template_enforces_labels_and_never_merges(self) -> None:
        if not self.TEMPLATE_PATH.exists():
            if os.environ.get("PR_WORKFLOW_REQUIRE_M4") == "1":
                self.fail(f"Missing M4 template: {self.TEMPLATE_PATH}")
            self.skipTest("M4 template pr-main-reviewer-gate.yml not yet landed")

        content = self.TEMPLATE_PATH.read_text(encoding="utf-8")
        try:
            import yaml  # type: ignore[import-untyped]
        except ImportError:
            yaml = None

        if yaml is not None:
            parsed = yaml.safe_load(content)
            self.assertIsInstance(parsed, dict)
            # In YAML 1.1, top-level 'on:' may parse as boolean True or string 'on'
            triggers = parsed.get("on") if "on" in parsed else parsed.get(True)
            self.assertIsNotNone(triggers)
            self.assertIn("pull_request", str(triggers))
            self.assertIn("jobs", parsed)

        self.assertIn("auto-reviewed-pass", content)
        self.assertIn("needs-human-approval", content)
        lowered = content.lower()
        self.assertNotIn("gh pr merge", lowered)
        self.assertNotIn("/merge", lowered)


if __name__ == "__main__":
    unittest.main()
