from __future__ import annotations

import base64
import logging
import tempfile
from functools import lru_cache
from pathlib import Path

import bcrypt
from pydantic import Field, PrivateAttr
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger("x_downloader.config")

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent


def _resolve_env_files() -> tuple[str, ...]:
    candidates = [
        PROJECT_ROOT / ".env",
        BACKEND_DIR / ".env",
        Path(".env"),
    ]
    return tuple(str(p) for p in candidates if p.is_file())


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_resolve_env_files() or (".env",),
        env_file_encoding="utf-8",
        populate_by_name=True,
        extra="ignore",
    )

    app_port: int = Field(default=8095, alias="APP_PORT")
    bind_host: str = Field(default="0.0.0.0", alias="BIND_HOST")

    admin_username: str = Field(default="admin", alias="ADMIN_USERNAME")
    admin_password: str = Field(default="", alias="ADMIN_PASSWORD")
    admin_password_hash: str = Field(default="", alias="ADMIN_PASSWORD_HASH")

    jwt_secret: str = Field(default="", alias="JWT_SECRET")
    jwt_expire_hours: int = Field(default=168, alias="JWT_EXPIRE_HOURS")
    jwt_remember_hours: int = Field(default=720, alias="JWT_REMEMBER_HOURS")

    cookie_secure: str = Field(default="auto", alias="COOKIE_SECURE")

    login_max_attempts: int = Field(default=5, alias="LOGIN_MAX_ATTEMPTS")
    login_window_minutes: int = Field(default=15, alias="LOGIN_WINDOW_MINUTES")

    max_concurrent_downloads: int = Field(default=2, alias="MAX_CONCURRENT_DOWNLOADS")
    job_ttl_minutes: int = Field(default=15, alias="JOB_TTL_MINUTES")

    data_dir: Path = Field(default=PROJECT_ROOT / "data", alias="DATA_DIR")
    temp_dir: Path = Field(
        default=Path(tempfile.gettempdir()) / "x-downloader-jobs",
        alias="TEMP_DIR",
    )
    frontend_dist_dir: Path = Field(
        default=PROJECT_ROOT / "frontend" / "dist",
        alias="FRONTEND_DIST_DIR",
    )

    _resolved_password_hash: bytes = PrivateAttr(default=b"")

    def initialize_security(self) -> None:
        if not self.admin_username.strip():
            raise RuntimeError("ADMIN_USERNAME no puede estar vacío en .env")

        if not self.jwt_secret or len(self.jwt_secret.strip()) < 24:
            raise RuntimeError(
                "JWT_SECRET debe estar configurado en .env con al menos 24 caracteres."
            )

        if "cambia_este_secreto" in self.jwt_secret:
            logger.warning(
                "Estás usando el JWT_SECRET de ejemplo. Cámbialo en tu archivo .env antes de exponer en producción."
            )

        raw_hash = self.admin_password_hash.strip()
        if raw_hash:
            if raw_hash.startswith("b64:"):
                decoded = base64.b64decode(raw_hash[4:].encode("ascii"))
                self._resolved_password_hash = decoded
            else:
                self._resolved_password_hash = raw_hash.encode("utf-8")

            if not self._resolved_password_hash.startswith((b"$2a$", b"$2b$", b"$2y$")):
                raise RuntimeError(
                    "ADMIN_PASSWORD_HASH no tiene un formato bcrypt válido. "
                    "Usa 'python -m app.cli hash-password' para generarlo."
                )
        elif self.admin_password:
            self._resolved_password_hash = bcrypt.hashpw(
                self.admin_password.encode("utf-8"),
                bcrypt.gensalt(rounds=12),
            )
        else:
            raise RuntimeError(
                "Debes configurar ADMIN_PASSWORD_HASH o ADMIN_PASSWORD en tu archivo .env."
            )

        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.temp_dir.mkdir(parents=True, exist_ok=True)

    @property
    def password_hash_bytes(self) -> bytes:
        if not self._resolved_password_hash:
            self.initialize_security()
        return self._resolved_password_hash

    @property
    def cookies_file_path(self) -> Path:
        return self.data_dir / "cookies.txt"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    settings = Settings()
    settings.initialize_security()
    return settings
