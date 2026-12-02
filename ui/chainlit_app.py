import os
import chainlit as cl
import httpx


@cl.on_message
async def on_message(message: cl.Message):
    base = os.getenv("ORCHESTRATOR_URL", "http://localhost:8000")
    async with httpx.AsyncClient(timeout=90) as client:
        response = await client.post(f"{base}/chat", json={"message": message.content,
                                  "session_id": cl.user_session.get("session_id")})
        response.raise_for_status()
    data = response.json()
    cl.user_session.set("session_id", data["session_id"])
    await cl.Message(content=data["response"]).send()
