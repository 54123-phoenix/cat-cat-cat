"""Declarative 7-dimension specialist inspector roles and scope enforcement."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import PurePosixPath
from typing import Iterable

from .config import ALLOWED_CODEX_EFFORTS, DEFAULT_CODEX_MODEL
from .schemas import INSPECTOR_OUTPUT_SCHEMA


@dataclass(frozen=True)
class InspectorRole:
    """Definition of a single specialist inspection role (R2 + R4)."""

    role_id: str
    dimension_zh: str
    dimension_en: str
    model: str
    effort: str
    branch_prefix: str
    allowed_path_prefixes: tuple[str, ...]
    focus_summary: str
    workflow_optional_prefix: str | None = None

    def __post_init__(self) -> None:
        if self.effort not in ALLOWED_CODEX_EFFORTS:
            raise ValueError(
                f"Role {self.role_id!r} has invalid effort {self.effort!r}; "
                f"expected one of {ALLOWED_CODEX_EFFORTS}."
            )

    def effective_allowed_prefixes(
        self, *, has_workflow_scope: bool = False
    ) -> tuple[str, ...]:
        if has_workflow_scope and self.workflow_optional_prefix:
            return (*self.allowed_path_prefixes, self.workflow_optional_prefix)
        return self.allowed_path_prefixes

    def to_dict(self, *, has_workflow_scope: bool = False) -> dict[str, object]:
        return {
            "role_id": self.role_id,
            "dimension_zh": self.dimension_zh,
            "dimension_en": self.dimension_en,
            "model": self.model,
            "effort": self.effort,
            "branch_prefix": self.branch_prefix,
            "allowed_path_prefixes": list(
                self.effective_allowed_prefixes(has_workflow_scope=has_workflow_scope)
            ),
            "focus_summary": self.focus_summary,
        }


ROLES: tuple[InspectorRole, ...] = (
    InspectorRole(
        role_id="code_quality",
        dimension_zh="代码质量与结构重构",
        dimension_en="Code Quality & Structural Refactoring",
        model=DEFAULT_CODEX_MODEL,
        effort="high",
        branch_prefix="inspect/code-quality",
        allowed_path_prefixes=(
            "cat-backend/app/",
            "cat-frontend/src/",
            "cat-miniprogram/src/",
        ),
        focus_summary=(
            "Identify and cleanly fix one concrete code-quality, duplication, "
            "type-safety, dead-code, or maintainability defect."
        ),
    ),
    InspectorRole(
        role_id="security_audit",
        dimension_zh="安全性与数据泄露审计",
        dimension_en="Security & Data-Leak Audit",
        model=DEFAULT_CODEX_MODEL,
        effort="xhigh",
        branch_prefix="inspect/security-audit",
        allowed_path_prefixes=(
            "cat-backend/app/",
            "cat-frontend/src/",
            "cat-miniprogram/src/",
            ".env.example",
            "docker-compose.yml",
        ),
        focus_summary=(
            "Audit authentication, RBAC, input/path validation, XSS/injection, "
            "CORS/headers, and secret hygiene; fix one concrete verifiable vulnerability "
            "or defensive gap without exposing any credentials."
        ),
    ),
    InspectorRole(
        role_id="product_ux",
        dimension_zh="功能完善与产品视角",
        dimension_en="Product Completeness & UX Flows",
        model=DEFAULT_CODEX_MODEL,
        effort="high",
        branch_prefix="inspect/product-ux",
        allowed_path_prefixes=(
            "cat-frontend/src/",
            "cat-miniprogram/src/",
            "cat-backend/app/api/",
            "cat-backend/app/schemas.py",
        ),
        focus_summary=(
            "Identify and resolve one concrete user-journey gap, missing loading/empty/error "
            "state, form validation feedback issue, or localization inconsistency."
        ),
    ),
    InspectorRole(
        role_id="frontend_layout",
        dimension_zh="前端优化与按钮分布",
        dimension_en="Frontend Layout & Button Hierarchy",
        model=DEFAULT_CODEX_MODEL,
        effort="high",
        branch_prefix="inspect/frontend-layout",
        allowed_path_prefixes=(
            "cat-frontend/src/",
            "cat-frontend/index.html",
            "cat-miniprogram/src/",
        ),
        focus_summary=(
            "Improve one concrete layout, primary CTA placement, button spacing/hierarchy, "
            "mobile touch-target, or responsive overflow defect."
        ),
    ),
    InspectorRole(
        role_id="backend_db",
        dimension_zh="后端与数据库活动",
        dimension_en="Backend & Database Operations",
        model=DEFAULT_CODEX_MODEL,
        effort="xhigh",
        branch_prefix="inspect/backend-db",
        allowed_path_prefixes=(
            "cat-backend/app/",
            "cat-backend/alembic/",
        ),
        focus_summary=(
            "Identify and fix one concrete backend/database defect such as N+1 queries, "
            "missing index/constraint, transaction boundary, or SQLite/Postgres parity issue."
        ),
    ),
    InspectorRole(
        role_id="test_coverage",
        dimension_zh="测试覆盖与边界用例",
        dimension_en="Test Coverage & Edge Cases",
        model=DEFAULT_CODEX_MODEL,
        effort="high",
        branch_prefix="inspect/test-coverage",
        allowed_path_prefixes=(
            "cat-backend/tests/",
            "cat-frontend/src/__tests__/",
            "cat-miniprogram/tests/",
        ),
        focus_summary=(
            "Analyze production modules for untested error branches or boundary conditions "
            "and add one focused, deterministic unit/integration test file or case."
        ),
    ),
    InspectorRole(
        role_id="perf_a11y_eng",
        dimension_zh="性能、无障碍与工程化",
        dimension_en="Performance, Accessibility & Engineering",
        model=DEFAULT_CODEX_MODEL,
        effort="high",
        branch_prefix="inspect/perf-a11y-eng",
        allowed_path_prefixes=(
            "cat-frontend/",
            "cat-miniprogram/",
            "cat-backend/",
            "scripts/",
            "harness/",
        ),
        workflow_optional_prefix=".github/workflows/",
        focus_summary=(
            "Identify and fix one concrete performance bottleneck, accessibility gap "
            "(ARIA, keyboard navigation, reduced motion), or engineering/script defect."
        ),
    ),
)

ROLES_BY_ID: dict[str, InspectorRole] = {role.role_id: role for role in ROLES}


def list_roles() -> tuple[InspectorRole, ...]:
    """Return all configured specialist inspector roles in canonical order."""
    return ROLES


def get_role(role_id: str) -> InspectorRole:
    """Look up a single inspector role by `role_id`."""
    key = role_id.strip()
    if key not in ROLES_BY_ID:
        valid = ", ".join(ROLES_BY_ID)
        raise ValueError(f"Unknown inspector role {role_id!r}. Valid roles: {valid}")
    return ROLES_BY_ID[key]


def resolve_roles(role_ids: Iterable[str] | None) -> list[InspectorRole]:
    """Resolve an iterable of role IDs (or `None` / `'all'`) into ordered unique roles."""
    if role_ids is None:
        return list(ROLES)

    requested: list[str] = []
    for raw in role_ids:
        for part in raw.split(","):
            token = part.strip()
            if token:
                requested.append(token)

    if not requested or requested == ["all"]:
        return list(ROLES)

    resolved: list[InspectorRole] = []
    seen: set[str] = set()
    for token in requested:
        if token == "all":
            return list(ROLES)
        role = get_role(token)
        if role.role_id not in seen:
            seen.add(role.role_id)
            resolved.append(role)
    return resolved


def normalize_rel_path(rel_path: str) -> str:
    """Normalize a repository-relative path to POSIX format, rejecting traversal."""
    cleaned = (rel_path or "").strip().replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    if not cleaned:
        raise ValueError("Relative path cannot be empty.")
    if cleaned.startswith("/") or (len(cleaned) >= 2 and cleaned[1] == ":"):
        raise ValueError(f"Absolute path is not allowed: {rel_path!r}")
    posix = PurePosixPath(cleaned)
    if ".." in posix.parts:
        raise ValueError(f"Path traversal is not allowed: {rel_path!r}")
    return posix.as_posix()


def is_path_allowed(
    role: InspectorRole,
    rel_path: str,
    *,
    has_workflow_scope: bool = False,
) -> bool:
    """Return True iff `rel_path` falls within `role`'s allowed scope prefixes."""
    try:
        norm = normalize_rel_path(rel_path)
    except ValueError:
        return False

    for prefix in role.effective_allowed_prefixes(has_workflow_scope=has_workflow_scope):
        norm_prefix = prefix.replace("\\", "/")
        if norm_prefix.endswith("/"):
            if norm.startswith(norm_prefix):
                return True
        else:
            if norm == norm_prefix:
                return True
    return False


