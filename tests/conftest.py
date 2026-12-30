import os

import pytest
from sqlalchemy import create_engine, text

# Point the app at a dedicated test database BEFORE importing any app modules.
TEST_DB_NAME = "scaleurl_test"
ADMIN_DB_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+psycopg://scaleurl:scaleurl@localhost:5432/postgres",
)
os.environ["DATABASE_URL"] = (
    f"postgresql+psycopg://scaleurl:scaleurl@localhost:5432/{TEST_DB_NAME}"
)

from fastapi.testclient import TestClient  # noqa: E402

from app.database import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(scope="session")
def setup_test_database():
    """Create a fresh Postgres test database for the test session, drop it afterwards."""
    admin_engine = create_engine(ADMIN_DB_URL, isolation_level="AUTOCOMMIT")
    with admin_engine.connect() as conn:
        conn.execute(text(f"DROP DATABASE IF EXISTS {TEST_DB_NAME} WITH (FORCE)"))
        conn.execute(text(f"CREATE DATABASE {TEST_DB_NAME}"))
    admin_engine.dispose()

    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)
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
def clean_tables(setup_test_database):
    """Reset rows and ID sequence before each test so tests are independent."""
    with SessionLocal() as session:
        session.execute(text("TRUNCATE TABLE links RESTART IDENTITY"))
        session.commit()
