import asyncio
import json
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.storage.history import append_turn, load_session, messages


class Store:
    def __init__(self):
        self.state = None
        self.legacy = [
            {"question": "Old question", "answer": "Old answer", "refs": '["source"]'}
        ]
        self.exists = True

    async def fetchrow(self, query, sid):
        return {"agent_state": self.state} if self.exists else None

    async def fetch(self, query, sid):
        return self.legacy

    async def execute(self, query, sid, value):
        self.state = value


def test_history_migrates_legacy_and_restores_agent_session():
    async def run():
        store = Store()
        sid = uuid4()
        session = await load_session(store, sid)
        assert (await messages(session))[1] == {
            "role": "assistant",
            "content": "Old answer",
            "references": ["source"],
        }
        await append_turn(
            store,
            sid,
            session,
            "Next question",
            "Next answer",
            [{"url": "https://example.com"}],
        )
        assert json.loads(store.state)["type"] == "session"
        store.legacy = []
        restored = await load_session(store, sid)
        history = await messages(restored)
        assert [m["content"] for m in history] == [
            "Old question",
            "Old answer",
            "Next question",
            "Next answer",
        ]
        assert history[-1]["references"] == [{"url": "https://example.com"}]

    asyncio.run(run())


def test_history_unknown_session():
    async def run():
        store = Store()
        store.exists = False
        with pytest.raises(HTTPException) as error:
            await load_session(store, uuid4())
        assert error.value.status_code == 404

    asyncio.run(run())
