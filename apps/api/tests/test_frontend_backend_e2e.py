"""Live Next.js + FastAPI + PostgreSQL end-to-end authentication integration tests."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
import urllib.request
import uuid
from datetime import timedelta
from pathlib import Path

import httpx
import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.core.security import create_access_token
from app.db.session import set_rls_bypass
from app.models import AuditLog, Membership, Organization, User


REPO_ROOT = Path(__file__).resolve().parents[3]
API_DIR = REPO_ROOT / "apps" / "api"
WEB_DIR = REPO_ROOT / "apps" / "web"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_http_ready(url: str, timeout_s: float = 30.0) -> None:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1.5) as resp:
                if resp.status < 500:
                    return
        except Exception:
            time.sleep(0.3)
    raise TimeoutError(f"Service did not become ready at {url}")


@pytest.fixture(scope="module")
def live_servers():
    """Start isolated FastAPI + Next.js servers for real HTTP cookie E2E tests."""
    assert (WEB_DIR / ".next").exists(), "Run `npm run build` in apps/web before E2E tests."

    api_port = _free_port()
    web_port = _free_port()
    api_base = f"http://127.0.0.1:{api_port}"
    web_base = f"http://127.0.0.1:{web_port}"

    api_env = os.environ.copy()
    api_env["CORS_ORIGINS"] = f"{web_base},http://localhost:3000"

    api_proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(api_port),
            "--loop",
            "app.db.session:selector_loop_factory",
        ],
        cwd=str(API_DIR),
        env=api_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )

    web_env = os.environ.copy()
    web_env["API_INTERNAL_URL"] = api_base
    web_env["NEXT_PUBLIC_API_URL"] = api_base

    web_proc = subprocess.Popen(
        ["npx.cmd", "next", "start", "-p", str(web_port)],
        cwd=str(WEB_DIR),
        env=web_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )

    try:
        _wait_http_ready(f"{api_base}/health")
        _wait_http_ready(f"{web_base}/login")
        yield {"api_base": api_base, "web_base": web_base}
    finally:
        for proc in (web_proc, api_proc):
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()


@pytest.fixture
async def cleanup_registered_accounts():
    """Track created org slugs/user emails and remove all test rows after each test."""
    created_emails: list[str] = []
    created_slugs: list[str] = []
    yield {"emails": created_emails, "slugs": created_slugs}

    settings = get_settings()
    engine = create_async_engine(settings.database_url)
    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    try:
        async with session_factory() as session:
            await set_rls_bypass(session, True)
            org_ids = list(
                (
                    await session.execute(
                        select(Organization.id).where(Organization.slug.in_(created_slugs))
                    )
                )
                .scalars()
                .all()
            ) if created_slugs else []
            user_ids = list(
                (
                    await session.execute(
                        select(User.id).where(User.email.in_(created_emails))
                    )
                )
                .scalars()
                .all()
            ) if created_emails else []

            if org_ids:
                await session.execute(delete(AuditLog).where(AuditLog.organization_id.in_(org_ids)))
                await session.execute(delete(Membership).where(Membership.organization_id.in_(org_ids)))
                await session.execute(delete(Organization).where(Organization.id.in_(org_ids)))
            if user_ids:
                await session.execute(delete(Membership).where(Membership.user_id.in_(user_ids)))
                await session.execute(delete(User).where(User.id.in_(user_ids)))
            await session.commit()
    finally:
        await engine.dispose()


async def test_unauthenticated_and_invalid_sessions_redirect_from_dashboard(
    live_servers,
) -> None:
    """Verify unauthenticated, tampered, and expired cookie sessions redirect from /dashboard."""
    web_base = live_servers["web_base"]

    async with httpx.AsyncClient(base_url=web_base, follow_redirects=False) as client:
        # 1. Unauthenticated /dashboard -> redirect to /login
        unauth = await client.get("/dashboard")
        assert unauth.status_code in (302, 303, 307)
        assert unauth.headers["location"].endswith("/login")

        # 2. Tampered cookie -> redirect to /login?reason=session_expired
        tampered = await client.get(
            "/dashboard",
            headers={"Cookie": "zyvera_access_token=not.a.valid.jwt"},
        )
        assert tampered.status_code in (302, 303, 307)
        assert "reason=session_expired" in tampered.headers["location"]

        # 3. Expired JWT cookie -> redirect to /login?reason=session_expired
        expired_token, _, _ = create_access_token(
            user_id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
            expires_delta=timedelta(seconds=-10),
        )
        expired = await client.get(
            "/dashboard",
            headers={"Cookie": f"zyvera_access_token={expired_token}"},
        )
        assert expired.status_code in (302, 303, 307)
        assert "reason=session_expired" in expired.headers["location"]


async def test_full_auth_cookie_lifecycle_registration_login_dashboard_logout(
    live_servers,
    cleanup_registered_accounts,
) -> None:
    """Test register, protected /dashboard, logout revocation, invalid login, and valid login."""
    web_base = live_servers["web_base"]
    api_base = live_servers["api_base"]
    uid = uuid.uuid4().hex[:8]
    email = f"e2e.{uid}@example.com"
    slug = f"e2e-org-{uid}"
    password = f"E2eStrong!{uid}"
    cleanup_registered_accounts["emails"].append(email)
    cleanup_registered_accounts["slugs"].append(slug)

    async with httpx.AsyncClient(base_url=web_base, follow_redirects=False) as client:
        # 1. Successful registration via Next.js BFF -> sets HttpOnly cookie, omits access_token
        reg_res = await client.post(
            "/api/auth/register",
            json={
                "organization_name": f"E2E Org {uid}",
                "organization_slug": slug,
                "full_name": "E2E Client Admin",
                "email": email,
                "password": password,
            },
        )
        assert reg_res.status_code == 201, reg_res.text
        reg_body = reg_res.json()
        assert "access_token" not in reg_body
        assert "password_hash" not in reg_body["user"]
        assert reg_body["user"]["email"] == email

        set_cookie_header = reg_res.headers.get("set-cookie", "")
        assert "zyvera_access_token=" in set_cookie_header
        assert "HttpOnly" in set_cookie_header
        assert "SameSite=lax" in set_cookie_header.lower().replace("samesite=lax", "SameSite=lax")

        issued_token = client.cookies.get("zyvera_access_token")
        assert issued_token

        # 2. Protected dashboard access succeeds with HttpOnly cookie
        dash_res = await client.get("/dashboard")
        assert dash_res.status_code == 200
        assert "E2E Client Admin" in dash_res.text

        # 3. Logout clears cookie and revokes backend token
        logout_res = await client.post("/api/auth/logout")
        assert logout_res.status_code == 200

        dash_after_logout = await client.get("/dashboard")
        assert dash_after_logout.status_code in (302, 303, 307)

        # Replaying the revoked JWT directly against FastAPI or /dashboard must fail
        async with httpx.AsyncClient(base_url=api_base) as raw_api:
            me_revoked = await raw_api.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {issued_token}"},
            )
            assert me_revoked.status_code == 401

        dash_replay = await client.get(
            "/dashboard",
            headers={"Cookie": f"zyvera_access_token={issued_token}"},
        )
        assert dash_replay.status_code in (302, 303, 307)
        assert "reason=session_expired" in dash_replay.headers["location"]

        # 4. Invalid login returns 401 and sets no cookie
        bad_login = await client.post(
            "/api/auth/login",
            json={"email": email, "password": "WrongPassword999!"},
        )
        assert bad_login.status_code == 401
        assert "zyvera_access_token" not in bad_login.headers.get("set-cookie", "")

        # 5. Valid login restores HttpOnly cookie and /dashboard + /api/auth/me access
        good_login = await client.post(
            "/api/auth/login",
            json={"email": email, "password": password},
        )
        assert good_login.status_code == 200
        assert "access_token" not in good_login.json()

        me_res = await client.get("/api/auth/me")
        assert me_res.status_code == 200
        assert me_res.json()["user"]["email"] == email

        dash_again = await client.get("/dashboard")
        assert dash_again.status_code == 200

        # 6. Verify HTTPS proxy header triggers Secure cookie flag in production
        https_login = await client.post(
            "/api/auth/login",
            headers={"x-forwarded-proto": "https"},
            json={"email": email, "password": password},
        )
        assert https_login.status_code == 200
        https_cookie_hdr = https_login.headers.get("set-cookie", "").lower()
        assert "httponly" in https_cookie_hdr
        assert "secure" in https_cookie_hdr


async def test_api_unavailable_handling() -> None:
    """Verify Next.js returns 503 on login and blocks /dashboard when backend is unreachable."""
    assert (WEB_DIR / ".next").exists(), "Run `npm run build` in apps/web before E2E tests."

    closed_port = _free_port()
    web_port = _free_port()
    web_env = os.environ.copy()
    web_env["API_INTERNAL_URL"] = f"http://127.0.0.1:{closed_port}"
    web_env["NEXT_PUBLIC_API_URL"] = f"http://127.0.0.1:{closed_port}"

    web_proc = subprocess.Popen(
        ["npx.cmd", "next", "start", "-p", str(web_port)],
        cwd=str(WEB_DIR),
        env=web_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )

    try:
        _wait_http_ready(f"http://127.0.0.1:{web_port}/login")
        async with httpx.AsyncClient(
            base_url=f"http://127.0.0.1:{web_port}",
            follow_redirects=False,
        ) as client:
            login_res = await client.post(
                "/api/auth/login",
                json={"email": "user@example.com", "password": "Password123!"},
            )
            assert login_res.status_code == 503
            detail = login_res.json()["detail"].lower()
            assert "unable to connect" in detail or "unavailable" in detail

            # Even with a cookie present, /dashboard must NOT render if backend validation fails
            dash_res = await client.get(
                "/dashboard",
                headers={"Cookie": "zyvera_access_token=some.token.value"},
            )
            assert dash_res.status_code in (302, 303, 307)
            assert "reason=api_unavailable" in dash_res.headers["location"]
    finally:
        web_proc.terminate()
        try:
            web_proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            web_proc.kill()
