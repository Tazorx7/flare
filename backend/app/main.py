from __future__ import annotations

import logging
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.api import auth, incidents
from app.voice import relay, twilio

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

app = FastAPI(title="Flare", version="0.1.0")
app.include_router(twilio.router)
app.include_router(relay.router)
app.include_router(auth.router)
app.include_router(incidents.router)


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


# Built reviewer UI is served at /review (HashRouter-style state, no server routing needed).
_frontend_dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if _frontend_dist.is_dir():
    app.mount("/review", StaticFiles(directory=str(_frontend_dist), html=True), name="review")
