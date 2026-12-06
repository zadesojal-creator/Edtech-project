import json
from typing import Callable
import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.core.database import Base, get_db
from app.core.resilience import api_response_cache
from app.main import app
from app.models import entities  # noqa: F401
from app.seed.demo_data import seed_demo_data


@pytest.fixture()
def test_db(tmp_path):
    db_file = tmp_path / "test_skillbridge.db"
    engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(engine, "connect")
    def _pragma(dbapi_connection, _record):
        cur = dbapi_connection.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    db = TestingSessionLocal()
    seed_demo_data(db)
    db.close()

    api_response_cache.clear()
    yield TestingSessionLocal, engine
    engine.dispose()


@pytest.fixture()
def client(test_db):
    TestingSessionLocal, _ = test_db

    def _override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def build_mock_client(handler: Callable[[httpx.Request], httpx.Response]) -> httpx.AsyncClient:
    transport = httpx.MockTransport(handler)
    return httpx.AsyncClient(transport=transport, timeout=5.0)


def auth_headers_for(client: TestClient, email: str, password: str = "DemoPass123!") -> dict[str, str]:
    resp = client.post("/api/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def default_mock_handler(
    ownership_token: str | None = None,
    github_timeout: bool = False,
    codeforces_ratelimit: bool = False,
) -> Callable[[httpx.Request], httpx.Response]:
    def _handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        path = request.url.path

        if "api.github.com" in url:
            if github_timeout:
                raise httpx.ReadTimeout("Simulated GitHub timeout", request=request)
            if path.endswith("/repos"):
                return httpx.Response(
                    200,
                    json=[
                        {
                            "name": f"project-{i}",
                            "fork": False,
                            "language": "Python" if i % 2 == 0 else "TypeScript",
                            "stargazers_count": 4,
                            "size": 120,
                            "description": f"Original project {i}",
                            "html_url": f"https://github.com/alice/project-{i}",
                            "pushed_at": "2026-11-25T10:00:00Z",
                            "created_at": f"2026-0{i}-10T10:00:00Z",
                        }
                        for i in range(1, 7)
                    ],
                )
            if path.endswith("/events/public"):
                return httpx.Response(
                    200,
                    json=[{"type": "PushEvent"} for _ in range(18)],
                )
            if path.endswith("/readme"):
                import base64

                txt = "# Project\nDetailed setup, architecture, and tests."
                return httpx.Response(
                    200,
                    json={"content": base64.b64encode(txt.encode()).decode()},
                )
            if path.endswith("/contents"):
                return httpx.Response(
                    200,
                    json=[
                        {"name": "README.md"},
                        {"name": "tests"},
                        {"name": "requirements.txt"},
                        {"name": ".github"},
                        {"name": "LICENSE"},
                    ],
                )
            bio = f"CS student {ownership_token}" if ownership_token else "CS student"
            return httpx.Response(
                200,
                json={
                    "login": "alice",
                    "name": "Alice",
                    "bio": bio,
                    "blog": "",
                    "public_repos": 6,
                    "followers": 15,
                    "created_at": "2023-01-01T00:00:00Z",
                },
            )

        if "codeforces.com/api/" in url:
            if codeforces_ratelimit:
                return httpx.Response(429, headers={"Retry-After": "0"}, text="Rate limited")
            if "user.info" in url:
                return httpx.Response(
                    200,
                    json={
                        "status": "OK",
                        "result": [
                            {
                                "handle": "alice_cf",
                                "rating": 1650,
                                "maxRating": 1700,
                                "rank": "expert",
                                "firstName": f"Alice {ownership_token or ''}".strip(),
                                "lastName": "Dev",
                            }
                        ],
                    },
                )
            if "user.rating" in url:
                return httpx.Response(
                    200,
                    json={
                        "status": "OK",
                        "result": [
                            {"contestId": i, "oldRating": 1400 + i * 20, "newRating": 1420 + i * 20}
                            for i in range(12)
                        ],
                    },
                )
            if "user.status" in url:
                import time

                now_ts = int(time.time()) - 86400
                return httpx.Response(
                    200,
                    json={
                        "status": "OK",
                        "result": [
                            {
                                "creationTimeSeconds": now_ts - i * 86400,
                                "verdict": "OK",
                                "problem": {"contestId": 1900 + i, "index": "C", "rating": 1500},
                            }
                            for i in range(25)
                        ],
                    },
                )

        if "leetcode.com" in url:
            return httpx.Response(403, text="Cloudflare restricted")

        if "kaggle.com" in url:
            return httpx.Response(200, text="<html><title>Kaggle Profile</title></html>")

        return httpx.Response(200, text="<html><title>Portfolio</title></html>")

    return _handler
