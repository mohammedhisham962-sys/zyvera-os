"""Isolated task execution workspace engine with strict path & command containment.

Designed without Docker dependency so agents can safely inspect repositories,
edit code inside isolated branch directories, run allow-listed test suites,
generate git diffs/commits, and perform static security scans locally on Windows.
"""

from __future__ import annotations

import base64
import os
import re
import shutil
import subprocess
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.core.config import get_settings

_FORBIDDEN_REL_SEGMENTS = frozenset(
    {
        ".git",
        ".env",
        ".venv",
        "node_modules",
        "__pycache__",
        ".next",
        ".turbo",
        ".pytest_cache",
        ".test-dist",
        "dist",
        "coverage",
    }
)
_FORBIDDEN_FILENAMES = frozenset(
    {
        ".env",
        ".env.local",
        ".env.production",
        ".env.staging",
        ".env.test",
        "id_rsa",
        "id_ed25519",
        ".npmrc",
        ".netrc",
    }
)
_FORBIDDEN_SUFFIXES = (".pem", ".key", ".p12", ".pfx", ".pyc")


def _is_restricted_filename(name: str) -> bool:
    low = name.lower()
    if low in _FORBIDDEN_FILENAMES or low.startswith(".env."):
        return True
    return low.endswith(_FORBIDDEN_SUFFIXES)
_SAFE_TEST_COMMANDS: dict[str, list[str]] = {
    "pytest": [sys.executable, "-m", "pytest", "-q"],
    "unittest": [sys.executable, "-m", "unittest"],
    "npm_test": ["npm.cmd" if sys.platform == "win32" else "npm", "test"],
    "tsc": ["npx.cmd" if sys.platform == "win32" else "npx", "tsc", "--noEmit"],
}
_SECRET_SCAN_RULES: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    ("SECRET_OPENAI_KEY", "Critical", re.compile(r"sk-[A-Za-z0-9]{20,}")),
    ("SECRET_GITHUB_PAT", "Critical", re.compile(r"ghp_[A-Za-z0-9]{20,}")),
    ("SECRET_GEMINI_KEY", "Critical", re.compile(r"AIza[A-Za-z0-9\-_]{30,}")),
    ("UNSAFE_SHELL_TRUE", "High", re.compile(r"subprocess\.[a-zA-Z_]+\([^)]*shell\s*=\s*True")),
    ("UNSAFE_EVAL_EXEC", "High", re.compile(r"\b(eval|exec)\s*\(")),
    ("XSS_DANGEROUS_HTML", "High", re.compile(r"dangerouslySetInnerHTML|<script\b", re.IGNORECASE)),
)


class WorkspaceSecurityError(PermissionError):
    """Raised when an operation violates workspace containment or allow-lists."""


@dataclass(frozen=True)
class CommandRunResult:
    command_key: str
    returncode: int
    stdout: str
    stderr: str
    passed: bool


