"""Unit tests for M2 workflow foundation modules."""

from __future__ import annotations

import ast
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

from automation.pr_workflow import (
    ALLOWED_CODEX_EFFORTS,
    DEFAULT_ANTIGRAVITY_EFFORT,
    DEFAULT_ANTIGRAVITY_MODEL,
    DEFAULT_CODEX_MODEL,
    DEFAULT_REPO,
    INSPECTOR_OUTPUT_SCHEMA,
    LABEL_AUTOMATED,
    LABEL_BLOCKED,
    LABEL_PASS,
    MAIN_REVIEW_SCHEMA,
    STATUS_CONTEXT,
    WORKTREE_ROOT_REL,
    InspectorOutput,
    MainReviewOutput,
    SchemaValidationError,
    apply_pr_labels,
    build_antigravity_command,
    build_codex_command,
    close_pr,
    create_pr,
    ensure_labels,
    get_gh_auth_scopes,
    get_pr,
    get_pr_diff,
    has_workflow_scope,
    parse_antigravity_json,
    parse_codex_jsonl,
    parse_semver,
    post_pr_review_comment,
    redact_text,
    resolve_antigravity_bin,
    resolve_codex_bin,
    resolve_gh_bin,
    run_antigravity_reviewer,
    run_codex_inspector,
    scan_diff_added_lines,
    scan_secrets,
    set_commit_status,
    write_schema_file,
)


def _completed(
    args: list[str] | tuple[str, ...],
    *,
    returncode: int = 0,
    stdout: str = "",
    stderr: str = "",
) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(
        args=list(args),
        returncode=returncode,
        stdout=stdout,
        stderr=stderr,
    )


