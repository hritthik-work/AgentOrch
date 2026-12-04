"""Run with TEST_DATABASE_URL against a disposable PostgreSQL database."""

import asyncio
import os
from pathlib import Path
from uuid import uuid4

import asyncpg
import pytest


@pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL"),
    reason="requires a disposable PostgreSQL database",
)
def test_chainlit_step_schema_upgrades_existing_tables():
    async def run():
        conn = await asyncpg.connect(os.environ["TEST_DATABASE_URL"])
        schema = "test_chainlit_" + uuid4().hex
        try:
            await conn.execute(f'CREATE SCHEMA "{schema}"')
            await conn.execute(f'SET search_path TO "{schema}"')
            ddl = (Path(__file__).resolve().parents[1] / "db/schema.sql").read_text()
            await conn.execute(ddl)
            thread, step = uuid4(), uuid4()
            await conn.execute('INSERT INTO threads ("id") VALUES ($1)', thread)
            await conn.execute(
                'INSERT INTO steps ("id", "name", "type", "threadId", "streaming", "output") VALUES ($1, $2, $3, $4, false, $5)',
                step,
                "old",
                "run",
                thread,
                "preserved",
            )
            await conn.execute('ALTER TABLE steps DROP COLUMN "autoCollapse"')
            await conn.execute(ddl)
            await conn.execute(ddl)
            await conn.execute(
                'UPDATE steps SET "autoCollapse" = $2 WHERE "id" = $1', step, False
            )
            row = await conn.fetchrow(
                'SELECT "output", "autoCollapse" FROM steps WHERE "id" = $1', step
            )
            assert row["output"] == "preserved" and row["autoCollapse"] is False
        finally:
            await conn.execute("SET search_path TO public")
            await conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
            await conn.close()

    asyncio.run(run())
