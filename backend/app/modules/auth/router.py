from fastapi import APIRouter, Depends, Response
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.core.logging import request_id_ctx
from app.db.session import get_db
from app.modules.auth import service
from app.modules.auth.dependencies import Principal, get_principal
from app.modules.auth.schemas import (
    LoginRequest,
    MeResponse,
    RefreshRequest,
    RegisterRequest,
    TokenResponse,
)
from app.modules.auth.service import AuthError

router = APIRouter(prefix="/auth", tags=["auth"])


def auth_error_response(exc: AuthError) -> JSONResponse:
    headers = {"WWW-Authenticate": "Bearer"} if exc.status_code == 401 else None
    return JSONResponse(
        status_code=exc.status_code,
        headers=headers,
        content={
            "error": {
                "code": exc.code,
                "message": exc.message,
                "request_id": request_id_ctx.get(),
            }
        },
    )


@router.post("/register", response_model=MeResponse, status_code=201)
def register(data: RegisterRequest, db: Session = Depends(get_db)) -> MeResponse:
    """Self-service signup. Always creates a CUSTOMER; staff are created by admins."""
    user = service.register_customer(db, data)
    return MeResponse(
        id=user.id, email=user.email, full_name=user.full_name, role="CUSTOMER", tenant_id=None
    )


@router.post("/login", response_model=TokenResponse)
def login(data: LoginRequest, db: Session = Depends(get_db)) -> TokenResponse:
    return service.login(db, data)


@router.post("/refresh", response_model=TokenResponse)
def refresh(data: RefreshRequest, db: Session = Depends(get_db)) -> TokenResponse:
    return service.refresh(db, data.refresh_token)


@router.post("/logout", status_code=204)
def logout(data: RefreshRequest, db: Session = Depends(get_db)) -> Response:
    service.logout(db, data.refresh_token)
    return Response(status_code=204)


@router.get("/me", response_model=MeResponse)
def me(principal: Principal = Depends(get_principal)) -> MeResponse:
    return MeResponse(
        id=principal.user_id,
        email=principal.email,
        full_name=principal.full_name,
        role=principal.role.value,
        tenant_id=principal.tenant_id,
    )
