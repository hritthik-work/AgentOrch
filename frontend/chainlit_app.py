"""Single-operator Chainlit UI backed by the local chat service."""

import json
import os
import secrets
from pathlib import Path
from urllib.parse import urlsplit

import chainlit as cl
import httpx
from dotenv import load_dotenv
from chainlit.data.sql_alchemy import SQLAlchemyDataLayer

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

API = "http://127.0.0.1:8000"


def format_refs(refs):
    lines = []
    for ref in refs:
        if isinstance(ref, str):
            lines.append(ref)
            continue
        if not isinstance(ref, dict):
            lines.append(str(ref))
            continue
        ref = ref.get("url_citation", ref)
        url = ref.get("url") or ref.get("uri") or ""
        label = (
            ref.get("title")
            or ref.get("name")
            or ref.get("document_id")
            or ref.get("artifactId")
            or url
        )
        lines.append(
            f"[{label}]({url})"
            if url and urlsplit(url).scheme in ("http", "https")
            else str(label or ref)
        )
    return (
        "\n\n**References**\n" + "\n".join(f"- {line}" for line in lines)
        if lines
        else ""
    )


@cl.data_layer
def data_layer():
    database_url = os.environ["DATABASE_URL"]
    if database_url.startswith("postgres://"):
        database_url = "postgresql://" + database_url[len("postgres://") :]
    return SQLAlchemyDataLayer(
        conninfo=database_url.replace("postgresql://", "postgresql+asyncpg://", 1)
    )


@cl.password_auth_callback
def authenticate(username: str, password: str):
    expected_user = os.getenv("CHAINLIT_USERNAME", "local")
    expected_password = os.getenv("CHAINLIT_PASSWORD", "")
    if (
        expected_password
        and secrets.compare_digest(username, expected_user)
        and secrets.compare_digest(password, expected_password)
    ):
        return cl.User(identifier=expected_user)
    return None


@cl.on_chat_resume
async def resume(thread):
    # The backend session is persisted in the Chainlit thread metadata.
    sid = (thread.get("metadata") or {}).get("sid")
    if sid:
        cl.user_session.set("sid", sid)


@cl.on_message
async def on_message(message):
    reply = cl.Message(content="")
    refs = []
    finished = False
    async with cl.Step(name="Orchestrator", type="run") as steps:
        steps.output = ""
        try:
            async with (
                httpx.AsyncClient(base_url=API, timeout=130) as api,
                api.stream(
                    "POST",
                    "/chat",
                    json={
                        "session_id": cl.user_session.get("sid"),
                        "message": message.content,
                    },
                ) as response,
            ):
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    e = json.loads(line[5:])
                    if e["type"] == "session":
                        cl.user_session.set("sid", e["session_id"])
                        await cl.data.get_data_layer().update_thread(
                            thread_id=cl.context.session.thread_id,
                            metadata={"sid": e["session_id"]},
                        )
                        if e.get("trace_id"):
                            steps.output += f"Trace {e['trace_id']}\n"
                    elif e["type"] == "progress":
                        steps.output += (
                            "\n".join(
                                [
                                    e["detail"],
                                    e.get("resource", ""),
                                    *e.get("warnings", []),
                                ]
                            ).strip()
                            + "\n"
                        )
                        await steps.update()
                    elif e["type"] == "delta":
                        await reply.stream_token(e["value"])
                    elif e["type"] == "references":
                        refs.extend(r for r in e["value"] if r not in refs)
                    elif e["type"] == "error":
                        await reply.stream_token("\n\n" + e["detail"])
                        finished = True
                    elif e["type"] == "complete":
                        finished = True
        except httpx.HTTPError as exc:
            await reply.stream_token(f"\n\nChat service error ({type(exc).__name__}).")
            finished = True
    if not finished:
        await reply.stream_token("\n\nThe chat stream was interrupted.")
    if refs:
        await reply.stream_token(format_refs(refs))
    await reply.send()
