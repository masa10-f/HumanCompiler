# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>

"""Run migration 049 and its rollback against an isolated PostgreSQL schema."""

from collections.abc import Iterator
import os
from uuid import uuid4

import psycopg2
from psycopg2 import errors
import pytest

from tests.postgres_migration_helpers import create_supabase_objects, run_migration

pytestmark = pytest.mark.skipif(
    not os.environ.get("NOTEBOOK_TEST_POSTGRES_URL"), reason="requires test PostgreSQL"
)

MIGRATION = "049_add_agent_runs.sql"
ROLLBACK = "049_add_agent_runs_rollback.sql"
TABLES = ("agent_workers", "agent_runs", "agent_run_turns")
USER_ID, TASK_ID, TOKEN_ID, PROPOSAL_ID, FIGURE_ID = (str(uuid4()) for _ in range(5))
WORKER_ID = str(uuid4())


@pytest.fixture
def schema_only() -> Iterator[tuple]:
    # No production table is touched, even when running against an existing database.
    schema = f"agent_runs_test_{uuid4().hex}"
    connection = psycopg2.connect(os.environ["NOTEBOOK_TEST_POSTGRES_URL"])
    try:
        with connection.cursor() as cursor:
            create_supabase_objects(cursor)
            cursor.execute(f'CREATE SCHEMA "{schema}"')
            # Supabase grants new tables to these roles by default. Mirror that
            # so the privilege assertions actually exercise 049's REVOKE.
            cursor.execute(
                f'ALTER DEFAULT PRIVILEGES IN SCHEMA "{schema}" '
                "GRANT ALL ON TABLES TO anon, authenticated"
            )
            cursor.execute(f'CREATE TABLE "{schema}".users (id UUID PRIMARY KEY)')
            for table in ("tasks", "agent_tokens", "agent_proposals"):
                cursor.execute(
                    f'CREATE TABLE "{schema}".{table} (id UUID PRIMARY KEY, '
                    f'user_id UUID REFERENCES "{schema}".users(id) ON DELETE CASCADE)'
                )
            cursor.execute(
                f'CREATE TABLE "{schema}".note_attachments (id UUID PRIMARY KEY, '
                f'user_id UUID REFERENCES "{schema}".users(id) ON DELETE CASCADE, '
                "note_id UUID)"
            )
            cursor.execute(
                f'CREATE FUNCTION "{schema}".update_updated_at_column() '
                "RETURNS trigger LANGUAGE plpgsql AS "
                "'BEGIN NEW.updated_at = clock_timestamp(); RETURN NEW; END'"
            )
            cursor.execute(f'INSERT INTO "{schema}".users VALUES (%s)', (USER_ID,))
            for table, row_id in (
                ("tasks", TASK_ID),
                ("agent_tokens", TOKEN_ID),
                ("agent_proposals", PROPOSAL_ID),
                ("note_attachments", FIGURE_ID),
            ):
                cursor.execute(
                    f'INSERT INTO "{schema}".{table} (id, user_id) VALUES (%s, %s)',
                    (row_id, USER_ID),
                )
            yield cursor, schema
    finally:
        connection.rollback()
        connection.close()


@pytest.fixture
def db(schema_only: tuple) -> tuple:
    cursor, schema = schema_only
    run_migration(cursor, schema, MIGRATION)
    insert(
        cursor,
        schema,
        "agent_workers",
        id=WORKER_ID,
        user_id=USER_ID,
        token_id=TOKEN_ID,
        name="pc",
        version="1.0",
    )
    return cursor, schema


def insert(cursor, schema: str, table: str, **values) -> str:
    values = {"id": str(uuid4())} | values
    columns = ", ".join(values)
    placeholders = ", ".join(["%s"] * len(values))
    cursor.execute(
        f'INSERT INTO "{schema}".{table} ({columns}) VALUES ({placeholders})',
        list(values.values()),
    )
    return values["id"]


def insert_run(cursor, schema: str, **overrides) -> str:
    values = {
        "user_id": USER_ID,
        "worker_id": WORKER_ID,
        "workspace": "lab",
        "repo": "simulation",
        "task_id": TASK_ID,
        "proposal_id": PROPOSAL_ID,
        "title": "Run",
        "spec": "{}",
        "max_cost_usd": "10",
    }
    return insert(cursor, schema, "agent_runs", **(values | overrides))


