"""Deterministic regression tests for secret redaction and pre-gate edge cases."""

from __future__ import annotations

import json
import subprocess
import unittest

from automation.pr_workflow import redact, reviewer


def _mock_agy_pass(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
    payload = {
        "conversation_id": "conv-regression",
        "status": "SUCCESS",
        "structured_output": {
            "verdict": "PASS",
            "risk_level": "low",
            "has_security_or_leak_risk": False,
            "is_obvious_and_simple": True,
            "rationale": "Mocked PASS",
            "security_findings": [],
            "recommended_action": "mark_passed_await_manual_merge",
        },
        "response": "",
    }
    return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(payload), stderr="")


class TestRedactionRegressions(unittest.TestCase):
    """Reproducible boundary regressions uncovered during Gate 2 probing."""

    def test_unquoted_env_secret_with_parentheses_must_be_redacted_and_blocked(self) -> None:
        dsn_secret = "postgres://admin:my(pass)word@db.internal:5432/catdb"
        line = f"DATABASE_URL={dsn_secret}"

        redacted = redact.redact_text(line)
        self.assertNotIn("my(pass)word", redacted)
        self.assertIn("[REDACTED:SENSITIVE_ENV_ASSIGNMENT]", redacted)

        diff_text = (
            "diff --git a/cat-backend/app/settings_note.py b/cat-backend/app/settings_note.py\n"
            "--- a/cat-backend/app/settings_note.py\n"
            "+++ b/cat-backend/app/settings_note.py\n"
            "@@ -1,1 +1,2 @@\n"
            f"+{line}\n"
        )
        matches = redact.scan_diff_added_lines(diff_text)
        self.assertTrue(matches, "Expected secret with parentheses in password to be detected")

        decision = reviewer.review_pr(
            pr_context=reviewer.PRContext(
                number=901,
                title="Add DB note",
                body="Configuration update",
                head_ref="inspect/test",
                head_sha="deadbeef",
                base_ref="main",
                diff_text=diff_text,
                changed_files=("cat-backend/app/settings_note.py",),
                additions=1,
                deletions=0,
            ),
            dry_run=True,
            agy_bin="mock-agy",
            agy_runner=_mock_agy_pass,
        )
        self.assertEqual(decision.verdict, "BLOCKED")
        self.assertFalse(decision.passed)
        self.assertNotIn("my(pass)word", decision.comment_body)

    def test_multiline_pem_private_key_body_must_be_redacted(self) -> None:
        key_body_1 = "MIIEowIBAAKCAQEA0Z3VS5JJcds3xfn/ygWyF8PbnGy0AHB7M"
        key_body_2 = "9xQ5Y3z6c7v8b9n0m1a2s3d4f5g6h7j8k9l0q1w2e3r4t5y6u7"
        pem_block = (
            "-----BEGIN " + "RSA PRIVATE KEY-----\n"
            f"{key_body_1}\n"
            f"{key_body_2}\n"
            "-----END " + "RSA PRIVATE KEY-----"
        )

        redacted = redact.redact_text(pem_block)
        self.assertIn("[REDACTED:PRIVATE_KEY]", redacted)
        self.assertNotIn(key_body_1, redacted)
        self.assertNotIn(key_body_2, redacted)
        self.assertNotIn("END RSA PRIVATE KEY", redacted)

    def test_equality_comparisons_must_not_trigger_env_assignment_false_positive(self) -> None:
        for snippet in (
            'if token == "all":',
            "if password == expected:",
            "return secret == other",
            'if (api_key === "none") {',
        ):
            with self.subTest(snippet=snippet):
                self.assertEqual(redact.scan_secrets(snippet), [])
                self.assertEqual(redact.redact_text(snippet), snippet)


if __name__ == "__main__":
    unittest.main()