def resolve_sandbox_root() -> Path:
    """Resolve the absolute base directory containing all isolated task workspaces."""
    settings = get_settings()
    api_dir = Path(__file__).resolve().parents[2]
    root = Path(settings.sandbox_root_dir)
    if not root.is_absolute():
        root = (api_dir / root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def _ensure_contained_path(workspace_dir: Path, relative_path: str) -> Path:
    """Resolve `relative_path` strictly inside `workspace_dir`, blocking traversal & secrets."""
    cleaned = relative_path.strip().replace("\\", "/")
    if not cleaned or cleaned.startswith("/") or ":" in cleaned or ".." in cleaned.split("/"):
        raise WorkspaceSecurityError(f"Invalid relative workspace path: '{relative_path}'.")
    parts = [p for p in cleaned.split("/") if p]
    if any(part in _FORBIDDEN_REL_SEGMENTS for part in parts) or (parts and _is_restricted_filename(parts[-1])):
        raise WorkspaceSecurityError(f"Access to restricted path '{relative_path}' is prohibited.")
    base = workspace_dir.resolve()
    target = (base / cleaned).resolve()
    if not target.is_relative_to(base):
        raise WorkspaceSecurityError(f"Path '{relative_path}' escapes the isolated workspace.")
    return target


def _run_git(cwd: Path, args: list[str], *, timeout: int = 30) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-c", "core.longpaths=true", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def create_isolated_workspace(
    *,
    organization_id: uuid.UUID,
    project_id: uuid.UUID,
    ticket_id: uuid.UUID,
    ticket_number: str,
    run_id: uuid.UUID,
    source_local_repo: str | None = None,
    remote_clone_url: str | None = None,
    remote_token: str | None = None,
    default_branch: str = "main",
) -> tuple[Path, str]:
    """Create an isolated git task workspace directory and checkout a task branch."""
    root = resolve_sandbox_root()
    short = run_id.hex[:8]
    safe_ticket = re.sub(r"[^A-Za-z0-9_-]+", "-", ticket_number.lower()).strip("-") or "ticket"
    branch_name = f"zyvera/{safe_ticket}-{short}"
    workspace_dir = (
        root
        / organization_id.hex[:8]
        / project_id.hex[:8]
        / ticket_id.hex[:8]
        / short
        / "repo"
    ).resolve()

    if workspace_dir.exists():
        shutil.rmtree(workspace_dir, ignore_errors=True)
    workspace_dir.parent.mkdir(parents=True, exist_ok=True)

    cloned = False
    if source_local_repo:
        src = Path(source_local_repo).resolve()
        if src.is_dir() and (src / ".git").exists():
            clone_res = _run_git(workspace_dir.parent, ["clone", "--no-hardlinks", str(src), str(workspace_dir)])
            if clone_res.returncode == 0:
                cloned = True
                _run_git(workspace_dir, ["checkout", "-B", branch_name])

    if not cloned and not source_local_repo and remote_clone_url:
        if re.fullmatch(r"https://github\.com/[A-Za-z0-9._-]+/[A-Za-z0-9._-]+(?:\.git)?", remote_clone_url.strip()):
            cmd = ["git", "-c", "core.longpaths=true"]
            if remote_token:
                basic = base64.b64encode(f"x-access-token:{remote_token}".encode("utf-8")).decode("ascii")
                cmd.extend(["-c", f"http.extraheader=AUTHORIZATION: basic {basic}"])
            cmd.extend(["clone", "--depth", "50", "--branch", default_branch, remote_clone_url.strip(), str(workspace_dir)])
            env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
            clone_res = subprocess.run(
                cmd,
                cwd=str(workspace_dir.parent),
                capture_output=True,
                text=True,
                timeout=45,
                env=env,
                check=False,
            )
            if clone_res.returncode == 0:
                cloned = True
                _run_git(workspace_dir, ["checkout", "-B", branch_name])
            elif workspace_dir.exists():
                shutil.rmtree(workspace_dir, ignore_errors=True)

    if not cloned:
        workspace_dir.mkdir(parents=True, exist_ok=True)
        _run_git(workspace_dir, ["init", "-b", default_branch])
        _run_git(workspace_dir, ["config", "user.name", "Zyvera OS Agent"])
        _run_git(workspace_dir, ["config", "user.email", "agents@zyvera.local"])
        if source_local_repo and Path(source_local_repo).is_dir():
            src = Path(source_local_repo).resolve()
            for item in src.iterdir():
                if item.name in _FORBIDDEN_REL_SEGMENTS or _is_restricted_filename(item.name):
                    continue
                dest = workspace_dir / item.name
                if item.is_dir():
                    shutil.copytree(
                        item,
                        dest,
                        ignore=shutil.ignore_patterns(
                            ".git",
                            ".venv",
                            "node_modules",
                            "__pycache__",
                            ".next",
                            ".turbo",
                            ".pytest_cache",
                            ".test-dist",
                            "dist",
                            "coverage",
                            ".env*",
                        ),
                    )
                elif item.is_file():
                    shutil.copy2(item, dest)
        readme = workspace_dir / "README.md"
        if not readme.exists():
            readme.write_text(
                f"# Zyvera Task Workspace ({ticket_number})\n\nIsolated engineering branch `{branch_name}`.\n",
                encoding="utf-8",
            )
        _run_git(workspace_dir, ["add", "-A"])
        _run_git(workspace_dir, ["commit", "-m", f"chore: initialize base workspace for {ticket_number}"])
        _run_git(workspace_dir, ["checkout", "-B", branch_name])

    _run_git(workspace_dir, ["config", "user.name", "Zyvera OS Agent"])
    _run_git(workspace_dir, ["config", "user.email", "agents@zyvera.local"])
    exclude_file = workspace_dir / ".git" / "info" / "exclude"
    exclude_file.parent.mkdir(parents=True, exist_ok=True)
    exclude_text = exclude_file.read_text(encoding="utf-8") if exclude_file.exists() else ""
    extra_ignores = ("\n__pycache__/\n*.pyc\n.pytest_cache/\n.venv/\nnode_modules/\n.next/\n.env*\n")
    if "__pycache__/" not in exclude_text:
        exclude_file.write_text(exclude_text + extra_ignores, encoding="utf-8")
    return workspace_dir, branch_name


