"""Set TEST_DATABASE_URL to a disposable PostgreSQL database to run the API test."""

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL"),
    reason="requires a disposable PostgreSQL database",
)
def test_chat_and_reopen(monkeypatch):
    prompts = []

    class Stub(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, data):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(data).encode())

        def do_GET(self):
            if self.path == "/openapi.json":
                self.reply(
                    {
                        "paths": {
                            "/v1/models": {"get": {}},
                            "/v1/chat/completions": {"post": {}},
                        }
                    }
                )
            else:
                self.reply({"data": [{"id": "router"}]})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if body.get("stream"):
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                self.wfile.write(
                    b'data: {"choices":[{"delta":{"content":"The handbook [1].","annotations":[{"url":"https://example.org/handbook"}]}}]}\n\ndata: [DONE]\n\n'
                )
                return
            prompts.append(body)
            decision = {
                "action": "invoke",
                "resource_id": "model:router",
                "reason": "General question",
            }
            self.reply(
                {
                    "id": "r",
                    "model": "router",
                    "created": 1,
                    "object": "chat.completion",
                    "choices": [
                        {
                            "index": 0,
                            "finish_reason": "stop",
                            "message": {
                                "role": "assistant",
                                "content": json.dumps(decision),
                            },
                        }
                    ],
                    "usage": {
                        "prompt_tokens": 10,
                        "completion_tokens": 5,
                        "total_tokens": 15,
                    },
                }
            )

    server = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        monkeypatch.setenv("DATABASE_URL", os.environ["TEST_DATABASE_URL"])
        monkeypatch.setenv("LITELLM_ENDPOINT", f"http://127.0.0.1:{server.server_port}")
        monkeypatch.setenv("LITELLM_API_KEY", "test")
        monkeypatch.setenv("ROUTING_MODEL", "router")
        monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "")

        def turn(client, **body):
            r = client.post("/chat", json=body)
            assert r.status_code == 200
            events = [
                json.loads(l[6:]) for l in r.text.splitlines() if l.startswith("data: ")
            ]
            assert events[-1]["type"] == "complete", events
            return events[0]["session_id"]

        with TestClient(app) as client:
            sid = turn(client, message="Where is the handbook?")
        with TestClient(app) as client:
            history = client.get(f"/sessions/{sid}/messages").json()
            assert history[-1]["references"] == [
                {"url": "https://example.org/handbook"}
            ]
            assert sid in [s["id"] for s in client.get("/sessions").json()]
            turn(client, session_id=sid, message="And what does it say?")
            assert "The handbook [1]." in json.dumps(prompts[-1]["messages"])
            assert client.post("/chat", json={"message": "   "}).status_code == 422
            assert (
                client.post(
                    "/chat",
                    json={
                        "message": "x",
                        "session_id": "00000000-0000-0000-0000-000000000000",
                    },
                ).status_code
                == 404
            )
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
