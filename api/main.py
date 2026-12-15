"""Step 5: scoring API.
    GET  /health       is the service up, which model is loaded
    GET  /model-info   metadata of the model version in use
    POST /score        JSON body with raw LANL events of one day -> ranked users and computers
    POST /score/file   same, uploading a CSV / CSV.GZ file with the raw events
The API only scores: it never trains and never changes the feature store (the worker does).
Run locally (from the project root):  uvicorn api.main:app --reload
Interactive docs: http://127.0.0.1:8000/docs
"""
import io
import os
import secrets
from contextlib import asynccontextmanager
from typing import Literal

import pandas as pd
from fastapi import Depends, FastAPI, File, HTTPException, Query, Security, UploadFile
from fastapi.security import APIKeyHeader
from pydantic import BaseModel, Field

from intrusos.detector import Detector
from intrusos.ingest import RAW_COLUMNS, aggregate_uds, clean_events, user_day_metrics
from intrusos.store import FeatureStore

state = {}


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Load the model and the memory once, when the server starts."""
    state["detector"] = Detector.latest()
    state["store"] = FeatureStore()
    yield
    state.clear()


app = FastAPI(title="Network incidents: lateral movement scoring API", version="1.0", lifespan=lifespan)

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def require_api_key(key: str | None = Security(api_key_header)):
    """Every call except /health must send the header X-API-Key.
    The expected key comes from the environment variable API_KEY (a secret in Azure).
    If API_KEY is not set (local runs, tests), the API stays open."""
    expected = os.environ.get("API_KEY")
    if not expected:
        return
    if key is None or not secrets.compare_digest(key, expected):
        raise HTTPException(401, "Missing or invalid API key (header X-API-Key)")

protected = [Depends(require_api_key)]

class Event(BaseModel):
    """One raw authentication event, LANL format."""
    time: int = Field(..., description="seconds since the start of the dataset")
    src_user: str
    dst_user: str
    src_comp: str
    dst_comp: str
    auth_type: str
    logon_type: str
    orientation: str
    success: str = Field(..., description="'Success' or 'Fail'")


class ScoreRequest(BaseModel):
    events: list[Event]
    rule: Literal["max", "mean"] = "max"
    top_k: int = Field(20, ge=1, le=1000)


@app.get("/health")
def health():
    det = state["detector"]
    return {"status": "ok", "model_version": det.meta["version"],
            "memory_until_day": state["store"].last_day}


@app.get("/model-info", dependencies=protected)
def model_info():
    return state["detector"].meta


def _score(raw: pd.DataFrame, rule: str, top_k: int) -> dict:
    try:
        events = clean_events(raw)
    except ValueError as e:
        raise HTTPException(422, str(e))
    if events.empty:
        raise HTTPException(422, "No user access attempts left after cleaning")
    days = events["day"].unique()
    if len(days) != 1:
        raise HTTPException(422, f"Send the events of one day at a time (got days {sorted(days.tolist())})")
    day = int(days[0])

    store, det = state["store"], state["detector"]
    if day <= store.last_day:
        raise HTTPException(422, f"Day {day} is already in the model's memory (until day {store.last_day})")

    uds_day, udm_day = aggregate_uds(events), user_day_metrics(events)
    fu, fs = store.features_for_day(uds_day, udm_day, day)
    users, computers = det.score(fu, fs, uds_day, rule=rule)

    def records(df: pd.DataFrame) -> list:
        df = df.round(4).astype(object)
        return df.where(df.notna(), None).to_dict(orient="records")   # NaN is not valid JSON

    user_cols = ["rank_in_day", "user", "combined", "user_pct", "src_pct", "worst_src", "user_alert"]
    src_cols = ["rank_in_day", "src_comp", "score", "src_alert", "n_users_ntlm", "n_new_users_ntlm",
                "n_new_dst_ntlm"]
    return {
        "day": day,
        "model_version": det.meta["version"],
        "rule": rule,
        "events_received": len(raw),
        "access_attempts": len(events),
        "users": int(events["user"].nunique()),
        "user_alerts": int(users["user_alert"].sum()),
        "computer_alerts": int(computers["src_alert"].sum()),
        "warning": None if day == store.last_day + 1 else
        f"Memory ends on day {store.last_day}: days in between are missing, novelty features may be inflated",
        "top_users": records(users.head(top_k)[user_cols]),
        "top_computers": records(computers.head(top_k)[src_cols]),
    }


@app.post("/score", dependencies=protected)
def score(req: ScoreRequest):
    raw = pd.DataFrame([e.model_dump() for e in req.events], columns=RAW_COLUMNS)
    return _score(raw, req.rule, req.top_k)


@app.post("/score/file", dependencies=protected)
async def score_file(file: UploadFile = File(...), rule: Literal["max", "mean"] = Query("max"),
                     top_k: int = Query(20, ge=1, le=1000)):
    content = await file.read()
    compression = "gzip" if file.filename.endswith(".gz") else None
    raw = pd.read_csv(io.BytesIO(content), compression=compression)
    return _score(raw, rule, top_k)