def insert_turn(cursor, schema: str, run_id: str, **overrides) -> str:
    values = {"run_id": run_id, "user_id": USER_ID, "seq": 1, "kind": "initial"}
    return insert(cursor, schema, "agent_run_turns", **(values | overrides))


def count(cursor, schema: str, table: str) -> int:
    cursor.execute(f'SELECT count(*) FROM "{schema}".{table}')
    return cursor.fetchone()[0]


def test_migration_is_repeatable_and_has_defaults(db):
    cursor, schema = db
    run_id = insert_run(cursor, schema)
    insert_turn(cursor, schema, run_id)

    run_migration(cursor, schema, MIGRATION)

    cursor.execute(
        "SELECT status, progress, total_cost_usd, created_at IS NOT NULL "
        f'FROM "{schema}".agent_runs'
    )
    status, progress, total, created = cursor.fetchone()
    assert (status, progress, float(total), created) == ("queued", [], 0, True)
    assert count(cursor, schema, "agent_run_turns") == 1


@pytest.mark.parametrize(
    ("overrides", "error"),
    [
        ({"status": "paused"}, errors.CheckViolation),
        ({"relation": "copy"}, errors.CheckViolation),
        ({"max_cost_usd": "0"}, errors.CheckViolation),
        ({"title": ""}, errors.CheckViolation),
        # A run nobody holds a lease on would never be found to be silent.
        ({"status": "running"}, errors.CheckViolation),
        ({"worker_id": str(uuid4())}, errors.ForeignKeyViolation),
        ({"task_id": str(uuid4())}, errors.ForeignKeyViolation),
    ],
)
def test_constraints_reject_invalid_runs(db, overrides, error):
    cursor, schema = db
    cursor.execute("SAVEPOINT before_insert")
    with pytest.raises(error):
        insert_run(cursor, schema, **overrides)
    cursor.execute("ROLLBACK TO SAVEPOINT before_insert")


@pytest.mark.parametrize(
    ("overrides", "error"),
    [
        ({"seq": 0}, errors.CheckViolation),
        ({"seq": 1}, errors.UniqueViolation),
        ({"seq": 2, "kind": "retry"}, errors.CheckViolation),
        ({"seq": 2, "outcome": "ok"}, errors.CheckViolation),
        ({"seq": 2, "message": "x" * 8001}, errors.CheckViolation),
    ],
)
def test_constraints_reject_invalid_turns(db, overrides, error):
    cursor, schema = db
    run_id = insert_run(cursor, schema)
    insert_turn(cursor, schema, run_id)
    cursor.execute("SAVEPOINT before_insert")
    with pytest.raises(error):
        insert_turn(cursor, schema, run_id, **overrides)
    cursor.execute("ROLLBACK TO SAVEPOINT before_insert")


def test_a_key_and_a_worker_name_are_used_once(db):
    cursor, schema = db
    insert_run(cursor, schema, idempotency_key="k")
    insert_run(cursor, schema)
    insert_run(cursor, schema)
    cursor.execute("SAVEPOINT before_insert")
    with pytest.raises(errors.UniqueViolation):
        insert_run(cursor, schema, idempotency_key="k")
    cursor.execute("ROLLBACK TO SAVEPOINT before_insert")
    with pytest.raises(errors.UniqueViolation):
        insert(cursor, schema, "agent_workers", user_id=USER_ID, name="pc", version="1")
    cursor.execute("ROLLBACK TO SAVEPOINT before_insert")


def test_what_a_run_points_at_can_be_deleted(db):
    cursor, schema = db
    parent = insert_run(cursor, schema)
    child = insert_run(cursor, schema, parent_run_id=parent, relation="replication")
    insert_turn(cursor, schema, parent)
    cursor.execute(f'UPDATE "{schema}".note_attachments SET run_id = %s', (parent,))

    cursor.execute(f'DELETE FROM "{schema}".tasks')
    cursor.execute(f'DELETE FROM "{schema}".agent_proposals')
    cursor.execute(f'DELETE FROM "{schema}".agent_tokens')
    cursor.execute(f'DELETE FROM "{schema}".agent_runs WHERE id = %s', (parent,))

    cursor.execute(
        f'SELECT id, task_id, proposal_id, parent_run_id FROM "{schema}".agent_runs'
    )
    assert cursor.fetchall() == [(child, None, None, None)]
    assert count(cursor, schema, "agent_run_turns") == 0
    cursor.execute(f'SELECT run_id FROM "{schema}".note_attachments')
    assert cursor.fetchall() == [(None,)]
    cursor.execute(f'SELECT token_id FROM "{schema}".agent_workers')
    assert cursor.fetchall() == [(None,)]


