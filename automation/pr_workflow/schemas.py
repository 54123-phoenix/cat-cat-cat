"""JSON Schemas and typed dataclasses for Codex Inspector & Antigravity Reviewer outputs."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any, Mapping

ALLOWED_RISK_LEVELS: tuple[str, ...] = ("low", "medium", "high", "critical")
ALLOWED_VERDICTS: tuple[str, ...] = ("PASS", "BLOCKED")
ALLOWED_RECOMMENDED_ACTIONS: tuple[str, ...] = (
    "mark_passed_await_manual_merge",
    "intercept_needs_human_approval",
)

INSPECTOR_OUTPUT_SCHEMA: dict[str, Any] = {
    "$schema": "http://json-schema.org/draft-07/schema#",
    "title": "InspectorOutput",
    "type": "object",
    "additionalProperties": False,
    "required": [
        "summary",
        "dimension",
        "problem_found",
        "fix_description",
        "risk_self_assessment",
        "verification_commands",
        "confidence",
    ],
    "properties": {
        "summary": {"type": "string"},
        "dimension": {"type": "string"},
        "problem_found": {"type": "string"},
        "fix_description": {"type": "string"},
        "risk_self_assessment": {
            "type": "string",
            "enum": list(ALLOWED_RISK_LEVELS),
        },
        "verification_commands": {
            "type": "array",
            "items": {"type": "string"},
        },
        "confidence": {"type": "number"},
    },
}

MAIN_REVIEW_SCHEMA: dict[str, Any] = {
    "$schema": "http://json-schema.org/draft-07/schema#",
    "title": "MainReviewOutput",
    "type": "object",
    "additionalProperties": False,
    "required": [
        "verdict",
        "risk_level",
        "has_security_or_leak_risk",
        "is_obvious_and_simple",
        "rationale",
        "security_findings",
        "recommended_action",
    ],
    "properties": {
        "verdict": {
            "type": "string",
            "enum": list(ALLOWED_VERDICTS),
        },
        "risk_level": {
            "type": "string",
            "enum": list(ALLOWED_RISK_LEVELS),
        },
        "has_security_or_leak_risk": {"type": "boolean"},
        "is_obvious_and_simple": {"type": "boolean"},
        "rationale": {"type": "string"},
        "security_findings": {
            "type": "array",
            "items": {"type": "string"},
        },
        "recommended_action": {
            "type": "string",
            "enum": list(ALLOWED_RECOMMENDED_ACTIONS),
        },
    },
}


class SchemaValidationError(ValueError):
    """Raised when structured CLI output fails schema or invariant validation."""


def _require_mapping(data: object, name: str) -> Mapping[str, Any]:
    if not isinstance(data, Mapping):
        raise SchemaValidationError(f"{name} must be a JSON object.")
    return data


def _require_str(
    mapping: Mapping[str, Any],
    key: str,
    *,
    non_empty: bool = False,
) -> str:
    if key not in mapping:
        raise SchemaValidationError(f"Missing required field: {key!r}")
    val = mapping[key]
    if not isinstance(val, str):
        raise SchemaValidationError(f"Field {key!r} must be a string.")
    if non_empty and not val.strip():
        raise SchemaValidationError(f"Field {key!r} must be non-empty.")
    return val


def _require_bool(mapping: Mapping[str, Any], key: str) -> bool:
    if key not in mapping:
        raise SchemaValidationError(f"Missing required field: {key!r}")
    val = mapping[key]
    if not isinstance(val, bool):
        raise SchemaValidationError(f"Field {key!r} must be a boolean.")
    return val


def _require_str_list(mapping: Mapping[str, Any], key: str) -> list[str]:
    if key not in mapping:
        raise SchemaValidationError(f"Missing required field: {key!r}")
    val = mapping[key]
    if not isinstance(val, list) or not all(isinstance(x, str) for x in val):
        raise SchemaValidationError(f"Field {key!r} must be a list of strings.")
    return list(val)


@dataclass(frozen=True)
class InspectorOutput:
    """Validated structured response emitted by a Codex specialist inspector."""

    summary: str
    dimension: str
    problem_found: str
    fix_description: str
    risk_self_assessment: str
    verification_commands: tuple[str, ...]
    confidence: float

    @classmethod
    def from_dict(cls, data: object) -> "InspectorOutput":
        mapping = _require_mapping(data, "InspectorOutput")
        required = set(INSPECTOR_OUTPUT_SCHEMA["required"])
        extra = set(mapping.keys()) - required
        if extra:
            raise SchemaValidationError(
                f"Unexpected fields in InspectorOutput: {sorted(extra)}"
            )

        summary = _require_str(mapping, "summary", non_empty=True)
        dimension = _require_str(mapping, "dimension", non_empty=True)
        problem_found = _require_str(mapping, "problem_found", non_empty=True)
        fix_description = _require_str(mapping, "fix_description", non_empty=True)
        risk = _require_str(mapping, "risk_self_assessment", non_empty=True)
        if risk not in ALLOWED_RISK_LEVELS:
            raise SchemaValidationError(
                f"Invalid risk_self_assessment {risk!r}; expected one of {ALLOWED_RISK_LEVELS}."
            )
        verification_commands = tuple(_require_str_list(mapping, "verification_commands"))

        if "confidence" not in mapping:
            raise SchemaValidationError("Missing required field: 'confidence'")
        raw_conf = mapping["confidence"]
        if isinstance(raw_conf, bool) or not isinstance(raw_conf, (int, float)):
            raise SchemaValidationError("Field 'confidence' must be a number.")
        confidence = float(raw_conf)
        if not (0.0 <= confidence <= 1.0):
            raise SchemaValidationError(
                f"Field 'confidence' must be in [0.0, 1.0], got {confidence}."
            )

        return cls(
            summary=summary,
            dimension=dimension,
            problem_found=problem_found,
            fix_description=fix_description,
            risk_self_assessment=risk,
            verification_commands=verification_commands,
            confidence=confidence,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "summary": self.summary,
            "dimension": self.dimension,
            "problem_found": self.problem_found,
            "fix_description": self.fix_description,
            "risk_self_assessment": self.risk_self_assessment,
            "verification_commands": list(self.verification_commands),
            "confidence": self.confidence,
        }


@dataclass(frozen=True)
class MainReviewOutput:
    """Validated structured response emitted by the Antigravity Main Reviewer."""

    verdict: str
    risk_level: str
    has_security_or_leak_risk: bool
    is_obvious_and_simple: bool
    rationale: str
    security_findings: tuple[str, ...]
    recommended_action: str

    @classmethod
    def from_dict(cls, data: object) -> "MainReviewOutput":
        mapping = _require_mapping(data, "MainReviewOutput")
        required = set(MAIN_REVIEW_SCHEMA["required"])
        extra = set(mapping.keys()) - required
        if extra:
            raise SchemaValidationError(
                f"Unexpected fields in MainReviewOutput: {sorted(extra)}"
            )

        verdict = _require_str(mapping, "verdict", non_empty=True)
        if verdict not in ALLOWED_VERDICTS:
            raise SchemaValidationError(
                f"Invalid verdict {verdict!r}; expected one of {ALLOWED_VERDICTS}."
            )

        risk_level = _require_str(mapping, "risk_level", non_empty=True)
        if risk_level not in ALLOWED_RISK_LEVELS:
            raise SchemaValidationError(
                f"Invalid risk_level {risk_level!r}; expected one of {ALLOWED_RISK_LEVELS}."
            )

        has_sec = _require_bool(mapping, "has_security_or_leak_risk")
        is_simple = _require_bool(mapping, "is_obvious_and_simple")
        rationale = _require_str(mapping, "rationale", non_empty=True)
        security_findings = tuple(_require_str_list(mapping, "security_findings"))
        recommended_action = _require_str(mapping, "recommended_action", non_empty=True)
        if recommended_action not in ALLOWED_RECOMMENDED_ACTIONS:
            raise SchemaValidationError(
                f"Invalid recommended_action {recommended_action!r}; "
                f"expected one of {ALLOWED_RECOMMENDED_ACTIONS}."
            )

        return cls(
            verdict=verdict,
            risk_level=risk_level,
            has_security_or_leak_risk=has_sec,
            is_obvious_and_simple=is_simple,
            rationale=rationale,
            security_findings=security_findings,
            recommended_action=recommended_action,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "verdict": self.verdict,
            "risk_level": self.risk_level,
            "has_security_or_leak_risk": self.has_security_or_leak_risk,
            "is_obvious_and_simple": self.is_obvious_and_simple,
            "rationale": self.rationale,
            "security_findings": list(self.security_findings),
            "recommended_action": self.recommended_action,
        }


def write_schema_file(schema: dict[str, Any], path: Path) -> Path:
    """Write a JSON Schema dict to `path`, creating parent directories if needed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(schema, indent=2) + "\n", encoding="utf-8")
    return path
