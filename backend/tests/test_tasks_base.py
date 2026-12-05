# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import asyncio
from citadel.tasks.base import run_async


def test_run_async_creates_loop_when_missing():
    """run_async creates and sets an event loop when none exists on the current thread."""
    async def _sample():
        return "ok"

    previous_loop = None
    try:
        previous_loop = asyncio.get_event_loop()
    except RuntimeError:
        pass

    try:
        asyncio.set_event_loop(None)
        result = run_async(_sample())
        assert result == "ok"
    finally:
        asyncio.set_event_loop(previous_loop)
