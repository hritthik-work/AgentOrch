"""Single-operator UI. History is owned by the local /chat service."""

import json
from urllib.parse import urlsplit

import chainlit as cl
import httpx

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


async def show_history(selected=None):
    async with httpx.AsyncClient(base_url=API) as api:
        response = await api.get("/sessions")
        response.raise_for_status()
        sessions = response.json()
        elements = [cl.CustomElement(name="ChatHistory", props={"sessions": sessions})]
        if selected:
            response = await api.get(f"/sessions/{selected}/messages")
            response.raise_for_status()
            for message in response.json():
                elements.append(
                    cl.Text(
                        name=message["role"].title(),
                        display="side",
                        content=f"**{message['role'].title()}**\n\n"
                        + message["content"]
                        + format_refs(message.get("references", [])),
                    )
                )
    await cl.ElementSidebar.set_title("Chat history")
    await cl.ElementSidebar.set_elements(elements)


@cl.on_chat_start
async def start():
    try:
        await show_history()
    except httpx.HTTPError:
        await cl.Message(
            content="Unable to load saved conversations. Check the local API."
        ).send()


@cl.action_callback("view_history")
async def view_history(action):
    if cl.user_session.get("sid"):
        await show_history(action.payload["id"])
        return
    sid = action.payload["id"]
    async with httpx.AsyncClient(base_url=API) as api:
        response = await api.get(f"/sessions/{sid}/messages")
        response.raise_for_status()
    cl.user_session.set("sid", sid)
    for message in response.json():
        await cl.Message(
            author=message["role"],
            type=message["role"] + "_message",
            content=message["content"] + format_refs(message.get("references", [])),
        ).send()


@cl.on_message
async def on_message(message):
    reply = cl.Message(content="")
    refs = []
    finished = False
    completed = False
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
                        completed = finished = True
        except httpx.HTTPError as exc:
            await reply.stream_token(f"\n\nChat service error ({type(exc).__name__}).")
            finished = True
    if not finished:
        await reply.stream_token("\n\nThe chat stream was interrupted.")
    if refs:
        await reply.stream_token(format_refs(refs))
    await reply.send()
    if completed:
        try:
            await show_history()
        except httpx.HTTPError:
            await cl.Message(content="Unable to refresh history.").send()
