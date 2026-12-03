"""Persist user-visible conversation history using Agent Framework sessions."""

import json

from agent_framework import AgentSession, InMemoryHistoryProvider, Message
from fastapi import HTTPException

_provider = InMemoryHistoryProvider("conversation")


async def load_session(conn, session_id):
    row = await conn.fetchrow(
        "SELECT agent_state FROM orch_sessions WHERE id=$1", session_id
    )
    if row is None:
        raise HTTPException(404, "Unknown session")
    if row["agent_state"] is not None:
        state = row["agent_state"]
        return AgentSession.from_dict(
            json.loads(state) if isinstance(state, str) else state
        )

    # Existing conversations remain readable and are migrated on the next commit.
    session = AgentSession(session_id=str(session_id))
    rows = await conn.fetch(
        "SELECT question,answer,refs FROM orch_turns WHERE session_id=$1 ORDER BY id",
        session_id,
    )
    messages = []
    for row in rows:
        refs = row["refs"]
        if isinstance(refs, str):
            refs = json.loads(refs)
        messages.extend(
            [
                Message("user", [row["question"]]),
                Message(
                    "assistant",
                    [row["answer"]],
                    additional_properties={"references": refs},
                ),
            ]
        )
    await _provider.save_messages(session.session_id, messages, state=_state(session))
    return session


def _state(session):
    return session.state.setdefault(_provider.source_id, {})


async def messages(session):
    result = []
    for message in await _provider.get_messages(
        session.session_id, state=_state(session)
    ):
        item = {"role": str(message.role), "content": message.text}
        if message.role == "assistant":
            item["references"] = message.additional_properties.get("references", [])
        result.append(item)
    return result


async def append_turn(conn, session_id, session, question, answer, references):
    await _provider.save_messages(
        session.session_id,
        [
            Message("user", [question]),
            Message(
                "assistant", [answer], additional_properties={"references": references}
            ),
        ],
        state=_state(session),
    )
    await conn.execute(
        "UPDATE orch_sessions SET agent_state=$2::jsonb WHERE id=$1",
        session_id,
        json.dumps(session.to_dict(), ensure_ascii=False),
    )
