import asyncio
import json
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated
from uuid import UUID, uuid4

import asyncpg
import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from langfuse import propagate_attributes
from openai import AsyncOpenAI, DefaultAsyncHttpxClient
from pydantic import BaseModel, StringConstraints

from .connectors.gateway import Gateway, GatewayError
from .connectors.langfuse import (
    content,
    create_client,
    inject_trace_context,
    observation,
    record_routing_cost,
    report,
)
from .interfaces import router as interface_router
from .orchestration import diagnostics
from .orchestration.config import (
    max_parallel_resources,
    minimum_research_sources,
    research_threshold,
)
from .orchestration.registry import ResourceRegistry
from .storage.history import append_turn, load_session
from .storage.history import messages as session_messages
from .workflow import build, harness

ROOT = Path(__file__).resolve().parents[1]
log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app):
    load_dotenv(ROOT / ".env")
    logging.basicConfig(level=logging.WARNING)
    diagnostics.logger.setLevel(logging.INFO)
    max_parallel_resources()
    minimum_research_sources()
    research_threshold("RESEARCH_COVERAGE_THRESHOLD", 0.8)
    research_threshold("RESEARCH_RELEVANCE_THRESHOLD", 0.5)
    endpoint = os.environ["LITELLM_ENDPOINT"].rstrip("/").removesuffix("/v1")
    key = os.environ["LITELLM_API_KEY"]
    app.state.model = os.getenv("ROUTING_MODEL", "gpt5.6luna")
    app.state.trace = None
    if all(
        os.getenv(k)
        for k in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_ENDPOINT")
    ):
        app.state.trace = create_client(
            public_key=os.environ["LANGFUSE_PUBLIC_KEY"],
            secret_key=os.environ["LANGFUSE_SECRET_KEY"],
            base_url=os.environ["LANGFUSE_ENDPOINT"],
        )
    else:
        log.warning("Langfuse configuration incomplete; tracing disabled")
    async with (
        asyncpg.create_pool(os.environ["DATABASE_URL"], min_size=1, max_size=8) as db,
        httpx.AsyncClient(
            base_url=endpoint + "/",
            headers={"Authorization": "Bearer " + key},
            timeout=45,
            event_hooks={"request": [inject_trace_context]},
        ) as http,
        AsyncOpenAI(
            api_key=key,
            base_url=endpoint + "/v1",
            max_retries=0,
            timeout=45,
            http_client=DefaultAsyncHttpxClient(
                event_hooks={
                    "request": [inject_trace_context],
                    "response": [record_routing_cost],
                },
                follow_redirects=False,
            ),
        ) as ai,
    ):
        await db.execute((ROOT / "db/schema.sql").read_text())
        app.state.db = db
        app.state.gateway = Gateway(
            http, os.getenv("READ_ONLY_MCP_TOOLS", "").split(",")
        )
        app.state.gateway.registry = ResourceRegistry(app.state.gateway)
        try:
            await app.state.gateway.registry.refresh()
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            log.warning("Initial gateway discovery failed (%s)", type(exc).__name__)
        app.state.router = harness(ai, app.state.model)
        try:
            yield
        finally:
            if app.state.trace:
                report(app.state.trace.shutdown)


app = FastAPI(lifespan=lifespan)
app.include_router(interface_router)


class Chat(BaseModel):
    message: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=32000)
    ]
    session_id: UUID | None = None


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/sessions")
async def sessions():
    return [
        dict(row)
        for row in await app.state.db.fetch(
            "SELECT id,title,created_at FROM orch_sessions ORDER BY created_at DESC"
        )
    ]


async def history(conn, sid):
    return await session_messages(await load_session(conn, sid))


@app.get("/sessions/{sid}/messages")
async def messages(sid: UUID):
    return await history(app.state.db, sid)


def sse(event):
    return (
        "event: "
        + event["type"]
        + "\ndata: "
        + json.dumps(event, ensure_ascii=False)
        + "\n\n"
    )


@app.post("/chat")
async def chat(body: Chat):
    sid = body.session_id or uuid4()
    db = app.state.db
    if body.session_id:
        if not await db.fetchval("SELECT 1 FROM orch_sessions WHERE id=$1", sid):
            raise HTTPException(404, "Unknown session")
    else:
        await db.execute(
            "INSERT INTO orch_sessions(id,title) VALUES($1,$2)", sid, body.message[:80]
        )
    execution = uuid4()

    async def stream():
        with (
            diagnostics.execution(str(execution)),
            propagate_attributes(
                session_id=str(sid), metadata={"execution_id": str(execution)}
            ),
            observation(
                app.state.trace,
                "chat",
                input=content({"message": body.message}),
                metadata={"execution_id": str(execution)},
            ) as root,
        ):
            answer, refs = [], []
            resource_error = False
            try:
                yield sse(
                    {
                        "type": "session",
                        "session_id": str(sid),
                        "execution_id": str(execution),
                        "trace_id": root.trace_id if root else None,
                    }
                )
                async with (
                    asyncio.timeout(120),
                    db.acquire() as conn,
                    conn.transaction(),
                ):
                    await conn.fetchval(
                        "SELECT id FROM orch_sessions WHERE id=$1 FOR UPDATE", sid
                    )
                    session = await load_session(conn, sid)
                    prior = [
                        {k: m[k] for k in ("role", "content")}
                        for m in await session_messages(session)
                    ]
                    run = build(
                        app.state.gateway,
                        app.state.router,
                        app.state.model,
                        prior,
                        root,
                        session_id=str(sid),
                    )
                    async for event in run(body.message):
                        if event["type"] == "delta":
                            answer.append(event["value"])
                        if event["type"] == "references":
                            refs.extend(r for r in event["value"] if r not in refs)
                        if event["type"] == "resource_error":
                            resource_error = True
                        yield sse(event)
                    if not any(answer):
                        raise GatewayError("Resource returned no answer")
                    await append_turn(
                        conn, sid, session, body.message, "".join(answer), refs
                    )
                if root:
                    report(
                        root.update,
                        level="ERROR" if resource_error else "DEFAULT",
                        status_message="Downstream agent reported an application failure"
                        if resource_error
                        else None,
                        output=content({"answer": "".join(answer), "references": refs}),
                    )
                yield sse({"type": "complete"})
            except Exception as exc:  # noqa: BLE001 - terminate failed SSE streams
                detail = (
                    str(exc)
                    if isinstance(exc, GatewayError)
                    else f"Request failed ({type(exc).__name__})"
                )
                log.warning("Execution %s failed: %s", execution, type(exc).__name__)
                if root:
                    report(
                        root.update,
                        level="ERROR",
                        status_message=detail,
                        output=content(
                            {"partial_answer": "".join(answer), "references": refs}
                        ),
                    )
                yield sse({"type": "error", "detail": detail})

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