def build_inspector_prompt(
    role: InspectorRole,
    *,
    dry_run: bool = False,
    has_workflow_scope: bool = False,
) -> str:
    """Construct the scoped, secret-safe prompt passed to `codex exec`."""
    allowed = ", ".join(
        role.effective_allowed_prefixes(has_workflow_scope=has_workflow_scope)
    )
    mode_instructions = (
        "MODE: DRY-RUN READ-ONLY ANALYSIS. Do NOT modify, create, or delete any files. "
        "Inspect the codebase and report the single highest-value verifiable issue you find."
        if dry_run
        else "MODE: SCOPED WORKTREE FIX. Inspect the codebase, select ONE concrete, "
        "verifiable issue in your dimension, implement a minimal clean fix inside your "
        "allowed target paths, and run lightweight local validation."
    )
    schema_json = json.dumps(INSPECTOR_OUTPUT_SCHEMA, indent=2)

    return (
        f"You are the specialist repository inspector for role `{role.role_id}`.\n"
        f"Dimension: {role.dimension_zh} ({role.dimension_en})\n"
        f"Mission: {role.focus_summary}\n"
        f"{mode_instructions}\n\n"
        "STRICT RULES:\n"
        f"1. Allowed target paths ONLY: {allowed}.\n"
        "   Do NOT touch files outside those prefixes.\n"
        "2. Focus on ONE concrete, verifiable issue. Keep edits minimal and well-scoped.\n"
        "3. NEVER read, inspect, print, or copy `.env` files, API keys, JWT secrets, "
        "passwords, or tokens. Do NOT hardcode any credentials.\n"
        "4. NEVER run `git push`, `gh pr create`, or any pull-request creation/closing/"
        "approval/publishing CLI commands. The orchestrator handles Git and GitHub.\n"
        "5. Return ONLY valid JSON matching the InspectorOutput schema below:\n"
        f"{schema_json}\n"
    )
