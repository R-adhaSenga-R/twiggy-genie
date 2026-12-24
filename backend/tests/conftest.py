import os
import socket
import threading
import time

# Set before the app is imported, so tests can never touch the development database.
os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://localhost/twiggy_test"
)

import httpx
import pytest
import uvicorn
from sqlalchemy import text

from app.db import Base, get_engine
from app.main import create_app
from app.seed import seed


@pytest.fixture(scope="session", autouse=True)
def database():
    assert "test" in get_engine().url.database, "Refusing to reset a database not named *test*"
    Base.metadata.drop_all(get_engine())
    seed()


@pytest.fixture(scope="session")
def app(database):
    return create_app()


@pytest.fixture(scope="session")
def base_url(app):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.02)
    app.state.mcp_url = f"http://127.0.0.1:{port}/mcp"
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(5)


@pytest.fixture
def new_token(base_url):
    def make(**profile) -> str:
        body = {"diet": "nonveg", "allergens": [], "city": "Bengaluru", **profile}
        response = httpx.post(f"{base_url}/api/eval/token", json=body)
        assert response.status_code == 200, response.text
        return response.json()["token"]

    return make


@pytest.fixture
def api(base_url, new_token):
    """A REST client signed in as a fresh test user."""

    def make(**profile) -> httpx.Client:
        headers = {"Authorization": f"Bearer {new_token(**profile)}"}
        return httpx.Client(base_url=f"{base_url}/api", headers=headers)

    return make


@pytest.fixture
def sql():
    def run(statement: str, **params):
        with get_engine().begin() as conn:
            result = conn.execute(text(statement), params)
            return result.fetchall() if result.returns_rows else None

    return run
