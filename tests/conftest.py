import os

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

# Point the app at a dedicated test database & Redis DB BEFORE importing app modules.
TEST_DB_NAME = "scaleurl_test"
ADMIN_DB_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+psycopg://scaleurl:scaleurl@localhost:5432/postgres",
)
os.environ["DATABASE_URL"] = (
    f"postgresql+psycopg://scaleurl:scaleurl@localhost:5432/{TEST_DB_NAME}"
)
os.environ["REDIS_URL"] = os.environ.get("REDIS_URL", "redis://localhost:6379/15")
os.environ["RATE_LIMIT_ENABLED"] = "false"

from fastapi.testclient import TestClient  # noqa: E402

from app.database import engine  # noqa: E402
from app.main import app  # noqa: E402
from app.redis_client import get_redis  # noqa: E402


@pytest.fixture(scope="session")
def setup_test_database():
    """Create a fresh Postgres test DB and run Alembic migrations on it."""
    admin_engine = create_engine(ADMIN_DB_URL, isolation_level="AUTOCOMMIT")
    with admin_engine.connect() as conn:
        conn.execute(text(f"DROP DATABASE IF EXISTS {TEST_DB_NAME} WITH (FORCE)"))
        conn.execute(text(f"CREATE DATABASE {TEST_DB_NAME}"))
    admin_engine.dispose()

    alembic_cfg = Config("alembic.ini")
    command.upgrade(alembic_cfg, "head")

    yield
    engine.dispose()
    admin_engine = create_engine(ADMIN_DB_URL, isolation_level="AUTOCOMMIT")
    with admin_engine.connect() as conn:
        conn.execute(text(f"DROP DATABASE IF EXISTS {TEST_DB_NAME} WITH (FORCE)"))
    admin_engine.dispose()


@pytest.fixture
def client(setup_test_database) -> TestClient:
    with TestClient(app) as test_client:
        return test_client


@pytest.fixture(autouse=True)
def clean_state(setup_test_database):
    """Reset Postgres rows and Redis test DB before each test so tests are independent."""
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE TABLE click_events, links RESTART IDENTITY CASCADE"))
    get_redis().flushdb()
