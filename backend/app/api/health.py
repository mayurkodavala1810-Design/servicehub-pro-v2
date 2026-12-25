"""Operational endpoints (unversioned): liveness and readiness."""

import logging

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db.session import get_db

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/health", tags=["health"])


class LiveResponse(BaseModel):
    status: str


class ReadyResponse(BaseModel):
    status: str
    checks: dict[str, str]


@router.get("/live", response_model=LiveResponse)
def live() -> LiveResponse:
    """Process is up. Does not touch dependencies."""
    return LiveResponse(status="ok")


@router.get("/ready", response_model=ReadyResponse, responses={503: {"model": ReadyResponse}})
def ready(db: Session = Depends(get_db)) -> ReadyResponse | JSONResponse:
    """Service can take traffic: the database answers a trivial query."""
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        # Details go to the log, never to the caller.
        logger.exception("readiness check failed: database")
        return JSONResponse(
            status_code=503,
            content=ReadyResponse(status="unavailable", checks={"database": "down"}).model_dump(),
        )
    return ReadyResponse(status="ok", checks={"database": "up"})
