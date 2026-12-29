"""Exercise the release smoke CLI at its HTTP boundary with the active API."""

from contextlib import contextmanager
import io
import json
from pathlib import Path
import runpy
import sys
from urllib.error import HTTPError

from fastapi.testclient import TestClient
import pytest

from backend.main import app
from backend.services.modeling import contextual_mvp as mvp


SCRIPT = Path(__file__).resolve().parents[1] / ".github/scripts/smoke_backend.py"
ACTIVE_SHA256 = "5467be69b1fb20ccd7a9859b3987c56580914a15b6e1c1b6e6263adbf8a53dac"


def run_release_smoke(monkeypatch, *, expected_sha=ACTIVE_SHA256, responses=None):
    import urllib.request

    requests = []
    client = TestClient(app)

    class Response(io.BytesIO):
        def __init__(self, response):
            super().__init__(response.content)
            self.status = response.status_code
            self.headers = response.headers

    class Opener:
        @contextmanager
        def open(self, request, timeout):
            payload = json.loads(request.data) if request.data else None
            requests.append((request.full_url, payload, timeout))
            response = client.request(request.method, request.full_url,
                                      content=request.data, headers=dict(request.headers))
            if response.status_code >= 400:
                raise HTTPError(request.full_url, response.status_code,
                                response.reason_phrase, response.headers, None)
            if responses is not None and response.headers.get("content-type", "").startswith("application/json"):
                responses.append(response.json())
            yield Response(response)

    monkeypatch.setattr(urllib.request, "build_opener", lambda *_: Opener())
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), "http://testserver", "--timeout", "90",
                                     "--catalog-hero", "Dori",
                                     "--expected-artifact-sha256", expected_sha])
    runpy.run_path(str(SCRIPT), run_name="__main__")
    return requests


@pytest.fixture(autouse=True)
def default_catalog(monkeypatch):
    monkeypatch.delenv("ML2_SIMULATOR_HERO_POOL", raising=False)
    monkeypatch.delenv("ML2_DISABLED_HEROES", raising=False)
    mvp.hero_pool.cache_clear()
    mvp.load_snapshot.cache_clear()
    yield
    mvp.hero_pool.cache_clear()
    mvp.load_snapshot.cache_clear()


def test_release_smoke_exercises_dori_pick_and_ban_with_the_active_api(monkeypatch):
    requests = run_release_smoke(monkeypatch)
    posts = [(url, payload) for url, payload, _ in requests if payload]
    assert any(url.endswith("/recommend-picks") and payload.get("blue_picks") == ["Dori"]
               and payload.get("strict_turn") is True for url, payload in posts)
    assert any(url.endswith("/recommend-bans") and payload.get("blue_bans") == ["Dori"]
               and payload.get("strict_turn") is True for url, payload in posts)
    assert all(timeout == 90 for _, _, timeout in requests)


def test_release_smoke_rejects_a_backend_on_the_wrong_artifact(monkeypatch):
    with pytest.raises(AssertionError, match="artifact"):
        run_release_smoke(monkeypatch, expected_sha="0" * 64)


def test_release_smoke_validates_recommendations_containing_dori(monkeypatch, tmp_path):
    # A test-only pool makes the zero-support fallback visible without changing
    # production pool settings or historical statistics.
    pool = tmp_path / "synthetic-pool.json"
    pool.write_text(json.dumps(["Akai", "Dori"]), encoding="utf-8")
    monkeypatch.setenv("ML2_SIMULATOR_HERO_POOL", str(pool))
    responses = []

    run_release_smoke(monkeypatch, responses=responses)

    dori_rows = [row for body in responses for row in body.get("recommendations", [])
                 if row["hero"] == "Dori"]
    assert dori_rows
    assert all(row["score"] == 0 and row["evidence_source"] == "catalog_fallback"
               for row in dori_rows)
