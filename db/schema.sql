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
CREATE INDEX IF NOT EXISTS orch_turns_session ON orch_turns(session_id, id);