class TestConfig(unittest.TestCase):
    def test_required_constants(self) -> None:
        self.assertEqual(DEFAULT_REPO, "54123-phoenix/cat-cat-cat")
        self.assertEqual(DEFAULT_CODEX_MODEL, "gpt-6.2-astra")
        self.assertEqual(ALLOWED_CODEX_EFFORTS, ("high", "xhigh"))
        self.assertEqual(DEFAULT_ANTIGRAVITY_MODEL, "gemini-4-neon-high")
        self.assertEqual(DEFAULT_ANTIGRAVITY_EFFORT, "high")
        self.assertEqual(LABEL_PASS, "auto-reviewed-pass")
        self.assertEqual(LABEL_BLOCKED, "needs-human-approval")
        self.assertEqual(LABEL_AUTOMATED, "automated-inspection")
        self.assertEqual(STATUS_CONTEXT, "main-reviewer/antigravity")
        self.assertEqual(WORKTREE_ROOT_REL, "artifacts/pr_workflow/worktrees")

    def test_parse_semver(self) -> None:
        self.assertEqual(parse_semver("codex-cli 0.144.4"), (0, 144, 4))
        self.assertEqual(parse_semver("codex-cli 0.174.0-alpha.17"), (0, 174, 0))
        self.assertEqual(parse_semver("1.5.25"), (1, 5, 25))
        self.assertIsNone(parse_semver("unknown"))

    def test_resolve_codex_bin_rejects_0144_and_accepts_appx_0174(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old_codex = root / "old" / "codex.exe"
            old_codex.parent.mkdir(parents=True)
            old_codex.write_text("stub", encoding="utf-8")

            appx_root = root / "OpenAI.Codex_Appx"
            new_codex = appx_root / "app" / "resources" / "codex.exe"
            new_codex.parent.mkdir(parents=True)
            new_codex.write_text("stub", encoding="utf-8")

            missing_cfg = root / "missing_config.toml"

            def fake_runner(cmd: list[str]) -> subprocess.CompletedProcess[str]:
                if cmd[0] == "powershell":
                    return _completed(cmd, stdout=str(appx_root) + "\n")
                if cmd[0] == str(old_codex):
                    return _completed(cmd, stdout="codex-cli 0.144.4\n")
                if cmd[0] == str(new_codex):
                    return _completed(cmd, stdout="codex-cli 0.174.0-alpha.17\n")
                return _completed(cmd, returncode=1)

            with mock.patch.dict(os.environ, {"CODEX_BIN": str(old_codex)}, clear=False):
                resolved = resolve_codex_bin(
                    runner=fake_runner,
                    which_fn=lambda name: str(old_codex) if "codex" in name else None,
                    config_path=missing_cfg,
                )
            self.assertEqual(resolved, str(new_codex))

    def test_resolve_codex_bin_uses_config_toml_when_appx_unavailable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old_codex = root / "old_codex.exe"
            old_codex.write_text("stub", encoding="utf-8")
            good_codex = root / "good_codex.exe"
            good_codex.write_text("stub", encoding="utf-8")

            cfg_file = root / "config.toml"
            cfg_file.write_text(
                f"[env]\nCODEX_CLI_PATH = '{good_codex.as_posix()}'\n",
                encoding="utf-8",
            )

            def fake_runner(cmd: list[str]) -> subprocess.CompletedProcess[str]:
                if cmd[0] == "powershell":
                    return _completed(cmd, returncode=1, stderr="not found")
                if cmd[0] == str(old_codex):
                    return _completed(cmd, stdout="codex-cli 0.144.4\n")
                if cmd[0] == str(good_codex):
                    return _completed(cmd, stdout="codex-cli 0.174.0-alpha.17\n")
                return _completed(cmd, returncode=1)

            with mock.patch.dict(os.environ, {"CODEX_BIN": ""}, clear=False):
                resolved = resolve_codex_bin(
                    runner=fake_runner,
                    which_fn=lambda _name: str(old_codex),
                    config_path=cfg_file,
                )
            self.assertEqual(Path(resolved), good_codex)

    def test_resolve_codex_bin_raises_if_only_0144_present(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old_codex = root / "codex.exe"
            old_codex.write_text("stub", encoding="utf-8")
            missing_cfg = root / "no_config.toml"

            def fake_runner(cmd: list[str]) -> subprocess.CompletedProcess[str]:
                if cmd[0] == "powershell":
                    return _completed(cmd, returncode=1)
                return _completed(cmd, stdout="codex-cli 0.144.4\n")

            with mock.patch.dict(os.environ, {"CODEX_BIN": ""}, clear=False):
                with self.assertRaises(RuntimeError) as ctx:
                    resolve_codex_bin(
                        runner=fake_runner,
                        which_fn=lambda _name: str(old_codex),
                        config_path=missing_cfg,
                    )
            self.assertIn("0.174.0", str(ctx.exception))

    def test_resolve_antigravity_and_gh_env_overrides(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            agy = root / "agy.EXE"
            agy.write_text("stub", encoding="utf-8")
            gh = root / "gh.exe"
            gh.write_text("stub", encoding="utf-8")

            with mock.patch.dict(
                os.environ,
                {"ANTIGRAVITY_BIN": str(agy), "GH_BIN": str(gh)},
                clear=False,
            ):
                self.assertEqual(resolve_antigravity_bin(), str(agy))
                self.assertEqual(resolve_gh_bin(), str(gh))


class TestSchemas(unittest.TestCase):
    def test_json_schemas_are_strict_draft07(self) -> None:
        for schema in (INSPECTOR_OUTPUT_SCHEMA, MAIN_REVIEW_SCHEMA):
            self.assertEqual(schema["$schema"], "http://json-schema.org/draft-07/schema#")
            self.assertEqual(schema["type"], "object")
            self.assertFalse(schema["additionalProperties"])
            self.assertEqual(set(schema["required"]), set(schema["properties"].keys()))

    def test_inspector_output_validation(self) -> None:
        valid = {
            "summary": "Remove unused helper in api.ts",
            "dimension": "code_quality",
            "problem_found": "Unused duplicate helper function",
            "fix_description": "Removed unused duplicate helper",
            "risk_self_assessment": "low",
            "verification_commands": ["npm run typecheck"],
            "confidence": 0.92,
        }
        parsed = InspectorOutput.from_dict(valid)
        self.assertEqual(parsed.to_dict(), valid)

        bad_extra = {**valid, "extra": 1}
        with self.assertRaises(SchemaValidationError):
            InspectorOutput.from_dict(bad_extra)

        bad_conf = {**valid, "confidence": 1.5}
        with self.assertRaises(SchemaValidationError):
            InspectorOutput.from_dict(bad_conf)

        bad_bool_conf = {**valid, "confidence": True}
        with self.assertRaises(SchemaValidationError):
            InspectorOutput.from_dict(bad_bool_conf)

    def test_main_review_output_validation(self) -> None:
        valid = {
            "verdict": "PASS",
            "risk_level": "low",
            "has_security_or_leak_risk": False,
            "is_obvious_and_simple": True,
            "rationale": "Simple cleanup with zero security impact.",
            "security_findings": [],
            "recommended_action": "mark_passed_await_manual_merge",
        }
        parsed = MainReviewOutput.from_dict(valid)
        self.assertEqual(parsed.to_dict(), valid)

        bad_verdict = {**valid, "verdict": "APPROVE"}
        with self.assertRaises(SchemaValidationError):
            MainReviewOutput.from_dict(bad_verdict)

    def test_write_schema_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "nested" / "schema.json"
            write_schema_file(MAIN_REVIEW_SCHEMA, out)
            loaded = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(loaded["title"], "MainReviewOutput")


class TestRedact(unittest.TestCase):
    def test_redacts_all_secret_patterns_and_ignores_redacted_markers(self) -> None:
        sample = "\n".join(
            [
                "gho_exampletoken1234567890",
                "ghp_exampletoken1234567890",
                "github_pat_example1234567890",
                "ghs_exampletoken1234567890",
                "sk-proj-1234567890abcdef123456",
                "Authorization: Bearer abcDEF123._~+/=",
                "jwt=eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcDEF1234567890",
                "-----BEGIN RSA PRIVATE KEY-----",
                "JWT_SECRET=super_secret_value_123",
                "ADMIN_PASSWORD=admin_pass_value",
                "DEMO_PASSWORD=demo_pass_value",
                "AGENT_API_KEY=agent_key_value",
                "WECHAT_SECRET=wx_secret_value",
                "DATABASE_URL=postgresql://user:pass@localhost:5432/cat",
                "REDIS_URL=redis://:redispass@localhost:6379/0",
                'API_KEY="my_quoted_api_key"',
            ]
        )
        matches = scan_secrets(sample)
        rules_hit = {m.rule_name for m in matches}
        self.assertEqual(
            rules_hit,
            {
                "GITHUB_TOKEN",
                "LLM_API_KEY",
                "BEARER_TOKEN",
                "JWT_TOKEN",
                "PRIVATE_KEY",
                "SENSITIVE_ENV_ASSIGNMENT",
            },
        )

        redacted = redact_text(sample)
        self.assertNotIn("exampletoken1234567890", redacted)
        self.assertNotIn("super_secret_value_123", redacted)
        self.assertNotIn("postgresql://user:pass", redacted)
        self.assertIn("[REDACTED:GITHUB_TOKEN]", redacted)
        self.assertIn("[REDACTED:LLM_API_KEY]", redacted)
        self.assertIn("[REDACTED:BEARER_TOKEN]", redacted)
        self.assertIn("[REDACTED:JWT_TOKEN]", redacted)
        self.assertIn("[REDACTED:PRIVATE_KEY]", redacted)
        self.assertIn("[REDACTED:SENSITIVE_ENV_ASSIGNMENT]", redacted)

        # Scanning already-redacted text must produce zero matches.
        self.assertEqual(scan_secrets(redacted), [])

    def test_benign_env_and_code_expressions_do_not_false_positive(self) -> None:
        benign = "\n".join(
            [
                "JWT_SECRET=",
                'ADMIN_PASSWORD=""',
                "TOKEN=${GITHUB_TOKEN}",
                "API_KEY=<your-api-key>",
                "password = payload.password",
                'token = os.getenv("TOKEN")',
                "secret = None",
            ]
        )
        self.assertEqual(scan_secrets(benign), [])

    def test_scan_diff_added_lines_only_checks_additions(self) -> None:
        diff = "\n".join(
            [
                "diff --git a/.env.example b/.env.example",
                "--- a/.env.example",
                "+++ b/.env.example",
                "@@ -1,3 +1,3 @@",
                "-JWT_SECRET=old_leaked_secret_value",
                " ADMIN_PASSWORD=",
                "+JWT_SECRET=new_leaked_secret_value",
                "+SAFE_FLAG=true",
            ]
        )
        matches = scan_diff_added_lines(diff)
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0].rule_name, "SENSITIVE_ENV_ASSIGNMENT")
        self.assertEqual(matches[0].line_number, 7)
        self.assertNotIn("new_leaked_secret_value", matches[0].redacted_snippet)

    def test_uri_with_parentheses_and_multiline_pem_and_equality_operators(self) -> None:
        uri_line = "DATABASE_URL=postgres://admin:my(pass)word@db.internal:5432/catdb"
        self.assertIn("[REDACTED:SENSITIVE_ENV_ASSIGNMENT]", redact_text(uri_line))
        self.assertNotIn("my(pass)word", redact_text(uri_line))
        self.assertEqual(len(scan_secrets(uri_line)), 1)

        pem = (
            "-----BEGIN RSA PRIVATE KEY-----\n"
            "MIIEowIBAAKCAQEA0Z3VS5JJcds3xfn\n"
            "-----END RSA PRIVATE KEY-----"
        )
        redacted_pem = redact_text(pem)
        self.assertEqual(redacted_pem, "[REDACTED:PRIVATE_KEY]")
        self.assertEqual(scan_secrets(redacted_pem), [])

        for expr in (
            'if token == "all":',
            "if (secret === expected) {",
            "if password != other:",
            "const map = { api_key => value };",
        ):
            self.assertEqual(scan_secrets(expr), [])
            self.assertEqual(redact_text(expr), expr)


class TestCliAdapters(unittest.TestCase):
    def test_build_codex_command_workspace_write_and_read_only(self) -> None:
        cmd_write = build_codex_command(
            codex_bin=r"C:\codex\codex.exe",
            worktree_dir=r"e:\ai_test\cat\artifacts\wt",
            schema_path=r"C:\tmp\schema.json",
            effort="xhigh",
            sandbox="workspace-write",
        )
        self.assertIn("--ignore-user-config", cmd_write)
        self.assertNotIn("--trust", cmd_write)
        self.assertIn('model_reasoning_effort="xhigh"', cmd_write)
        self.assertIn('approval_policy="never"', cmd_write)
        self.assertIn('windows.sandbox="elevated"', cmd_write)
        self.assertIn("--ephemeral", cmd_write)
        self.assertEqual(cmd_write[-3:], ["--output-schema", r"C:\tmp\schema.json", "--json", "-"][-3:])
        self.assertEqual(cmd_write[-1], "-")

        cmd_ro = build_codex_command(
            codex_bin="codex",
            worktree_dir=".",
            schema_path="schema.json",
            effort="high",
            sandbox="read-only",
        )
        self.assertNotIn('windows.sandbox="elevated"', cmd_ro)

        with self.assertRaises(ValueError):
            build_codex_command(
                codex_bin="codex",
                worktree_dir=".",
                schema_path="schema.json",
                effort="medium",
            )

    def test_run_codex_inspector_parses_jsonl_and_redacts_stderr(self) -> None:
        payload = {
            "summary": "Fix missing aria-label on button",
            "dimension": "perf_a11y_eng",
            "problem_found": "Icon button lacks aria-label",
            "fix_description": "Added descriptive aria-label",
            "risk_self_assessment": "low",
            "verification_commands": ["npm run typecheck"],
            "confidence": 0.95,
        }
        jsonl = "\n".join(
            [
                json.dumps({"type": "thread.started", "thread_id": "t1"}),
                json.dumps(
                    {
                        "type": "item.completed",
                        "item": {
                            "id": "i1",
                            "type": "agent_message",
                            "text": json.dumps(payload),
                        },
                    }
                ),
                json.dumps({"type": "turn.completed", "usage": {"input_tokens": 100}}),
            ]
        )
        captured: dict[str, object] = {}

        def fake_runner(cmd, *, input_text=None, cwd=None, timeout=600):
            captured["cmd"] = cmd
            captured["input_text"] = input_text
            captured["cwd"] = cwd
            return _completed(
                cmd,
                stdout=jsonl,
                stderr="debug JWT_SECRET=leak_in_stderr",
            )

        with tempfile.TemporaryDirectory() as tmp:
            res = run_codex_inspector(
                prompt="Inspect code quality",
                worktree_dir=tmp,
                codex_bin="codex.exe",
                runner=fake_runner,
            )

        self.assertEqual(res.returncode, 0)
        self.assertIsNone(res.error)
        self.assertIsNotNone(res.output)
        assert res.output is not None
        self.assertEqual(res.output.dimension, "perf_a11y_eng")
        self.assertEqual(res.usage, {"input_tokens": 100})
        self.assertNotIn("leak_in_stderr", res.stderr)
        self.assertIn("[REDACTED:SENSITIVE_ENV_ASSIGNMENT]", res.stderr)
        self.assertEqual(captured["input_text"], "Inspect code quality")

    def test_build_antigravity_command_attaches_prompt_with_equals(self) -> None:
        cmd = build_antigravity_command(
            agy_bin=r"D:\Tools\agy\bin\agy.EXE",
            prompt="Review PR #5",
            schema_path=r"C:\tmp\review.json",
            add_dirs=[r"e:\ai_test\cat"],
        )
        self.assertNotIn("-p", cmd)
        self.assertIn("-p=Review PR #5", cmd)
        self.assertIn("--disable-slash-commands", cmd)
        self.assertIn("--mode", cmd)
        self.assertIn("plan", cmd)
        self.assertIn("--sandbox", cmd)
        self.assertIn("--add-dir", cmd)

    def test_parse_antigravity_json_prefers_structured_output_and_fallback_raw_decode(
        self,
    ) -> None:
        review_dict = {
            "verdict": "PASS",
            "risk_level": "low",
            "has_security_or_leak_risk": False,
            "is_obvious_and_simple": True,
            "rationale": "Small formatting fix.",
            "security_findings": [],
            "recommended_action": "mark_passed_await_manual_merge",
        }
        blocked_dict = {
            **review_dict,
            "verdict": "BLOCKED",
            "risk_level": "high",
            "has_security_or_leak_risk": True,
            "is_obvious_and_simple": False,
            "security_findings": ["Touches auth.py"],
            "recommended_action": "intercept_needs_human_approval",
        }

        # Case 1: structured_output takes precedence over duplicated/different response text
        outer_pref = json.dumps(
            {
                "conversation_id": "conv-1",
                "status": "SUCCESS",
                "response": json.dumps(blocked_dict) + "\n" + json.dumps(blocked_dict),
                "structured_output": review_dict,
                "usage": {"total_tokens": 50},
            }
        )
        parsed, conv_id, status, _, usage, err = parse_antigravity_json(outer_pref)
        self.assertIsNone(err)
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed.verdict, "PASS")
        self.assertEqual(conv_id, "conv-1")
        self.assertEqual(status, "SUCCESS")
        self.assertEqual(usage, {"total_tokens": 50})

        # Case 2: structured_output absent -> fallback to raw_decode on concatenated response
        outer_fallback = json.dumps(
            {
                "conversation_id": "conv-2",
                "status": "SUCCESS",
                "response": json.dumps(blocked_dict) + "\n" + json.dumps(blocked_dict) + "\n",
            }
        )
        parsed2, _, _, _, _, err2 = parse_antigravity_json(outer_fallback)
        self.assertIsNone(err2)
        self.assertIsNotNone(parsed2)
        assert parsed2 is not None
        self.assertEqual(parsed2.verdict, "BLOCKED")
        self.assertEqual(parsed2.security_findings, ("Touches auth.py",))

    def test_run_antigravity_reviewer_writes_redacted_bundle_when_prompt_large(
        self,
    ) -> None:
        review_dict = {
            "verdict": "BLOCKED",
            "risk_level": "high",
            "has_security_or_leak_risk": True,
            "is_obvious_and_simple": False,
            "rationale": "Contains secret pattern.",
            "security_findings": ["Detected secret"],
            "recommended_action": "intercept_needs_human_approval",
        }
        outer = json.dumps(
            {
                "conversation_id": "conv-big",
                "status": "SUCCESS",
                "structured_output": review_dict,
            }
        )
        seen_cmd: list[str] = []

        def fake_runner(cmd, *, cwd=None, timeout=300):
            seen_cmd.extend(cmd)
            return _completed(cmd, stdout=outer)

        big_prompt = "ghp_secretvalue1234567890\n" + ("x" * 20000)
        with tempfile.TemporaryDirectory() as tmp:
            bundle_dir = Path(tmp) / "bundles"
            res = run_antigravity_reviewer(
                prompt=big_prompt,
                repo_root=tmp,
                bundle_dir=bundle_dir,
                agy_bin="agy.EXE",
                runner=fake_runner,
            )
            self.assertIsNone(res.error)
            self.assertIsNotNone(res.bundle_path)
            assert res.bundle_path is not None
            bundle_content = Path(res.bundle_path).read_text(encoding="utf-8")
            self.assertNotIn("ghp_secretvalue1234567890", bundle_content)
            self.assertIn("[REDACTED:GITHUB_TOKEN]", bundle_content)
            p_args = [arg for arg in seen_cmd if arg.startswith("-p=")]
            self.assertEqual(len(p_args), 1)
            self.assertLess(len(p_args[0]), 500)
            self.assertIn(str(bundle_dir), seen_cmd)

    def test_cli_adapters_catch_timeout_and_oserror(self) -> None:
        def timeout_runner(cmd, **_kwargs):
            raise subprocess.TimeoutExpired(
                cmd=cmd,
                timeout=10,
                stderr=b"stderr JWT_SECRET=leak_on_timeout",
            )

        def oserror_runner(_cmd, **_kwargs):
            raise OSError("binary launch failure ghp_secret1234567890")

        with tempfile.TemporaryDirectory() as tmp:
            codex_timeout = run_codex_inspector(
                prompt="Inspect",
                worktree_dir=tmp,
                codex_bin="codex.exe",
                timeout=10,
                runner=timeout_runner,
            )
            self.assertEqual(codex_timeout.returncode, -1)
            self.assertIsNone(codex_timeout.output)
            self.assertIn("timed out", codex_timeout.error or "")
            self.assertNotIn("leak_on_timeout", codex_timeout.stderr)
            self.assertIn("[REDACTED:SENSITIVE_ENV_ASSIGNMENT]", codex_timeout.stderr)

            codex_oserr = run_codex_inspector(
                prompt="Inspect",
                worktree_dir=tmp,
                codex_bin="codex.exe",
                runner=oserror_runner,
            )
            self.assertEqual(codex_oserr.returncode, -1)
            self.assertIsNone(codex_oserr.output)
            self.assertNotIn("ghp_secret1234567890", codex_oserr.error or "")
            self.assertIn("[REDACTED:GITHUB_TOKEN]", codex_oserr.error or "")

            agy_timeout = run_antigravity_reviewer(
                prompt="Review",
                repo_root=tmp,
                agy_bin="agy.EXE",
                timeout=10,
                runner=timeout_runner,
            )
            self.assertEqual(agy_timeout.returncode, -1)
            self.assertIsNone(agy_timeout.output)
            self.assertEqual(agy_timeout.status, "ERROR")
            self.assertIn("timed out", agy_timeout.error or "")
            self.assertNotIn("leak_on_timeout", agy_timeout.stderr)

            agy_oserr = run_antigravity_reviewer(
                prompt="Review",
                repo_root=tmp,
                agy_bin="agy.EXE",
                runner=oserror_runner,
            )
            self.assertEqual(agy_oserr.returncode, -1)
            self.assertIsNone(agy_oserr.output)
            self.assertEqual(agy_oserr.status, "ERROR")
            self.assertNotIn("ghp_secret1234567890", agy_oserr.error or "")
            self.assertIn("[REDACTED:GITHUB_TOKEN]", agy_oserr.error or "")


