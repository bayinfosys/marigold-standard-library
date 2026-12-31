"""The database: the statements in sql/, run by name.

The files use psql's own form for a value, :'name', so a statement can
be tried as it is:

    psql "$MARIGOLD_APPLICATION_DATABASE_URL" -v collection=contracts -f sql/collection_read_stats.sql

Every value is sent as text, apart from the statement, and cast there.
"""

import os
import re

from functools import cache
from pathlib import Path

import psycopg

from psycopg.rows import dict_row

SQL = Path(__file__).parent / "sql"

UnknownLanguage = psycopg.errors.UndefinedObject


@cache
def statement(name: str) -> str:
    """A file from sql/, with its values in psycopg's form."""
    text = (SQL / f"{name}.sql").read_text()
    return re.sub(r":'(\w+)'", r"%(\1)s::text", text.replace("%", "%%"))


def connect():
    """A connection, for `async with await connect() as connection`. What
    is done in it is kept if the block ends without an error."""
    return psycopg.AsyncConnection.connect(os.environ["MARIGOLD_APPLICATION_DATABASE_URL"], row_factory=dict_row)


async def run(connection, name: str, /, **values) -> list[dict]:
    """Run one statement and return its rows."""
    values = {k: v if v is None else str(v) for k, v in values.items()}
    cursor = await connection.execute(statement(name), values)
    return await cursor.fetchall() if cursor.description else []


async def create_schema() -> None:
    async with await connect() as connection:
        await connection.execute((SQL / "schema.sql").read_text())
