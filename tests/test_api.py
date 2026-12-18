"""Step 5 tests: the API end to end with the sample of day 9.

Needs a trained model and a feature store until day 8:
    python scripts/build_store.py --until 8 && python scripts/train.py
Skipped automatically if they don't exist (for example, on a fresh clone).
"""
import pandas as pd
import pytest

from intrusos.config import MODELS, ROOT
from intrusos.store import STORE

SAMPLE = ROOT / "samples" / "day09_sample.csv.gz"
ready = (MODELS / "latest.txt").exists() and (STORE / "history").exists() and SAMPLE.exists()
pytestmark = pytest.mark.skipif(not ready, reason="needs models/, data/store/ (until day 8) and the sample")


@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient
    from api.main import app
    with TestClient(app) as c:
        yield c


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_score_file_finds_the_foothold(client):
    with open(SAMPLE, "rb") as f:
        r = client.post("/score/file?top_k=10", files={"file": ("day09.csv.gz", f)})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["day"] == 9
    assert body["top_computers"][0]["src_comp"] == "C17693"
    assert body["top_users"][0]["worst_src"] == "C17693"


def test_score_json(client):
    raw = pd.read_csv(SAMPLE).head(2000)
    r = client.post("/score", json={"events": raw.to_dict(orient="records"), "top_k": 5})
    assert r.status_code == 200, r.text
    assert len(r.json()["top_users"]) == 5


def test_rejects_day_already_in_memory(client):
    raw = pd.read_csv(SAMPLE).head(10).assign(time=100)      # day 1
    r = client.post("/score", json={"events": raw.to_dict(orient="records")})
    assert r.status_code == 422


def test_api_key_required_when_configured(client, monkeypatch):
    monkeypatch.setenv("API_KEY", "test-secret")
    assert client.get("/health").status_code == 200                  # always open
    assert client.get("/model-info").status_code == 401              # no key
    assert client.get("/model-info", headers={"X-API-Key": "wrong"}).status_code == 401
    assert client.get("/model-info", headers={"X-API-Key": "test-secret"}).status_code == 200