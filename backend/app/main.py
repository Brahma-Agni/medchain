"""Health API for the local synthetic-data simulation."""

from functools import lru_cache

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pymongo import MongoClient

from app.api import router as api_router

from app.core.config import (
    MONGODB_SERVER_SELECTION_TIMEOUT_MS,
    MONGODB_URL,
    WEB_ORIGIN,
    validate_web_origin,
)

app = FastAPI(title="MedChain API", version="0.4.0")
app.include_router(api_router)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[validate_web_origin(WEB_ORIGIN)],
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT"],
    allow_headers=["Accept", "Authorization", "Content-Type"],
)


@lru_cache(maxsize=1)
def get_mongo_client() -> MongoClient:
    return MongoClient(
        MONGODB_URL,
        serverSelectionTimeoutMS=MONGODB_SERVER_SELECTION_TIMEOUT_MS,
        tz_aware=True,
    )


@app.get("/health")
def health() -> dict[str, str]:
    """Report process liveness without exposing runtime configuration."""
    return {"status": "ok"}


@app.get("/health/ready")
def readiness() -> dict[str, str]:
    """Report readiness only when MongoDB answers a ping."""
    try:
        get_mongo_client().admin.command("ping")
    except Exception:
        raise HTTPException(status_code=503, detail="Service unavailable") from None
    return {"status": "ready"}
