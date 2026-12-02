from uuid import uuid4

from fastapi import FastAPI, HTTPException
from app.schemas import ChatRequest, ChatResponse
from app.workflow import run_workflow

app = FastAPI(title="Enterprise Agent Orchestrator", version="0.1.0")


@app.get("/health")
async def health():
    return {"status": "ok", "workflow": "microsoft-agent-framework"}


@app.get("/v1/models")
async def models():
    return {"object": "list", "data": [{"id": "enterprise-orchestrator", "object": "model"}]}


@app.get("/registry")
async def registry():
    return {"resources": [], "discovery": "not_configured"}


@app.post("/registry/refresh")
async def refresh_registry():
    raise HTTPException(503, "Gateway discovery requires verified LiteLLM OpenAPI endpoints")


@app.post("/chat", response_model=ChatResponse)
async def chat(request: ChatRequest):
    session_id = request.session_id or str(uuid4())
    result = await run_workflow(request.message, session_id)
    return ChatResponse(session_id=session_id, response=result["text"],
                        execution_id=result["execution_id"], events=result["events"])


@app.post("/v1/chat/completions")
async def chat_completions(payload: dict):
    messages = payload.get("messages", [])
    user = next((m.get("content", "") for m in reversed(messages) if m.get("role") == "user"), None)
    if user is None:
        raise HTTPException(400, "A user message is required")
    result = await run_workflow(user, str(uuid4()))
    return {"id": f"chatcmpl-{result['execution_id']}", "object": "chat.completion",
            "created": 0, "model": "enterprise-orchestrator", "choices": [{"index": 0,
            "message": {"role": "assistant", "content": result["text"]}, "finish_reason": "stop"}]}