def test_a_worker_with_runs_is_deleted_only_with_the_user(db):
    cursor, schema = db
    insert_turn(cursor, schema, insert_run(cursor, schema))
    cursor.execute("SAVEPOINT before_delete")
    with pytest.raises(errors.ForeignKeyViolation):
        cursor.execute(f'DELETE FROM "{schema}".agent_workers')
    cursor.execute("ROLLBACK TO SAVEPOINT before_delete")

    cursor.execute(f'DELETE FROM "{schema}".users')
    assert [count(cursor, schema, table) for table in TABLES] == [0, 0, 0]


def test_owner_can_read_and_nobody_can_write_through_the_user_roles(db):
    cursor, schema = db
    for name in TABLES:
        table = f'"{schema}".{name}'
        # A row in agent_runs starts a program on the user's PC.
        for privilege in ("INSERT", "UPDATE"):
            for role in ("anon", "authenticated"):
                cursor.execute(
                    "SELECT has_any_column_privilege(%s, %s, %s)",
                    (role, table, privilege),
                )
                assert cursor.fetchone()[0] is False, (name, role, privilege)
        for role in ("anon", "authenticated"):
            cursor.execute(
                "SELECT has_table_privilege(%s, %s, 'DELETE')", (role, table)
            )
            assert cursor.fetchone()[0] is False, (name, role)
        cursor.execute(
            "SELECT has_any_column_privilege('anon', %s, 'SELECT'), "
            "has_any_column_privilege('authenticated', %s, 'SELECT')",
            (table, table),
        )
        assert cursor.fetchone() == (False, True), name
        cursor.execute(
            "SELECT relrowsecurity FROM pg_class WHERE oid = %s::regclass", (table,)
        )
        assert cursor.fetchone()[0] is True
        cursor.execute(
            "SELECT policyname, cmd FROM pg_policies "
            "WHERE schemaname = %s AND tablename = %s",
            (schema, name),
        )
        assert cursor.fetchall() == [(f"{name}_own_rows", "SELECT")]

    cursor.execute(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema = %s AND table_name = 'agent_runs' "
        "AND NOT has_column_privilege('authenticated', %s, column_name, 'SELECT')",
        (schema, f'"{schema}".agent_runs'),
    )
    assert cursor.fetchall() == [("lease_id",)]


def test_updates_advance_updated_at(db):
    cursor, schema = db
    insert_run(cursor, schema)
    cursor.execute(f'UPDATE "{schema}".agent_runs SET title = %s', ("New",))
    cursor.execute(f'SELECT updated_at > created_at FROM "{schema}".agent_runs')
    assert cursor.fetchone()[0] is True


def test_the_columns_match_the_models(db):
    from humancompiler_api.models import (
        AgentRun,
        AgentRunTurn,
        AgentWorker,
    )

    cursor, schema = db
    for model in (AgentWorker, AgentRun, AgentRunTurn):
        table = model.__table__  # type: ignore[attr-defined]
        cursor.execute(
            "SELECT column_name, is_nullable = 'YES' FROM information_schema.columns "
            "WHERE table_schema = %s AND table_name = %s",
            (schema, table.name),
        )
        assert dict(cursor.fetchall()) == {
            column.name: column.nullable for column in table.columns
        }, table.name


def test_missing_earlier_migration_is_reported(schema_only):
    cursor, schema = schema_only
    cursor.execute(f'DROP TABLE "{schema}".note_attachments')
    cursor.execute("SAVEPOINT before_migration")
    with pytest.raises(errors.RaiseException, match="046_add_note_attachments"):
        run_migration(cursor, schema, MIGRATION)
    cursor.execute("ROLLBACK TO SAVEPOINT before_migration")


def test_rollback_removes_the_tables_and_keeps_the_figures(db):
    cursor, schema = db
    run_id = insert_run(cursor, schema)
    cursor.execute(f'UPDATE "{schema}".note_attachments SET run_id = %s', (run_id,))

    run_migration(cursor, schema, ROLLBACK)
    run_migration(cursor, schema, ROLLBACK)

    for table in TABLES:
        cursor.execute("SELECT to_regclass(%s)", (f'"{schema}".{table}',))
        assert cursor.fetchone() == (None,)
    assert count(cursor, schema, "note_attachments") == 1
    # And the migration can be applied again.
    run_migration(cursor, schema, MIGRATION)
