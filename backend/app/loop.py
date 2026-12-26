"""Custom uvicorn loop factory ensuring SelectorEventLoop on Windows.

uvicorn>=0.58 uses ``asyncio.run(..., loop_factory=...)`` which bypasses
``asyncio.set_event_loop_policy`` and defaults to ``ProactorEventLoop`` on
Windows (unless ``--reload`` is passed). ``psycopg`` 3 async requires
``SelectorEventLoop``.

Usage on Windows:
    uvicorn app.main:app --port 8000 --loop app.loop:selector_loop_factory
"""

from __future__ import annotations

import asyncio
import sys


def selector_loop_factory() -> asyncio.AbstractEventLoop:
    """Return a SelectorEventLoop compatible with psycopg 3 async."""
    if sys.platform == "win32":
        return asyncio.SelectorEventLoop()
    return asyncio.new_event_loop()
