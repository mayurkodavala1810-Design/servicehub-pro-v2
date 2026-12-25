"""Versioned API root. Module routers are included here as they are built."""

from fastapi import APIRouter

from app.modules.auth.router import router as auth_router

api_v1_router = APIRouter()
api_v1_router.include_router(auth_router)
