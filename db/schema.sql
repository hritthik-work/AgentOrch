CREATE TABLE IF NOT EXISTS orch_sessions (
    id uuid PRIMARY KEY,
    title text NOT NULL,
    created_at timestamptz DEFAULT now() NOT NULL
);
CREATE TABLE IF NOT EXISTS orch_turns (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    session_id uuid NOT NULL REFERENCES orch_sessions(id),
    question text NOT NULL,
    answer text NOT NULL,
    refs jsonb NOT NULL
);
ALTER TABLE orch_sessions ADD COLUMN IF NOT EXISTS agent_state jsonb;
CREATE INDEX IF NOT EXISTS orch_turns_session ON orch_turns(session_id, id);

-- Chainlit's SQLAlchemy data layer tables.
CREATE TABLE IF NOT EXISTS users (
    "id" uuid PRIMARY KEY, "identifier" text NOT NULL UNIQUE,
    "metadata" jsonb NOT NULL, "createdAt" text
);
CREATE TABLE IF NOT EXISTS threads (
    "id" uuid PRIMARY KEY, "createdAt" text, "name" text,
    "userId" uuid REFERENCES users("id") ON DELETE CASCADE,
    "userIdentifier" text, "tags" text[], "metadata" jsonb
);
CREATE TABLE IF NOT EXISTS steps (
    "id" uuid PRIMARY KEY, "name" text NOT NULL, "type" text NOT NULL,
    "threadId" uuid NOT NULL REFERENCES threads("id") ON DELETE CASCADE,
    "parentId" uuid, "streaming" boolean NOT NULL, "waitForAnswer" boolean,
    "isError" boolean, "metadata" jsonb, "tags" text[], "input" text,
    "output" text, "createdAt" text, "command" text, "start" text, "end" text,
    "generation" jsonb, "showInput" text, "language" text, "indent" int,
    "defaultOpen" boolean, "autoCollapse" boolean, "modes" jsonb
);
ALTER TABLE steps ADD COLUMN IF NOT EXISTS "autoCollapse" boolean;
CREATE TABLE IF NOT EXISTS elements (
    "id" uuid PRIMARY KEY, "threadId" uuid REFERENCES threads("id") ON DELETE CASCADE,
    "type" text, "url" text, "chainlitKey" text, "name" text NOT NULL,
    "display" text, "objectKey" text, "size" text, "page" int, "language" text,
    "forId" uuid, "mime" text, "props" jsonb
);
CREATE TABLE IF NOT EXISTS feedbacks (
    "id" uuid PRIMARY KEY, "forId" uuid NOT NULL,
    "threadId" uuid NOT NULL REFERENCES threads("id") ON DELETE CASCADE,
    "value" int NOT NULL, "comment" text
);
