import os

# Must be set before app modules import settings (settings loads at import time).
os.environ["DATABASE_URL"] = os.getenv(
    "TEST_DATABASE_URL", "postgresql+psycopg://flare:flare_dev@127.0.0.1:55432/flare_test"
)
os.environ["LLM_API_KEY"] = ""
os.environ["LLM_MODE"] = "heuristic"
os.environ["TWILIO_VALIDATE_SIGNATURE"] = "false"
os.environ["REVIEWER_EMAIL"] = "reviewer@test.local"
os.environ["REVIEWER_PASSWORD"] = "test-password"
os.environ["REVIEWER_TOKEN_SECRET"] = "test-secret"
os.environ["ELEVENLABS_API_KEY"] = ""

import pytest  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app import models  # noqa: E402,F401
from app.config import settings  # noqa: E402
from app.db import Base, SessionLocal, engine  # noqa: E402
from app.security import create_reviewer_token  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _schema():
    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield


@pytest.fixture(autouse=True)
def _clean_tables():
    yield
    with engine.begin() as conn:
        conn.execute(
            text(
                "TRUNCATE review_actions, incident_relations, call_sessions, incidents "
                "RESTART IDENTITY CASCADE"
            )
        )
        conn.execute(text("ALTER SEQUENCE incident_reference_seq RESTART WITH 1"))


@pytest.fixture(autouse=True)
def _reset_rate_limits():
    from app.ratelimit import limiter

    limiter.reset()
    yield
    limiter.reset()


@pytest.fixture
def db():
    with SessionLocal() as session:
        yield session


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def reviewer_token():
    return create_reviewer_token(
        settings.reviewer_email, settings.reviewer_token_secret, 3600
    )


@pytest.fixture
def auth_headers(reviewer_token):
    return {"Authorization": f"Bearer {reviewer_token}"}


def read_turn(ws):
    """Read text messages until last=true, returning the spoken text."""
    chunks = []
    while True:
        message = ws.receive_json()
        assert message["type"] == "text", message
        chunks.append(message["token"])
        if message.get("last"):
            return "".join(chunks)
