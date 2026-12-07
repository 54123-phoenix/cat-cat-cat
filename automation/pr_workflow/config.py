"""Configuration and binary resolution for the multi-role PR workflow."""

from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess
import tomllib
from typing import Callable

DEFAULT_REPO = "54123-phoenix/cat-cat-cat"

DEFAULT_CODEX_MODEL = "gpt-6.2-astra"
ALLOWED_CODEX_EFFORTS: tuple[str, ...] = ("high", "xhigh")

DEFAULT_ANTIGRAVITY_MODEL = "gemini-4-neon-high"
DEFAULT_ANTIGRAVITY_EFFORT = "high"

LABEL_PASS = "auto-reviewed-pass"
LABEL_BLOCKED = "needs-human-approval"
LABEL_AUTOMATED = "automated-inspection"

STATUS_CONTEXT = "main-reviewer/antigravity"
WORKTREE_ROOT_REL = "artifacts/pr_workflow/worktrees"

MIN_CODEX_VERSION: tuple[int, int, int] = (0, 174, 0)

_SEMVER_RE = re.compile(r"(\d+)\.(\d+)\.(\d+)")
_CODEX_CLI_PATH_RE = re.compile(
    r"""^\s*CODEX_CLI_PATH\s*=\s*['"]([^'"]+)['"]""",
    re.MULTILINE,
)

CommandRunner = Callable[[list[str]], subprocess.CompletedProcess[str]]


def _default_run(cmd: list[str], timeout: int = 15) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )


def parse_semver(version_text: str) -> tuple[int, int, int] | None:
    """Extract major.minor.patch tuple from CLI version output."""
    match = _SEMVER_RE.search(version_text or "")
    if not match:
        return None
    return (int(match.group(1)), int(match.group(2)), int(match.group(3)))


def get_codex_version(
    binary_path: str | Path,
    runner: CommandRunner | None = None,
) -> tuple[int, int, int] | None:
    """Invoke `<codex> --version` and parse its semantic version."""
    run_fn = runner or _default_run
    try:
        proc = run_fn([str(binary_path), "--version"])
    except (OSError, subprocess.SubprocessError):
        return None
    combined = f"{proc.stdout or ''}\n{proc.stderr or ''}"
    if proc.returncode != 0 and not combined.strip():
        return None
    return parse_semver(combined)


def is_codex_version_supported(
    binary_path: str | Path,
    min_version: tuple[int, int, int] = MIN_CODEX_VERSION,
    runner: CommandRunner | None = None,
) -> bool:
    """Return True iff `binary_path` reports a Codex version >= min_version."""
    version = get_codex_version(binary_path, runner=runner)
    return version is not None and version >= min_version


def _find_key_recursive(data: object, key: str) -> str | None:
    if isinstance(data, dict):
        if key in data and isinstance(data[key], str):
            return data[key]
        for value in data.values():
            found = _find_key_recursive(value, key)
            if found:
                return found
    elif isinstance(data, list):
        for item in data:
            found = _find_key_recursive(item, key)
            if found:
                return found
    return None


def _read_codex_cli_path_from_config(config_path: Path | None = None) -> str | None:
    if config_path is None:
        codex_home = os.environ.get("CODEX_HOME")
        base_dir = Path(codex_home) if codex_home else Path.home() / ".codex"
        config_path = base_dir / "config.toml"

    if not config_path.is_file():
        return None

    try:
        raw = config_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None

    try:
        parsed = tomllib.loads(raw)
        found = _find_key_recursive(parsed, "CODEX_CLI_PATH")
        if found:
            return found
    except tomllib.TOMLDecodeError:
        pass

    match = _CODEX_CLI_PATH_RE.search(raw)
    if match:
        return match.group(1)
    return None


def _query_appx_codex_path(runner: CommandRunner | None = None) -> str | None:
    run_fn = runner or _default_run
    ps_cmd = [
        "powershell",
        "-NoProfile",
        "-Command",
        "(Get-AppxPackage OpenAI.Codex).InstallLocation",
    ]
    try:
        proc = run_fn(ps_cmd)
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    for line in (proc.stdout or "").splitlines():
        location = line.strip()
        if location:
            candidate = Path(location) / "app" / "resources" / "codex.exe"
            return str(candidate)
    return None


def _valid_executable(path_str: str | None) -> str | None:
    if not path_str:
        return None
    candidate = Path(path_str)
    if candidate.is_file():
        return str(candidate)
    return None


