from __future__ import annotations

import asyncio
import contextlib
import shutil
from contextlib import asynccontextmanager
from typing import Any

import yt_dlp
from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field

from .auth import require_auth, router as auth_router
from .config import Settings, get_settings
from .extractor import (
    ExtractionError,
    extract_tweet_videos,
    inspect_cookies_file,
    save_cookies_content,
)
from .jobs import JobManager


class VideoInfoRequest(BaseModel):
    url: str = Field(..., min_length=5, max_length=1024)


class CreateJobRequest(BaseModel):
    url: str = Field(..., min_length=5, max_length=1024)
    playlist_index: int = Field(default=1, ge=1, le=20)
    quality_id: str = Field(default="best", max_length=64)
    format_selector: str = Field(..., min_length=1, max_length=160)
    is_audio_only: bool = False
    use_cookies: bool = False
    author_handle: str = Field(default="x", max_length=64)


class SaveCookiesRequest(BaseModel):
    content: str = Field(..., min_length=10, max_length=500_000)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    job_manager = JobManager(settings)
    app.state.job_manager = job_manager

    async def periodic_cleanup() -> None:
        while True:
            await asyncio.sleep(60)
            job_manager.cleanup_expired_jobs()

    cleanup_task = asyncio.create_task(periodic_cleanup())
    try:
        yield
    finally:
        cleanup_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await cleanup_task
        job_manager.shutdown()


app = FastAPI(
    title="X-Downloader Privado",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    lifespan=lifespan,
)


@app.middleware("http")
async def security_headers_middleware(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Robots-Tag"] = "noindex, nofollow, noarchive"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    # Evita filtrar tu subdominio privado al cargar miniaturas desde pbs.twimg.com
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@app.get("/robots.txt", response_class=PlainTextResponse)
def robots_txt() -> str:
    return "User-agent: *\nDisallow: /\n"


@app.get("/api/health")
def health_check() -> dict[str, str]:
    return {"status": "ok"}


app.include_router(auth_router)


@app.get("/api/system/info")
def system_info(
    _user: str = Depends(require_auth),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    cookies_meta = inspect_cookies_file(settings.cookies_file_path)
    return {
        "ytdlp_version": yt_dlp.version.__version__,
        "ffmpeg_available": shutil.which("ffmpeg") is not None,
        "cookies": cookies_meta,
    }


@app.post("/api/video/info")
async def get_video_info(
    body: VideoInfoRequest,
    _user: str = Depends(require_auth),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    try:
        return await asyncio.to_thread(extract_tweet_videos, body.url, settings)
    except ExtractionError as exc:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"detail": exc.message, "needs_cookies": exc.needs_cookies},
        )


@app.post("/api/video/jobs")
def create_download_job(
    body: CreateJobRequest,
    request: Request,
    _user: str = Depends(require_auth),
) -> dict[str, Any]:
    job_manager: JobManager = request.app.state.job_manager
    try:
        job = job_manager.create_job(
            raw_url=body.url,
            playlist_index=body.playlist_index,
            quality_id=body.quality_id,
            format_selector=body.format_selector,
            is_audio_only=body.is_audio_only,
            use_cookies=body.use_cookies,
            author_handle=body.author_handle,
        )
        return job.to_dict()
    except (ExtractionError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@app.get("/api/video/jobs/{job_id}")
def get_download_job(
    job_id: str,
    request: Request,
    _user: str = Depends(require_auth),
) -> dict[str, Any]:
    job_manager: JobManager = request.app.state.job_manager
    job = job_manager.get_job(job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="La tarea de descarga no existe o ya expiró.",
        )
    return job.to_dict()


@app.get("/api/video/jobs/{job_id}/file")
def download_job_file(
    job_id: str,
    request: Request,
    _user: str = Depends(require_auth),
) -> FileResponse:
    job_manager: JobManager = request.app.state.job_manager
    job = job_manager.get_job(job_id)
    if not job or job.status != "ready" or not job.output_file or not job.output_file.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="El archivo aún no está listo o ya fue limpiado.",
        )

    media_type = "audio/mpeg" if job.is_audio_only else "video/mp4"
    return FileResponse(
        path=job.output_file,
        filename=job.download_filename,
        media_type=media_type,
        content_disposition_type="attachment",
    )


@app.get("/api/cookies/status")
def get_cookies_status(
    _user: str = Depends(require_auth),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    return inspect_cookies_file(settings.cookies_file_path)


@app.post("/api/cookies")
def update_cookies(
    body: SaveCookiesRequest,
    _user: str = Depends(require_auth),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    try:
        return save_cookies_content(settings.cookies_file_path, body.content)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@app.delete("/api/cookies")
def delete_cookies(
    _user: str = Depends(require_auth),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    path = settings.cookies_file_path
    if path.is_file():
        path.unlink(missing_ok=True)
    return inspect_cookies_file(path)


@app.get("/{full_path:path}", include_in_schema=False)
def serve_spa(full_path: str, settings: Settings = Depends(get_settings)):
    if full_path.startswith("api/"):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ruta API no encontrada.")

    dist = settings.frontend_dist_dir
    index_file = dist / "index.html"
    if not index_file.is_file():
        return PlainTextResponse(
            "Backend X-Downloader activo. Compila el frontend (npm run build) para servir la interfaz web aquí.",
            status_code=200,
        )

    if full_path:
        dist_resolved = dist.resolve()
        candidate = (dist_resolved / full_path).resolve()
        # Prevenir path traversal fuera de dist
        if candidate.is_relative_to(dist_resolved) and candidate.is_file():
            return FileResponse(candidate)

    return FileResponse(index_file)
