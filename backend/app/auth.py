from __future__ import annotations

import hmac
import math
import threading
import time
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field

from .config import Settings, get_settings

SESSION_COOKIE_NAME = "xdl_session"
JWT_ALGORITHM = "HS256"

# Hash ficticio para igualar el tiempo de respuesta cuando el usuario no coincide
_DUMMY_BCRYPT_HASH = bcrypt.hashpw(b"dummy-constant-time-guard", bcrypt.gensalt(rounds=12))


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=128)
    password: str = Field(..., min_length=1, max_length=256)
    remember: bool = False


class AuthStatusResponse(BaseModel):
    authenticated: bool
    username: str


class LoginRateLimiter:
    """Limitador de intentos fallidos en memoria por IP (ventana deslizante)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._failures: dict[str, list[float]] = {}

    def _prune(self, now: float, window_seconds: float) -> None:
        cutoff = now - window_seconds
        expired_ips = []
        for ip, timestamps in self._failures.items():
            kept = [ts for ts in timestamps if ts > cutoff]
            if kept:
                self._failures[ip] = kept
            else:
                expired_ips.append(ip)
        for ip in expired_ips:
            del self._failures[ip]

    def check_allowed(self, ip: str, max_attempts: int, window_minutes: int) -> int:
        """Devuelve 0 si puede intentar, o los segundos restantes de bloqueo."""
        now = time.monotonic()
        window_seconds = window_minutes * 60.0
        with self._lock:
            self._prune(now, window_seconds)
            attempts = self._failures.get(ip, [])
            if len(attempts) >= max_attempts:
                oldest = attempts[0]
                retry_after = max(1, math.ceil((oldest + window_seconds) - now))
                return retry_after
            return 0

    def record_failure(self, ip: str, window_minutes: int) -> None:
        now = time.monotonic()
        window_seconds = window_minutes * 60.0
        with self._lock:
            self._prune(now, window_seconds)
            self._failures.setdefault(ip, []).append(now)

    def clear_ip(self, ip: str) -> None:
        with self._lock:
            self._failures.pop(ip, None)


rate_limiter = LoginRateLimiter()
router = APIRouter(prefix="/api/auth", tags=["auth"])


def get_client_ip(request: Request) -> str:
    """Obtiene la IP real considerando Cloudflare Tunnel (CF-Connecting-IP)."""
    cf_ip = request.headers.get("cf-connecting-ip")
    if cf_ip:
        return cf_ip.strip()

    xff = request.headers.get("x-forwarded-for")
    if xff:
        return xff.split(",")[0].strip()

    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def should_use_secure_cookie(request: Request, settings: Settings) -> bool:
    mode = settings.cookie_secure.strip().lower()
    if mode in ("true", "1", "yes"):
        return True
    if mode in ("false", "0", "no"):
        return False

    # Modo "auto": activa Secure cuando viaja sobre HTTPS o detrás de Cloudflare Tunnel
    if request.url.scheme == "https":
        return True
    if request.headers.get("x-forwarded-proto", "").lower() == "https":
        return True
    if '"https"' in request.headers.get("cf-visitor", "").lower():
        return True
    return False


def verify_csrf_header(request: Request) -> None:
    """Exige cabecera personalizada en peticiones que mutan estado para bloquear CSRF."""
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        xrw = request.headers.get("x-requested-with", "")
        if xrw.lower() != "xmlhttprequest":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Solicitud bloqueada por protección CSRF (falta cabecera X-Requested-With).",
            )


def create_session_token(username: str, hours: int, secret: str) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": username,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=hours)).timestamp()),
    }
    return jwt.encode(payload, secret, algorithm=JWT_ALGORITHM)


def require_auth(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> str:
    """Dependencia que protege todos los endpoints privados."""
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        verify_csrf_header(request)

    token = request.cookies.get(SESSION_COOKIE_NAME)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="No has iniciado sesión.",
        )

    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[JWT_ALGORITHM])
        sub = payload.get("sub")
        if not isinstance(sub, str) or not hmac.compare_digest(
            sub.encode("utf-8"), settings.admin_username.encode("utf-8")
        ):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Sesión inválida.",
            )
        return sub
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Tu sesión ha expirado. Inicia sesión nuevamente.",
        ) from exc
    except jwt.InvalidTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token de sesión inválido.",
        ) from exc


@router.post("/login", response_model=AuthStatusResponse)
def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    settings: Settings = Depends(get_settings),
) -> AuthStatusResponse:
    verify_csrf_header(request)
    client_ip = get_client_ip(request)

    retry_after = rate_limiter.check_allowed(
        client_ip,
        max_attempts=settings.login_max_attempts,
        window_minutes=settings.login_window_minutes,
    )
    if retry_after > 0:
        minutes_left = max(1, math.ceil(retry_after / 60))
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Demasiados intentos fallidos. Espera aprox. {minutes_left} min antes de reintentar.",
            headers={"Retry-After": str(retry_after)},
        )

    username_ok = hmac.compare_digest(
        body.username.strip().encode("utf-8"),
        settings.admin_username.strip().encode("utf-8"),
    )
    target_hash = settings.password_hash_bytes if username_ok else _DUMMY_BCRYPT_HASH
    password_ok = bcrypt.checkpw(body.password.encode("utf-8"), target_hash)

    if not (username_ok and password_ok):
        rate_limiter.record_failure(client_ip, window_minutes=settings.login_window_minutes)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Usuario o contraseña incorrectos.",
        )

    rate_limiter.clear_ip(client_ip)
    hours = settings.jwt_remember_hours if body.remember else settings.jwt_expire_hours
    token = create_session_token(settings.admin_username, hours=hours, secret=settings.jwt_secret)

    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=hours * 3600,
        httponly=True,
        secure=should_use_secure_cookie(request, settings),
        samesite="strict",
        path="/",
    )
    return AuthStatusResponse(authenticated=True, username=settings.admin_username)


@router.post("/logout")
def logout(
    request: Request,
    response: Response,
    settings: Settings = Depends(get_settings),
) -> dict[str, bool]:
    verify_csrf_header(request)
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        httponly=True,
        secure=should_use_secure_cookie(request, settings),
        samesite="strict",
        path="/",
    )
    return {"ok": True}


@router.get("/me", response_model=AuthStatusResponse)
def me(username: str = Depends(require_auth)) -> AuthStatusResponse:
    return AuthStatusResponse(authenticated=True, username=username)
