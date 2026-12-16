"""Secure local PostgreSQL initialization for Zyvera OS.

Reads administrator and application role passwords via stdin JSON,
creates `zyvera_os` and `zyvera_app` idempotently without dropping
existing databases, grants least-privilege schema permissions, writes
`apps/api/.env`, and verifies sync (`psycopg`) and async (`asyncpg`)
connectivity without printing secrets.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote_plus

import asyncpg
import psycopg
from psycopg import sql


DB_HOST = "localhost"
DB_PORT = 5432
ADMIN_USER = "postgres"
TARGET_DB = "zyvera_os"
APP_ROLE = "zyvera_app"


def write_api_env(repo_root: Path, app_password: str) -> Path:
    """Create or update `apps/api/.env` with local DATABASE_URL entries."""
    env_path = repo_root / "apps" / "api" / ".env"
    encoded_pw = quote_plus(app_password)
    async_url = f"postgresql+asyncpg://{APP_ROLE}:{encoded_pw}@{DB_HOST}:{DB_PORT}/{TARGET_DB}"
    sync_url = f"postgresql+psycopg://{APP_ROLE}:{encoded_pw}@{DB_HOST}:{DB_PORT}/{TARGET_DB}"

    existing_lines: list[str] = []
    if env_path.exists():
        existing_lines = env_path.read_text(encoding="utf-8").splitlines()

    filtered = [
        line
        for line in existing_lines
        if not line.startswith(("DATABASE_URL=", "DATABASE_SYNC_URL="))
    ]
    if not filtered:
        filtered = [
            "# Zyvera OS API Local Environment (gitignored)",
            "APP_ENV=development",
            "API_HOST=127.0.0.1",
            "API_PORT=8000",
        ]

    filtered.extend(
        [
            f"DATABASE_URL={async_url}",
            f"DATABASE_SYNC_URL={sync_url}",
        ]
    )
    env_path.write_text("\n".join(filtered) + "\n", encoding="utf-8")
    return env_path


def verify_gitignore(repo_root: Path) -> None:
    """Ensure `apps/api/.env` is ignored by Git."""
    res = subprocess.run(
        ["git", "-C", str(repo_root), "check-ignore", "-q", "apps/api/.env"],
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        raise RuntimeError("apps/api/.env is NOT ignored by .gitignore")


async def verify_asyncpg(app_password: str) -> tuple[str, str]:
    """Verify asyncpg connection as `zyvera_app` to `zyvera_os`."""
    conn = await asyncpg.connect(
        host=DB_HOST,
        port=DB_PORT,
        user=APP_ROLE,
        password=app_password,
        database=TARGET_DB,
    )
    try:
        row = await conn.fetchrow("SELECT current_database() AS db, current_user AS usr;")
        return str(row["db"]), str(row["usr"])
    finally:
        await conn.close()


def main() -> int:
    raw = sys.stdin.read()
    if not raw.strip():
        print("ERROR: Missing credential payload on stdin.", file=sys.stderr)
        return 1

    creds = json.loads(raw)
    admin_password = creds["admin_password"]
    app_password = creds["app_password"]

    repo_root = Path(__file__).resolve().parents[2]

    # 1. Connect as PostgreSQL administrator to `postgres` maintenance DB.
    with psycopg.connect(
        host=DB_HOST,
        port=DB_PORT,
        user=ADMIN_USER,
        password=admin_password,
        dbname="postgres",
        autocommit=True,
    ) as admin_conn:
        with admin_conn.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_database WHERE datname = %s;", (TARGET_DB,))
            db_exists = cur.fetchone() is not None
            if not db_exists:
                cur.execute(
                    sql.SQL("CREATE DATABASE {} WITH ENCODING 'UTF8'").format(
                        sql.Identifier(TARGET_DB)
                    )
                )
                print(f"Created database: {TARGET_DB}")
            else:
                print(f"Database already exists (preserved): {TARGET_DB}")

            cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s;", (APP_ROLE,))
            role_exists = cur.fetchone() is not None
            if not role_exists:
                cur.execute(
                    sql.SQL(
                        "CREATE ROLE {} WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT PASSWORD {}"
                    ).format(sql.Identifier(APP_ROLE), sql.Literal(app_password))
                )
                print(f"Created application role: {APP_ROLE}")
            else:
                cur.execute(
                    sql.SQL(
                        "ALTER ROLE {} WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT PASSWORD {}"
                    ).format(sql.Identifier(APP_ROLE), sql.Literal(app_password))
                )
                print(f"Updated password/attributes for existing role: {APP_ROLE}")

            cur.execute(
                sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(
                    sql.Identifier(TARGET_DB)
                )
            )
            cur.execute(
                sql.SQL("GRANT CONNECT, TEMP ON DATABASE {} TO {}").format(
                    sql.Identifier(TARGET_DB), sql.Identifier(APP_ROLE)
                )
            )

    # 2. Grant least-privilege schema permissions inside `zyvera_os`.
    with psycopg.connect(
        host=DB_HOST,
        port=DB_PORT,
        user=ADMIN_USER,
        password=admin_password,
        dbname=TARGET_DB,
        autocommit=True,
    ) as db_admin_conn:
        with db_admin_conn.cursor() as cur:
            cur.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC;")
            cur.execute(
                sql.SQL("GRANT USAGE, CREATE ON SCHEMA public TO {}").format(
                    sql.Identifier(APP_ROLE)
                )
            )
            cur.execute(
                sql.SQL("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {}").format(
                    sql.Identifier(APP_ROLE)
                )
            )
            cur.execute(
                sql.SQL("GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA public TO {}").format(
                    sql.Identifier(APP_ROLE)
                )
            )
            cur.execute(
                sql.SQL(
                    "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {}"
                ).format(sql.Identifier(APP_ROLE))
            )
            cur.execute(
                sql.SQL(
                    "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT, UPDATE ON SEQUENCES TO {}"
                ).format(sql.Identifier(APP_ROLE))
            )

    # 3. Write apps/api/.env and confirm gitignore protection.
    env_path = write_api_env(repo_root, app_password)
    verify_gitignore(repo_root)
    print(f"Configured {env_path.relative_to(repo_root)} (gitignored)")

    # 4. Verify sync (psycopg) and async (asyncpg) connectivity as zyvera_app.
    with psycopg.connect(
        host=DB_HOST,
        port=DB_PORT,
        user=APP_ROLE,
        password=app_password,
        dbname=TARGET_DB,
    ) as app_conn:
        with app_conn.cursor() as cur:
            cur.execute("SELECT current_database(), current_user;")
            db_name, role_name = cur.fetchone()
            print(f"psycopg connection test: OK (database={db_name}, role={role_name})")

    async_db, async_role = asyncio.run(verify_asyncpg(app_password))
    print(f"asyncpg connection test: OK (database={async_db}, role={async_role})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
