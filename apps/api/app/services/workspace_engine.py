"""Isolated task execution workspace engine with strict path & command containment.

Designed without Docker dependency so agents can safely inspect repositories,
edit code inside isolated branch directories, run allow-listed test suites,
generate git diffs/commits, and perform static security scans locally on Windows.
"""

from __future__ import annotations

import base64
import difflib
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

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


def _has_git_cli() -> bool:
    """Return True when the `git` binary is available on PATH (unavailable on Vercel Serverless)."""
    return shutil.which("git") is not None


def _run_git(cwd: Path, args: list[str], *, timeout: int = 30) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-c", "core.longpaths=true", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def _snapshot_tree_map(root_dir: Path, *, max_files: int = 500) -> dict[str, bytes]:
    """Collect allowed relative file paths -> bytes inside `root_dir`."""
    files: dict[str, bytes] = {}
    if not root_dir.is_dir():
        return files
    base = root_dir.resolve()
    for path in sorted(base.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(base)
        if (
            ".zyvera_base" in rel.parts
            or any(part in _FORBIDDEN_REL_SEGMENTS for part in rel.parts)
            or _is_restricted_filename(rel.name)
        ):
            continue
        files[rel.as_posix()] = path.read_bytes()
        if len(files) >= max_files:
            break
    return files


def _write_serverless_baseline(workspace_dir: Path, *, branch_name: str, default_branch: str) -> None:
    """Persist baseline snapshot and metadata when `git` CLI is unavailable."""
    parent = workspace_dir.parent
    base_snapshot_dir = parent / ".zyvera_base"
    if base_snapshot_dir.exists():
        shutil.rmtree(base_snapshot_dir, ignore_errors=True)
    base_snapshot_dir.mkdir(parents=True, exist_ok=True)

    snapshot_files = _snapshot_tree_map(workspace_dir)
    for rel, raw in snapshot_files.items():
        dest = base_snapshot_dir / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(raw)

    digest = hashlib.sha256(f"{branch_name}:{default_branch}:{sorted(snapshot_files)}".encode("utf-8")).hexdigest()[:40]
    meta_path = parent / ".zyvera_meta.json"
    meta_path.write_text(
        json.dumps(
            {
                "branch_name": branch_name,
                "default_branch": default_branch,
                "head_sha": digest,
                "committed_files": [],
                "commit_message": f"chore: initialize base workspace ({branch_name})",
            }
        ),
        encoding="utf-8",
    )


def _populate_from_github_tarball(
    workspace_dir: Path,
    *,
    remote_clone_url: str,
    remote_token: str | None,
    default_branch: str,
) -> bool:
    """Download repository snapshot via GitHub tarball API when `git` binary is absent."""
    match = re.fullmatch(
        r"https://github\.com/([A-Za-z0-9._-]+)/([A-Za-z0-9._-]+?)(?:\.git)?/?",
        remote_clone_url.strip(),
    )
    if not match:
        return False
    owner, repo = match.group(1), match.group(2)
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if remote_token:
        headers["Authorization"] = f"Bearer {remote_token}"
    tar_url = f"https://api.github.com/repos/{owner}/{repo}/tarball/{default_branch}"
    try:
        with httpx.Client(timeout=25.0, follow_redirects=True) as client:
            res = client.get(tar_url, headers=headers)
        if res.status_code != 200 or not res.content:
            return False
    except httpx.HTTPError:
        return False

    workspace_dir.mkdir(parents=True, exist_ok=True)
    total_bytes = 0
    file_count = 0
    with tarfile.open(fileobj=io.BytesIO(res.content), mode="r:gz") as tf:
        for member in tf.getmembers():
            if not member.isfile():
                continue
            parts = [p for p in Path(member.name).parts if p not in ("", ".")]
            if len(parts) <= 1 or ".." in parts:
                continue
            rel_parts = parts[1:]  # strip GitHub archive top folder
            if any(part in _FORBIDDEN_REL_SEGMENTS for part in rel_parts) or _is_restricted_filename(rel_parts[-1]):
                continue
            total_bytes += int(member.size or 0)
            file_count += 1
            if file_count > 500 or total_bytes > 20 * 1024 * 1024:
                break
            dest = (workspace_dir / Path(*rel_parts)).resolve()
            if not dest.is_relative_to(workspace_dir.resolve()):
                continue
            extracted = tf.extractfile(member)
            if extracted is None:
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(extracted.read())
    return file_count > 0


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

    use_git_cli = _has_git_cli()
    cloned = False
    if use_git_cli and source_local_repo:
        src = Path(source_local_repo).resolve()
        if src.is_dir() and (src / ".git").exists():
            clone_res = _run_git(workspace_dir.parent, ["clone", "--no-hardlinks", str(src), str(workspace_dir)])
            if clone_res.returncode == 0:
                cloned = True
                _run_git(workspace_dir, ["checkout", "-B", branch_name])

    if not cloned and not source_local_repo and remote_clone_url:
        if use_git_cli and re.fullmatch(r"https://github\.com/[A-Za-z0-9._-]+/[A-Za-z0-9._-]+(?:\.git)?", remote_clone_url.strip()):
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
        elif not use_git_cli:
            cloned = _populate_from_github_tarball(
                workspace_dir,
                remote_clone_url=remote_clone_url,
                remote_token=remote_token,
                default_branch=default_branch,
            )

    if not cloned:
        workspace_dir.mkdir(parents=True, exist_ok=True)
        if use_git_cli:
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
        if use_git_cli:
            _run_git(workspace_dir, ["add", "-A"])
            _run_git(workspace_dir, ["commit", "-m", f"chore: initialize base workspace for {ticket_number}"])
            _run_git(workspace_dir, ["checkout", "-B", branch_name])

    if use_git_cli:
        _run_git(workspace_dir, ["config", "user.name", "Zyvera OS Agent"])
        _run_git(workspace_dir, ["config", "user.email", "agents@zyvera.local"])
        exclude_file = workspace_dir / ".git" / "info" / "exclude"
        exclude_file.parent.mkdir(parents=True, exist_ok=True)
        exclude_text = exclude_file.read_text(encoding="utf-8") if exclude_file.exists() else ""
        extra_ignores = ("\n__pycache__/\n*.pyc\n.pytest_cache/\n.venv/\nnode_modules/\n.next/\n.env*\n")
        if "__pycache__/" not in exclude_text:
            exclude_file.write_text(exclude_text + extra_ignores, encoding="utf-8")
    else:
        _write_serverless_baseline(
            workspace_dir,
            branch_name=branch_name,
            default_branch=default_branch,
        )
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
    except FileNotFoundError:
        return CommandRunResult(
            command_key=command_key,
            returncode=127,
            stdout="",
            stderr=f"Test runner '{command_key}' is unavailable in this runtime environment.",
            passed=False,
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
    if (base / ".git").is_dir() and _has_git_cli():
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

    baseline_dir = base.parent / ".zyvera_base"
    base_map = _snapshot_tree_map(baseline_dir)
    curr_map = _snapshot_tree_map(base)
    all_paths = sorted(set(base_map) | set(curr_map))
    changed = []
    diffs: list[str] = []
    for rel in all_paths:
        old_bytes = base_map.get(rel)
        new_bytes = curr_map.get(rel)
        if old_bytes == new_bytes:
            continue
        changed.append(rel)
        old_lines = (old_bytes or b"").decode("utf-8", errors="replace").splitlines(keepends=True)
        new_lines = (new_bytes or b"").decode("utf-8", errors="replace").splitlines(keepends=True)
        diffs.extend(
            difflib.unified_diff(
                old_lines,
                new_lines,
                fromfile=f"a/{rel}" if old_bytes is not None else "/dev/null",
                tofile=f"b/{rel}" if new_bytes is not None else "/dev/null",
            )
        )
    diff_text = "".join(diffs)
    if not diff_text and changed:
        diff_text = f"Untracked/new workspace files: {', '.join(changed)}"
    return diff_text[:16000], changed


def commit_workspace_changes(workspace_dir: Path, message: str) -> tuple[str, list[str]]:
    """Stage and commit workspace changes locally on the isolated task branch."""
    base = workspace_dir.resolve()
    if (base / ".git").is_dir() and _has_git_cli():
        status_proc = _run_git(base, ["status", "--porcelain"])
        changed = [line[3:].strip() for line in status_proc.stdout.splitlines() if len(line) > 3]
        if changed:
            _run_git(base, ["add", "-A"])
            _run_git(base, ["commit", "-m", message[:120]])
        sha_proc = _run_git(base, ["rev-parse", "HEAD"])
        return sha_proc.stdout.strip(), changed

    _, changed = workspace_git_diff(base)
    meta_path = base.parent / ".zyvera_meta.json"
    meta: dict[str, Any] = {}
    if meta_path.is_file():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            meta = {}
    committed = list(dict.fromkeys([*(meta.get("committed_files") or []), *changed]))
    if changed:
        baseline_dir = base.parent / ".zyvera_base"
        baseline_dir.mkdir(parents=True, exist_ok=True)
        curr_map = _snapshot_tree_map(base)
        for rel in changed:
            dest = baseline_dir / rel
            if rel in curr_map:
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(curr_map[rel])
            elif dest.exists():
                dest.unlink()
    head_sha = hashlib.sha256(f"{meta.get('head_sha', '')}:{message}:{committed}".encode("utf-8")).hexdigest()[:40]
    meta["committed_files"] = committed
    meta["head_sha"] = head_sha
    meta["commit_message"] = message[:120]
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    return head_sha, changed


def _push_via_github_rest_api(
    workspace_dir: Path,
    *,
    owner: str,
    repo: str,
    branch_name: str,
    token: str,
) -> None:
    """Create/update a GitHub branch via GitHub Git Data REST API when `git` CLI is absent."""
    base = workspace_dir.resolve()
    meta_path = base.parent / ".zyvera_meta.json"
    meta: dict[str, Any] = {}
    if meta_path.is_file():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            meta = {}

    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    api_root = f"https://api.github.com/repos/{owner}/{repo}"
    with httpx.Client(timeout=20.0) as client:
        repo_res = client.get(api_root, headers=headers)
        if repo_res.status_code >= 400:
            raise RuntimeError(f"GitHub repository lookup failed ({repo_res.status_code}).")
        default_branch = str(repo_res.json().get("default_branch") or meta.get("default_branch") or "main")

        ref_res = client.get(f"{api_root}/git/ref/heads/{default_branch}", headers=headers)
        if ref_res.status_code >= 400:
            raise RuntimeError(f"Failed to read base branch '{default_branch}' ({ref_res.status_code}).")
        base_commit_sha = str(ref_res.json()["object"]["sha"])

        commit_res = client.get(f"{api_root}/git/commits/{base_commit_sha}", headers=headers)
        if commit_res.status_code >= 400:
            raise RuntimeError(f"Failed to read base commit ({commit_res.status_code}).")
        base_tree_sha = str(commit_res.json()["tree"]["sha"])

        curr_map = _snapshot_tree_map(base)
        _, pending_changed = workspace_git_diff(base)
        target_paths = list(dict.fromkeys([*(meta.get("committed_files") or []), *pending_changed]))
        if not target_paths:
            target_paths = list(curr_map.keys())

        tree_entries: list[dict[str, Any]] = []
        for rel in target_paths:
            if rel in curr_map:
                blob_res = client.post(
                    f"{api_root}/git/blobs",
                    headers=headers,
                    json={
                        "content": base64.b64encode(curr_map[rel]).decode("ascii"),
                        "encoding": "base64",
                    },
                )
                if blob_res.status_code >= 400:
                    raise RuntimeError(f"Failed to upload GitHub blob for '{rel}' ({blob_res.status_code}).")
                tree_entries.append(
                    {
                        "path": rel,
                        "mode": "100644",
                        "type": "blob",
                        "sha": str(blob_res.json()["sha"]),
                    }
                )
            else:
                tree_entries.append(
                    {
                        "path": rel,
                        "mode": "100644",
                        "type": "blob",
                        "sha": None,
                    }
                )

        if not tree_entries:
            raise RuntimeError("No workspace files found to push to GitHub.")

        tree_res = client.post(
            f"{api_root}/git/trees",
            headers=headers,
            json={"base_tree": base_tree_sha, "tree": tree_entries},
        )
        if tree_res.status_code >= 400:
            raise RuntimeError(f"Failed to create GitHub tree ({tree_res.status_code}).")
        new_tree_sha = str(tree_res.json()["sha"])

        new_commit_res = client.post(
            f"{api_root}/git/commits",
            headers=headers,
            json={
                "message": str(meta.get("commit_message") or f"feat: apply ticket changes ({branch_name})"),
                "tree": new_tree_sha,
                "parents": [base_commit_sha],
            },
        )
        if new_commit_res.status_code >= 400:
            raise RuntimeError(f"Failed to create GitHub commit ({new_commit_res.status_code}).")
        new_commit_sha = str(new_commit_res.json()["sha"])

        create_ref_res = client.post(
            f"{api_root}/git/refs",
            headers=headers,
            json={"ref": f"refs/heads/{branch_name}", "sha": new_commit_sha},
        )
        if create_ref_res.status_code == 422:
            upd_res = client.patch(
                f"{api_root}/git/refs/heads/{branch_name}",
                headers=headers,
                json={"sha": new_commit_sha, "force": True},
            )
            if upd_res.status_code >= 400:
                raise RuntimeError(f"Failed to update remote branch '{branch_name}' ({upd_res.status_code}).")
        elif create_ref_res.status_code >= 400:
            raise RuntimeError(f"Failed to create remote branch '{branch_name}' ({create_ref_res.status_code}).")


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
    if not ((workspace_dir.resolve() / ".git").is_dir() and _has_git_cli()):
        _push_via_github_rest_api(
            workspace_dir,
            owner=owner,
            repo=repo,
            branch_name=bare_branch,
            token=token,
        )
        return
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