class TestGitHubOps(unittest.TestCase):
    def test_auth_scopes_and_workflow_scope_detection(self) -> None:
        def fake_runner(cmd, **_kwargs):
            return _completed(
                cmd,
                stdout="github.com\n  - Token scopes: 'gist', 'read:org', 'repo'\n",
            )

        scopes = get_gh_auth_scopes(gh_bin="gh", runner=fake_runner)
        self.assertEqual(scopes, {"gist", "read:org", "repo"})
        self.assertFalse(has_workflow_scope(gh_bin="gh", runner=fake_runner))

        def fake_runner_wf(cmd, **_kwargs):
            return _completed(cmd, stdout="  - Token scopes: 'repo', 'workflow'\n")

        self.assertTrue(has_workflow_scope(gh_bin="gh", runner=fake_runner_wf))

    def test_ensure_labels_create_pr_redaction_and_status(self) -> None:
        calls: list[tuple[list[str], str | None]] = []

        def fake_runner(cmd, *, input_text=None, **_kwargs):
            calls.append((list(cmd), input_text))
            if cmd[1:3] == ["pr", "create"]:
                return _completed(
                    cmd,
                    stdout="https://github.com/54123-phoenix/cat-cat-cat/pull/42\n",
                )
            if cmd[1:3] == ["pr", "view"]:
                return _completed(
                    cmd,
                    stdout=json.dumps(
                        {
                            "number": 42,
                            "url": "https://github.com/54123-phoenix/cat-cat-cat/pull/42",
                            "title": "Fix bug",
                            "body": "ok",
                            "state": "OPEN",
                            "closed": False,
                            "mergedAt": None,
                            "mergeStateStatus": "CLEAN",
                            "headRefName": "inspect/code-quality-1",
                            "headRefOid": "abc123",
                            "baseRefName": "main",
                            "labels": [],
                        }
                    ),
                )
            if cmd[1:3] == ["pr", "diff"]:
                return _completed(cmd, stdout="diff --git a/x b/x\n")
            if cmd[1:3] == ["pr", "review"]:
                return _completed(cmd, returncode=1, stderr="review failed")
            if cmd[1] == "api":
                return _completed(cmd, stdout=json.dumps({"state": "success"}))
            return _completed(cmd)

        ensure_labels(repo=DEFAULT_REPO, gh_bin="gh", runner=fake_runner)
        label_calls = [c for c, _ in calls if c[1:3] == ["label", "create"]]
        self.assertEqual(len(label_calls), 3)

        pr = create_pr(
            repo=DEFAULT_REPO,
            head="inspect/code-quality-1",
            base="main",
            title="Fix with ghp_secret1234567890",
            body="Body JWT_SECRET=topsecretvalue",
            labels=[LABEL_AUTOMATED],
            gh_bin="gh",
            runner=fake_runner,
        )
        self.assertEqual(pr["number"], 42)
        self.assertFalse(pr["merged"])

        create_cmd, create_stdin = next(
            (c, inp) for c, inp in calls if c[1:3] == ["pr", "create"]
        )
        self.assertIn("[REDACTED:GITHUB_TOKEN]", " ".join(create_cmd))
        self.assertNotIn("ghp_secret1234567890", " ".join(create_cmd))
        assert create_stdin is not None
        self.assertIn("[REDACTED:SENSITIVE_ENV_ASSIGNMENT]", create_stdin)
        self.assertNotIn("topsecretvalue", create_stdin)

        self.assertIn("diff --git", get_pr_diff(repo=DEFAULT_REPO, pr_number=42, gh_bin="gh", runner=fake_runner))
        apply_pr_labels(
            repo=DEFAULT_REPO,
            pr_number=42,
            add_labels=[LABEL_PASS],
            remove_labels=[LABEL_BLOCKED],
            gh_bin="gh",
            runner=fake_runner,
        )

        # Fallback from `gh pr review --comment` to `gh pr comment`
        post_pr_review_comment(
            repo=DEFAULT_REPO,
            pr_number=42,
            body="PASS Bearer secretBearerToken123",
            gh_bin="gh",
            runner=fake_runner,
        )
        comment_calls = [(c, inp) for c, inp in calls if c[1:3] == ["pr", "comment"]]
        self.assertEqual(len(comment_calls), 1)
        self.assertIn("[REDACTED:BEARER_TOKEN]", comment_calls[0][1] or "")

        status_resp = set_commit_status(
            repo=DEFAULT_REPO,
            sha="abc123",
            state="success",
            description="x" * 200,
            gh_bin="gh",
            runner=fake_runner,
        )
        self.assertEqual(status_resp["state"], "success")
        api_call = next(c for c, _ in calls if c[1] == "api")
        desc_arg = next(a for a in api_call if a.startswith("description="))
        self.assertLessEqual(len(desc_arg) - len("description="), 140)

        fetched = get_pr(repo=DEFAULT_REPO, pr_number=42, gh_bin="gh", runner=fake_runner)
        self.assertEqual(fetched["headRefOid"], "abc123")
        close_pr(repo=DEFAULT_REPO, pr_number=42, comment="cleanup", delete_branch=True, gh_bin="gh", runner=fake_runner)

    def test_static_no_merge_invariant(self) -> None:
        """Ensure zero PR merge logic exists anywhere in automation/pr_workflow/."""
        pkg_dir = Path(__file__).resolve().parent.parent
        for py_file in pkg_dir.rglob("*.py"):
            if "tests" in py_file.parts:
                continue
            source = py_file.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.FunctionDef):
                    self.assertNotIn(
                        "merge",
                        node.name.lower(),
                        f"Forbidden merge function {node.name} in {py_file}",
                    )
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    val = node.value.lower()
                    self.assertNotIn("/merge", val, f"Forbidden /merge string in {py_file}")
                    self.assertNotIn("pr merge", val, f"Forbidden pr merge string in {py_file}")
                    self.assertNotEqual(val, "merge", f"Forbidden 'merge' literal in {py_file}")


if __name__ == "__main__":
    unittest.main()
