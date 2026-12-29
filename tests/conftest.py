import os
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

URL = os.environ.get("TEST_DATABASE_URL")


@pytest.fixture
def db():
    if not URL:
        pytest.skip("TEST_DATABASE_URL not set (make test starts Postgres for you)")
    from lab import store  # needs psycopg; the agent tests do not
    with store.connect(URL) as conn:
        conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
        store.init(conn)
        yield conn
