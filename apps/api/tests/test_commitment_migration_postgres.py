# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2024-2026 Masato Fukushima <masa1063fuk@gmail.com>
#
# This file is part of HumanCompiler.
# For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

"""Run migration 050 and its rollback against an isolated PostgreSQL schema."""

from collections.abc import Iterator
import os
from uuid import uuid4

import psycopg2
from psycopg2 import errors
import pytest

from tests.postgres_migration_helpers import run_migration

pytestmark = pytest.mark.skipif(
    not os.environ.get("NOTEBOOK_TEST_POSTGRES_URL"), reason="requires test PostgreSQL"
)

MIGRATION = "050_add_commitment.sql"
ROLLBACK = "050_add_commitment_rollback.sql"


@pytest.fixture
def db() -> Iterator[tuple]:
    # No production table is touched, even when running against an existing database.
    schema = f"commitment_test_{uuid4().hex}"
    connection = psycopg2.connect(os.environ["NOTEBOOK_TEST_POSTGRES_URL"])
    try:
        with connection.cursor() as cursor:
            cursor.execute(f'CREATE SCHEMA "{schema}"')
            for table in ("goals", "tasks"):
                cursor.execute(f'CREATE TABLE "{schema}".{table} (id INT PRIMARY KEY)')
                cursor.execute(f'INSERT INTO "{schema}".{table} VALUES (1)')
            yield cursor, schema
    finally:
        connection.rollback()
        connection.close()


@pytest.mark.parametrize("table", ["goals", "tasks"])
def test_050_makes_existing_rows_required_and_applies_twice(db, table):
    cursor, schema = db
    run_migration(cursor, schema, MIGRATION)
    cursor.execute(f"UPDATE \"{schema}\".{table} SET commitment = 'stretch'")
    cursor.execute(f'INSERT INTO "{schema}".{table} (id) VALUES (2)')
    run_migration(cursor, schema, MIGRATION)

    cursor.execute(f'SELECT commitment FROM "{schema}".{table} ORDER BY id')
    assert cursor.fetchall() == [("stretch",), ("required",)]


@pytest.mark.parametrize("table", ["goals", "tasks"])
def test_050_rejects_unknown_values(db, table):
    cursor, schema = db
    run_migration(cursor, schema, MIGRATION)
    with pytest.raises(errors.CheckViolation):
        cursor.execute(f"UPDATE \"{schema}\".{table} SET commitment = 'maybe'")


def test_050_rollback_drops_the_columns(db):
    cursor, schema = db
    run_migration(cursor, schema, MIGRATION)
    run_migration(cursor, schema, ROLLBACK)
    cursor.execute(
        "SELECT count(*) FROM information_schema.columns "
        "WHERE table_schema = %s AND column_name = 'commitment'",
        (schema,),
    )
    assert cursor.fetchone() == (0,)
