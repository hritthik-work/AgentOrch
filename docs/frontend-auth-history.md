# Frontend, authentication and history

## Chainlit frontend

`frontend/chainlit_app.py` provides the local chat UI. It sends text to the native FastAPI `/chat` endpoint, streams answer tokens, displays workflow progress in a Chainlit step, and appends returned references. It keeps the backend session ID in Chainlit thread metadata so a resumed thread can continue the corresponding backend conversation. File upload and message editing are disabled in the Chainlit configuration.

The sidebar is Chainlit's built-in history, backed by its SQLAlchemy data layer. The API creates the required Chainlit tables at startup. A Chainlit thread is separate from the backend session; the metadata links them. A new Chainlit conversation creates a new backend session when its first message is sent.

## Local authentication

Chainlit uses a password callback with one configured user. Set `CHAINLIT_USERNAME` (defaults to `local`), a nonempty `CHAINLIT_PASSWORD`, and `CHAINLIT_AUTH_SECRET` in `.env`. The password and username are compared using `secrets.compare_digest`; an empty password rejects login. Chainlit uses the auth secret to sign its login token. Generate a fresh secret with `chainlit create-secret`. Protect `.env` as it contains credentials. Changing the signing secret invalidates existing login sessions.

This is basic single-operator access to the UI. FastAPI endpoints, including session and discovery endpoints, have **no authentication or per-user authorization**. The Chainlit login does not authenticate backend calls. The launcher binds services to `127.0.0.1`, but anyone with access to the local API can request sessions by ID or query inventory. Do not expose the API or UI publicly without appropriate authentication, access controls and transport security. Session IDs are not an authorization mechanism.

## Backend conversation history

For `/chat`, the backend is the source of context sent to the router and selected model:

1. A row in `orch_sessions` identifies the backend session.
2. The application loads its serialized MAF `AgentSession` from the `agent_state` JSONB column.
3. The framework's `InMemoryHistoryProvider` reads and appends `Message` objects in that session. The name describes how the provider holds the messages while in use; PostgreSQL persists the serialized session across process restarts.
4. An assistant message stores its references in message additional properties. The API saves a completed user/assistant turn in the same transaction as the state update, under a session row lock.
5. Older `orch_turns` rows are loaded when no `agent_state` exists. On the next successfully completed turn, old and new messages are saved in the serialized session; old rows are retained.

This is an application-managed MAF session for **user-visible history**. It is not a persisted harness reasoning session or a workflow checkpoint. The router receives the loaded history in its input. Client-supplied `/v1/chat/completions` messages are independent and authoritative for that endpoint; they are not appended to a server-side session.

Chainlit also persists its display transcript, steps and thread metadata for the sidebar. This is a separate representation of the conversation, and it is not the authoritative context used by the backend. Backend commit and Chainlit UI persistence are not one database transaction, so interrupted or failed requests can leave their displays out of sync. Existing backend conversations created before the Chainlit data layer was added remain available via `/sessions` and `/sessions/{id}/messages`, but are not automatically imported into the Chainlit sidebar. Deleting a Chainlit thread does not delete the backend session.

## Database objects

- `orch_sessions`: session ID, title, creation time and serialized MAF `agent_state`.
- `orch_turns`: retained legacy question, answer and references records; used as fallback when no serialized state exists.
- `users`, `threads`, `steps`, `elements`, `feedbacks`: Chainlit SQLAlchemy data layer tables. Elements require a storage provider to persist files; this application does not configure one and disables UI uploads.

The application uses `CREATE TABLE IF NOT EXISTS` and an additive `ALTER TABLE` at API startup, not a versioned migration framework. Use a dedicated application database; do not point it at another product's internal database.
