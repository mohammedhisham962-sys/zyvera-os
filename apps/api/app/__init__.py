"""Zyvera OS FastAPI backend package."""

from __future__ import annotations

import asyncio
import sys

# Pure-Python psycopg async requires SelectorEventLoop on Windows.
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
