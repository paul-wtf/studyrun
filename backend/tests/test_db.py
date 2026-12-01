import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from studyrun.config import Settings
from studyrun.db import make_engine


async def test_database_errors_leave_the_values_out(test_database):
    engine = make_engine(Settings(database_url=test_database))
    try:
        async with engine.connect() as connection:
            with pytest.raises(DBAPIError) as raised:
                await connection.execute(
                    text("SELECT CAST(:answer AS text), 1 / 0"), {"answer": "meine Antwort"}
                )
    finally:
        await engine.dispose()

    assert "meine Antwort" not in str(raised.value)
