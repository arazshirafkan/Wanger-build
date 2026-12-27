"""Under pressure requests wait their turn instead of blocking each other."""

import asyncio

import pytest

from wanger.core import db as core
from wanger.core.config import get_settings
from wanger.core.errors import Busy


def test_a_request_waits_for_a_connection_before_it_takes_a_thread(monkeypatch, database):
    monkeypatch.setattr(get_settings(), "database_pool", 3)  # two are kept for health and metrics, so one request at a time
    monkeypatch.setattr(core, "WAIT_SECONDS", 0.2)

    async def scenario():
        first = core.get_db()
        await anext(first)
        second = core.get_db()
        waiting = asyncio.create_task(anext(second))
        await asyncio.sleep(0.05)
        assert not waiting.done()
        await first.aclose()  # its turn comes as soon as the first one is finished
        await waiting
        with pytest.raises(Busy):
            await anext(core.get_db())
        await second.aclose()
        third = core.get_db()  # a refusal does not use up the place
        await anext(third)
        await third.aclose()

    asyncio.run(scenario())
