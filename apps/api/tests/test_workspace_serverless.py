"""Unit tests verifying serverless workspace fallback when `git` binary is unavailable (e.g. Vercel)."""

from __future__ import annotations

import io
import tarfile
import uuid
from pathlib import Path

import httpx
import pytest

from app.services import workspace_engine


def _make_tarball(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for rel, content in files.items():
            info = tarfile.TarInfo(name=f"owner-repo-deadbeef/{rel}")
            info.size = len(content)
            tf.addfile(info, io.BytesIO(content))
    return buf.getvalue()


def test_serverless_workspace_lifecycle_without_git_binary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify workspace init, diff, commit, missing test runner, and GitHub REST push without `git` CLI."""
    monkeypatch.setenv("SANDBOX_ROOT_DIR", str(tmp_path))
    monkeypatch.setattr(workspace_engine, "_has_git_cli", lambda: False)

    tar_bytes = _make_tarball({"src/index.txt": b"hello world\n", ".env": b"SECRET=ignore\n"})
    posted_calls: list[tuple[str, str, dict | None]] = []

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url: str, **kwargs):
            req = httpx.Request("GET", url)
            if "/tarball/" in url:
                return httpx.Response(200, request=req, content=tar_bytes)
            if url.endswith("/repos/acme/demo"):
                return httpx.Response(200, request=req, json={"default_branch": "main"})
            if url.endswith("/git/ref/heads/main"):
                return httpx.Response(200, request=req, json={"object": {"sha": "base_commit_sha"}})
            if url.endswith("/git/commits/base_commit_sha"):
                return httpx.Response(200, request=req, json={"tree": {"sha": "base_tree_sha"}})
            return httpx.Response(404, request=req)

        def post(self, url: str, **kwargs):
            req = httpx.Request("POST", url)
            payload = kwargs.get("json")
            posted_calls.append(("POST", url, payload))
            if url.endswith("/git/blobs"):
                return httpx.Response(201, request=req, json={"sha": "blob_sha_1"})
            if url.endswith("/git/trees"):
                return httpx.Response(201, request=req, json={"sha": "new_tree_sha"})
            if url.endswith("/git/commits"):
                return httpx.Response(201, request=req, json={"sha": "new_commit_sha"})
            if url.endswith("/git/refs"):
                return httpx.Response(201, request=req, json={"ref": payload["ref"]})
            return httpx.Response(404, request=req)

        def patch(self, url: str, **kwargs):
            req = httpx.Request("PATCH", url)
            posted_calls.append(("PATCH", url, kwargs.get("json")))
            return httpx.Response(200, request=req, json={})

    monkeypatch.setattr(httpx, "Client", FakeClient)

    ws_dir, branch = workspace_engine.create_isolated_workspace(
        organization_id=uuid.uuid4(),
        project_id=uuid.uuid4(),
        ticket_id=uuid.uuid4(),
        ticket_number="ZVR-1",
        run_id=uuid.uuid4(),
        remote_clone_url="https://github.com/acme/demo.git",
        remote_token="ghp_testtoken1234567890",
        default_branch="main",
    )
    assert branch.startswith("zyvera/zvr-1-")
    assert (ws_dir / "src/index.txt").read_text(encoding="utf-8") == "hello world\n"
    assert not (ws_dir / ".env").exists()

    # Write a change and compute unified diff without `git`
    workspace_engine.write_workspace_file(ws_dir, "src/index.txt", "hello zyvera\n")
    diff_text, changed = workspace_engine.workspace_git_diff(ws_dir)
    assert changed == ["src/index.txt"]
    assert "-hello world" in diff_text
    assert "+hello zyvera" in diff_text

    # Commit without `git`
    sha, committed = workspace_engine.commit_workspace_changes(ws_dir, "feat: update index text")
    assert len(sha) == 40
    assert committed == ["src/index.txt"]
    _, remaining = workspace_engine.workspace_git_diff(ws_dir)
    assert remaining == []

    # Protected branch still blocked without `git`
    with pytest.raises(workspace_engine.WorkspaceSecurityError):
        workspace_engine.push_workspace_branch(
            ws_dir,
            owner="acme",
            repo="demo",
            branch_name="main",
            token="ghp_testtoken1234567890",
        )

    # Push via GitHub REST API fallback
    workspace_engine.push_workspace_branch(
        ws_dir,
        owner="acme",
        repo="demo",
        branch_name=branch,
        token="ghp_testtoken1234567890",
        protected_branches={"main"},
    )
    assert any(method == "POST" and url.endswith("/git/blobs") for method, url, _ in posted_calls)
    assert any(method == "POST" and url.endswith("/git/refs") for method, url, _ in posted_calls)

    # Missing test executable returns clean failed CommandRunResult instead of FileNotFoundError
    monkeypatch.setitem(workspace_engine._SAFE_TEST_COMMANDS, "npm_test", ["nonexistent_npm_binary_zyvera"])
    res = workspace_engine.run_workspace_tests(ws_dir, "npm_test")
    assert res.returncode == 127
    assert res.passed is False
