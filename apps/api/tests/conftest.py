"""Pytest configuration ensuring Windows SelectorEventLoop compatibility for psycopg."""

from __future__ import annotations

import asyncio
import sys


if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
