"""CLI entrypoint (`python -m automation.pr_workflow`)."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any, Sequence

from .config import DEFAULT_REPO
from .orchestrator import (
    list_roles_payload,
    run_inspect_pipeline,
    run_review_pipeline,
    run_sync_check,
)
from .redact import redact_text


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m automation.pr_workflow",
        description="Multi-role Codex inspection and Antigravity Main Reviewer PR workflow.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # list-roles
    p_roles = subparsers.add_parser(
        "list-roles",
        help="List all 7 specialist inspection roles, models, efforts, and scope prefixes.",
    )
    p_roles.add_argument(
        "--json",
        action="store_true",
        help="Print structured JSON output.",
    )

    # sync-check
    p_sync = subparsers.add_parser(
        "sync-check",
        help="Check local Git sync status, GitHub OAuth scopes, and required CLI binaries.",
    )
    p_sync.add_argument("--repo", default=DEFAULT_REPO, help="Target GitHub repo (owner/name).")
    p_sync.add_argument("--json", action="store_true", help="Print structured JSON output.")

    # inspect
    p_inspect = subparsers.add_parser(
        "inspect",
        help="Run specialist inspector roles in isolated git worktrees.",
    )
    p_inspect.add_argument(
        "--roles",
        nargs="+",
        default=["all"],
        help="Role IDs (space or comma separated) or 'all'.",
    )
    p_inspect.add_argument("--base-ref", default="origin/main", help="Git base ref for worktree.")
    p_inspect.add_argument("--base-branch", default=None, help="Target base branch for PR.")
    p_inspect.add_argument("--repo", default=DEFAULT_REPO, help="Target GitHub repo (owner/name).")
    p_inspect.add_argument(
        "--dry-run",
        action="store_true",
        help="Run Codex in read-only sandbox without committing, pushing, or creating PRs.",
    )
    p_inspect.add_argument(
        "--create-pr",
        action="store_true",
        help="Commit, push branch, and create a GitHub PR (ignored under --dry-run).",
    )
    p_inspect.add_argument(
        "--review",
        action="store_true",
        help="Automatically run Main Reviewer on created PRs (never auto-merges).",
    )
    p_inspect.add_argument("--run-id", default=None, help="Explicit run identifier.")
    p_inspect.add_argument("--json", action="store_true", help="Print structured JSON output.")

    # review
    p_review = subparsers.add_parser(
        "review",
        help="Run Antigravity Main Reviewer + deterministic pre-gate on an existing PR.",
    )
    p_review.add_argument("--pr", required=True, help="Pull Request number to review.")
    p_review.add_argument("--repo", default=DEFAULT_REPO, help="Target GitHub repo (owner/name).")
    p_review.add_argument(
        "--dry-run",
        action="store_true",
        help="Evaluate PR without applying labels, comments, or commit status on GitHub.",
    )
    p_review.add_argument("--run-id", default=None, help="Explicit run identifier.")
    p_review.add_argument("--json", action="store_true", help="Print structured JSON output.")

    return parser


def _print_json(payload: dict[str, Any]) -> None:
    text = json.dumps(payload, indent=2, ensure_ascii=False)
    print(redact_text(text))


def _print_human_roles(payload: dict[str, Any]) -> None:
    print(f"Configured Inspector Roles ({payload['count']}):")
    for r in payload["roles"]:
        prefixes = ", ".join(r["allowed_path_prefixes"])
        print(
            f"- {r['role_id']} | {r['dimension_zh']} | "
            f"model={r['model']} effort={r['effort']} | branch={r['branch_prefix']}"
        )
        print(f"  scope: {prefixes}")


def _print_human_sync(payload: dict[str, Any]) -> None:
    git_info = payload["git"]
    gh_info = payload["github_auth"]
    models = payload["models"]
    print(f"Repo: {payload['repo']} ({payload['repo_root']})")
    print(
        f"Git: branch={git_info['branch']} head={git_info['head']} clean={git_info['clean']}"
    )
    for r in git_info["remotes"]:
        print(f"  remote: {r}")
    print(
        f"GitHub Auth: scopes={gh_info['scopes']} workflow_scope={gh_info['has_workflow_scope']}"
    )
    if gh_info.get("error"):
        print(f"  auth_error: {gh_info['error']}")
    print(
        f"Models: inspector={models['inspector_model']} | "
        f"reviewer={models['reviewer_model']} ({models['reviewer_effort']})"
    )
    for name, info in payload["binaries"].items():
        if info["available"]:
            print(f"  bin[{name}]: {info['path']}")
        else:
            print(f"  bin[{name}]: MISSING ({info.get('error', '')})")


def _print_human_inspect(payload: dict[str, Any]) -> None:
    print(
        f"Inspect Run {payload['run_id']} (dry_run={payload['dry_run']}, "
        f"create_pr={payload['create_pr']}, review={payload['review']})"
    )
    for item in payload["inspectors"]:
        pr_info = f" PR #{item['pr']['number']}" if item.get("pr") else ""
        print(
            f"- {item['role_id']}: status={item['status']} "
            f"files={len(item['changed_files'])}{pr_info}"
        )
        if item.get("error"):
            print(f"  error: {redact_text(str(item['error']))}")
    for rev in payload["reviews"]:
        print(
            f"- Review PR #{rev['pr_number']}: verdict={rev['verdict']} "
            f"label={rev['applied_label']} status={rev['commit_status_state']} "
            f"merged={rev['merged']}"
        )
    print(f"Report: {payload.get('report_path', '')}")


def _print_human_review(payload: dict[str, Any]) -> None:
    rev = payload["review"]
    print(
        f"Review Run {payload['run_id']} | PR #{rev['pr_number']}: "
        f"verdict={rev['verdict']} label={rev['applied_label']} "
        f"commit_status={rev['commit_status_state']} merged={rev['merged']} "
        f"github_applied={rev['github_applied']}"
    )
    if rev["pre_gate"]["reasons"]:
        print("Pre-gate triggers:")
        for reason in rev["pre_gate"]["reasons"]:
            print(f"  - {redact_text(reason)}")
    print(f"Report: {payload.get('report_path', '')}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    try:
        if args.command == "list-roles":
            payload = list_roles_payload()
            if args.json:
                _print_json(payload)
            else:
                _print_human_roles(payload)
            return 0

        if args.command == "sync-check":
            payload = run_sync_check(repo=args.repo)
            if args.json:
                _print_json(payload)
            else:
                _print_human_sync(payload)
            return 0

        if args.command == "inspect":
            payload = run_inspect_pipeline(
                role_ids=args.roles,
                repo=args.repo,
                base_ref=args.base_ref,
                base_branch=args.base_branch,
                dry_run=args.dry_run,
                create_pr=args.create_pr,
                review=args.review,
                run_id=args.run_id,
            )
            if args.json:
                _print_json(payload)
            else:
                _print_human_inspect(payload)
            has_hard_error = any(
                item["status"] in ("error", "codex_failed")
                for item in payload["inspectors"]
            )
            return 1 if has_hard_error else 0

        if args.command == "review":
            payload = run_review_pipeline(
                pr_number=args.pr,
                repo=args.repo,
                dry_run=args.dry_run,
                run_id=args.run_id,
            )
            if args.json:
                _print_json(payload)
            else:
                _print_human_review(payload)
            return 0
    except Exception as exc:  # noqa: BLE001
        print(f"Error: {redact_text(str(exc))}", file=sys.stderr)
        return 1

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