def resolve_codex_bin(
    *,
    runner: CommandRunner | None = None,
    which_fn: Callable[[str], str | None] = shutil.which,
    config_path: Path | None = None,
) -> str:
    """Resolve a supported Codex CLI binary (`>= 0.174.0`).

    Resolution order:
    1. `CODEX_BIN` env var (accepted only if file exists and version >= 0.174.0).
    2. PowerShell `(Get-AppxPackage OpenAI.Codex).InstallLocation` + `\\app\\resources\\codex.exe`.
    3. `CODEX_CLI_PATH` in `$CODEX_HOME/config.toml` or `~/.codex/config.toml`.
    4. `shutil.which("codex")` / `shutil.which("codex.exe")` ONLY if version >= 0.174.0.
    """
    candidates: list[str] = []

    env_bin = os.environ.get("CODEX_BIN", "").strip()
    if env_bin:
        candidates.append(env_bin)

    appx_bin = _query_appx_codex_path(runner=runner)
    if appx_bin:
        candidates.append(appx_bin)

    cfg_bin = _read_codex_cli_path_from_config(config_path=config_path)
    if cfg_bin:
        candidates.append(cfg_bin)

    for cmd_name in ("codex", "codex.exe"):
        which_bin = which_fn(cmd_name)
        if which_bin:
            candidates.append(which_bin)

    seen: set[str] = set()
    rejected: list[str] = []
    for raw_candidate in candidates:
        norm = os.path.normcase(os.path.abspath(raw_candidate))
        if norm in seen:
            continue
        seen.add(norm)
        valid_path = _valid_executable(raw_candidate)
        if not valid_path:
            continue
        ver = get_codex_version(valid_path, runner=runner)
        if ver is not None and ver >= MIN_CODEX_VERSION:
            return valid_path
        ver_str = ".".join(map(str, ver)) if ver else "unknown"
        rejected.append(f"{valid_path} (version={ver_str})")

    min_str = ".".join(map(str, MIN_CODEX_VERSION))
    detail = f" Rejected candidates: {', '.join(rejected)}." if rejected else ""
    raise RuntimeError(
        f"Could not locate a Codex CLI binary >= {min_str}.{detail}"
    )


def resolve_antigravity_bin(
    *,
    which_fn: Callable[[str], str | None] = shutil.which,
) -> str:
    """Resolve the Antigravity headless CLI (`agy.EXE`)."""
    env_bin = os.environ.get("ANTIGRAVITY_BIN", "").strip()
    if env_bin:
        valid = _valid_executable(env_bin)
        if valid:
            return valid
        raise RuntimeError(
            f"ANTIGRAVITY_BIN points to a missing file: {env_bin}"
        )

    for cmd_name in ("agy.EXE", "agy"):
        found = which_fn(cmd_name)
        valid = _valid_executable(found)
        if valid:
            return valid

    fallback_paths = [
        Path(r"D:\Tools\agy\bin\agy.EXE"),
        Path.home() / ".gemini" / "bin" / "agy.EXE",
    ]
    for path in fallback_paths:
        valid = _valid_executable(str(path))
        if valid:
            return valid

    raise RuntimeError("Could not locate Antigravity CLI (`agy.EXE`).")


def resolve_gh_bin(
    *,
    which_fn: Callable[[str], str | None] = shutil.which,
) -> str:
    """Resolve the GitHub CLI (`gh`) binary."""
    env_bin = os.environ.get("GH_BIN", "").strip()
    if env_bin:
        valid = _valid_executable(env_bin)
        if valid:
            return valid
        raise RuntimeError(f"GH_BIN points to a missing file: {env_bin}")

    for cmd_name in ("gh", "gh.exe"):
        found = which_fn(cmd_name)
        valid = _valid_executable(found)
        if valid:
            return valid

    fallback = Path(r"C:\Program Files\GitHub CLI\gh.exe")
    valid = _valid_executable(str(fallback))
    if valid:
        return valid

    raise RuntimeError("Could not locate GitHub CLI (`gh`).")


def resolve_repo_root(start: Path | None = None) -> Path:
    """Resolve the git repository root containing `start` (or this file)."""
    probe = (start or Path(__file__).resolve()).resolve()
    if probe.is_file():
        probe = probe.parent
    for parent in (probe, *probe.parents):
        if (parent / ".git").exists():
            return parent
    return Path.cwd().resolve()


def get_worktree_root(repo_root: Path | None = None) -> Path:
    """Return the path under which ephemeral inspector worktrees are created."""
    root = repo_root or resolve_repo_root()
    return root / WORKTREE_ROOT_REL