def inspect_workspace_tree(workspace_dir: Path, *, max_files: int = 200) -> list[str]:
    """List repository-relative file paths inside the isolated workspace."""
    base = workspace_dir.resolve()
    files: list[str] = []
    for path in sorted(base.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(base)
        if any(part in _FORBIDDEN_REL_SEGMENTS for part in rel.parts) or _is_restricted_filename(rel.name):
            continue
        files.append(rel.as_posix())
        if len(files) >= max_files:
            break
    return files


def read_workspace_file(workspace_dir: Path, relative_path: str, *, max_bytes: int = 65536) -> str:
    """Safely read a UTF-8 file inside the isolated workspace."""
    target = _ensure_contained_path(workspace_dir, relative_path)
    if not target.is_file():
        raise FileNotFoundError(f"File '{relative_path}' not found in workspace.")
    raw = target.read_bytes()[:max_bytes]
    return raw.decode("utf-8", errors="replace")


def write_workspace_file(workspace_dir: Path, relative_path: str, content: str) -> str:
    """Write a file strictly inside the isolated task workspace."""
    target = _ensure_contained_path(workspace_dir, relative_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return target.relative_to(workspace_dir.resolve()).as_posix()


def search_workspace_code(workspace_dir: Path, query: str, *, max_matches: int = 40) -> list[dict[str, Any]]:
    """Search workspace source files for a literal substring safely."""
    needle = query.strip()
    if not needle:
        return []
    matches: list[dict[str, Any]] = []
    base = workspace_dir.resolve()
    for rel in inspect_workspace_tree(base):
        try:
            text = (base / rel).read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for idx, line in enumerate(text.splitlines(), 1):
            if needle in line:
                matches.append({"file": rel, "line": idx, "preview": line.strip()[:180]})
                if len(matches) >= max_matches:
                    return matches
    return matches


def run_workspace_tests(workspace_dir: Path, command_key: str = "pytest") -> CommandRunResult:
    """Execute one allow-listed test runner inside the isolated workspace with timeout."""
    if command_key not in _SAFE_TEST_COMMANDS:
        raise WorkspaceSecurityError(f"Command '{command_key}' is not in the workspace test allow-list.")
    settings = get_settings()
    cmd = _SAFE_TEST_COMMANDS[command_key]
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(workspace_dir.resolve()),
            capture_output=True,
            text=True,
            timeout=settings.sandbox_timeout_seconds,
            check=False,
        )
        return CommandRunResult(
            command_key=command_key,
            returncode=proc.returncode,
            stdout=proc.stdout[-8000:],
            stderr=proc.stderr[-4000:],
            passed=proc.returncode == 0,
        )
    except subprocess.TimeoutExpired:
        return CommandRunResult(
            command_key=command_key,
            returncode=124,
            stdout="",
            stderr=f"Command '{command_key}' exceeded {settings.sandbox_timeout_seconds}s timeout.",
            passed=False,
        )


def workspace_git_diff(workspace_dir: Path) -> tuple[str, list[str]]:
    """Return `(unified_diff, changed_file_paths)` for uncommitted or committed branch changes."""
    base = workspace_dir.resolve()
    status_proc = _run_git(base, ["status", "--porcelain"])
    changed: list[str] = []
    for line in status_proc.stdout.splitlines():
        if len(line) > 3:
            changed.append(line[3:].strip())
    diff_proc = _run_git(base, ["diff"])
    diff_text = diff_proc.stdout
    if not diff_text and changed:
        diff_text = f"Untracked/new workspace files: {', '.join(changed)}"
    return diff_text[:16000], changed


def commit_workspace_changes(workspace_dir: Path, message: str) -> tuple[str, list[str]]:
    """Stage and commit workspace changes locally on the isolated task branch."""
    base = workspace_dir.resolve()
    status_proc = _run_git(base, ["status", "--porcelain"])
    changed = [line[3:].strip() for line in status_proc.stdout.splitlines() if len(line) > 3]
    if changed:
        _run_git(base, ["add", "-A"])
        _run_git(base, ["commit", "-m", message[:120]])
    sha_proc = _run_git(base, ["rev-parse", "HEAD"])
    return sha_proc.stdout.strip(), changed


def push_workspace_branch(
    workspace_dir: Path,
    *,
    owner: str,
    repo: str,
    branch_name: str,
    token: str,
    protected_branches: set[str] | frozenset[str] | None = None,
) -> None:
    """Push committed local branch changes to GitHub using transient header auth (never stored on disk)."""
    if not re.fullmatch(r"[A-Za-z0-9._-]+", owner) or not re.fullmatch(r"[A-Za-z0-9._-]+", repo):
        raise WorkspaceSecurityError("Invalid GitHub repository owner or name format.")
    if not re.fullmatch(r"[A-Za-z0-9/_.-]+", branch_name):
        raise WorkspaceSecurityError("Invalid branch name format.")
    bare_branch = branch_name.removeprefix("refs/heads/").strip()
    blocked = {"main", "master", *(protected_branches or set())}
    if bare_branch in blocked or not bare_branch.startswith("zyvera/"):
        raise WorkspaceSecurityError(
            f"Refusing remote push to non-isolated or protected branch '{bare_branch}'."
        )
    basic = base64.b64encode(f"x-access-token:{token}".encode("utf-8")).decode("ascii")
    remote_url = f"https://github.com/{owner}/{repo}.git"
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    proc = subprocess.run(
        [
            "git",
            "-c",
            "core.longpaths=true",
            "-c",
            f"http.extraheader=AUTHORIZATION: basic {basic}",
            "push",
            "--force-with-lease",
            remote_url,
            f"HEAD:refs/heads/{branch_name}",
        ],
        cwd=str(workspace_dir.resolve()),
        capture_output=True,
        text=True,
        timeout=30,
        env=env,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Git push failed (exit {proc.returncode}): {(proc.stderr or proc.stdout).replace(token, '[REDACTED]')[:400]}")


def run_static_security_scan(workspace_dir: Path) -> list[dict[str, Any]]:
    """Scan workspace files for hardcoded credentials and high-risk sinks."""
    findings: list[dict[str, Any]] = []
    base = workspace_dir.resolve()
    for rel in inspect_workspace_tree(base):
        text = read_workspace_file(base, rel)
        for idx, line in enumerate(text.splitlines(), 1):
            for rule_id, severity, pattern in _SECRET_SCAN_RULES:
                if pattern.search(line):
                    findings.append(
                        {
                            "rule_id": rule_id,
                            "severity": severity,
                            "file": rel,
                            "line": idx,
                            "message": f"Detected {rule_id} pattern in {rel}:{idx}.",
                        }
                    )
    return findings
