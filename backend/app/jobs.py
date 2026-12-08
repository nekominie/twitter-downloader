from __future__ import annotations

import logging
import re
import shutil
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yt_dlp

from .config import Settings
from .extractor import normalize_and_validate_x_url

logger = logging.getLogger("x_downloader.jobs")

_ANSI_ESCAPE_RE = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")
_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def _clean_ansi(text: str) -> str:
    return _ANSI_ESCAPE_RE.sub("", text or "").strip()


def _sanitize_slug(value: str, fallback: str = "x") -> str:
    cleaned = _SAFE_FILENAME_RE.sub("_", (value or "").strip()).strip("._-")
    return cleaned[:40] if cleaned else fallback


@dataclass
class DownloadJob:
    job_id: str
    url: str
    tweet_id: str
    playlist_index: int
    quality_id: str
    format_selector: str
    is_audio_only: bool
    use_cookies: bool
    author_handle: str
    work_dir: Path
    status: str = "queued"  # queued | downloading | processing | ready | error
    progress: float = 0.0
    speed_text: str = ""
    eta_seconds: int | None = None
    error_message: str | None = None
    output_file: Path | None = None
    download_filename: str = ""
    created_at: float = field(default_factory=time.time)
    completed_at: float | None = None

    def to_dict(self) -> dict[str, Any]:
        file_size = (
            self.output_file.stat().st_size
            if (self.status == "ready" and self.output_file and self.output_file.is_file())
            else None
        )
        return {
            "job_id": self.job_id,
            "status": self.status,
            "progress": round(self.progress, 1),
            "speed_text": self.speed_text,
            "eta_seconds": self.eta_seconds,
            "error_message": self.error_message,
            "filename": self.download_filename or None,
            "file_size": file_size,
        }


class JobManager:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._lock = threading.Lock()
        self._jobs: dict[str, DownloadJob] = {}
        self._executor = ThreadPoolExecutor(
            max_workers=max(1, settings.max_concurrent_downloads),
            thread_name_prefix="xdl-worker",
        )
        self._cleanup_orphans_on_startup()

    def _cleanup_orphans_on_startup(self) -> None:
        temp_root = self._settings.temp_dir
        if temp_root.is_dir():
            for child in temp_root.iterdir():
                if child.is_dir():
                    shutil.rmtree(child, ignore_errors=True)

    def cleanup_expired_jobs(self) -> None:
        ttl_seconds = max(3, self._settings.job_ttl_minutes) * 60
        now = time.time()
        to_delete: list[DownloadJob] = []

        with self._lock:
            for job_id, job in list(self._jobs.items()):
                ref_time = job.completed_at or job.created_at
                finished_expired = job.status in ("ready", "error") and (now - ref_time) > ttl_seconds
                hard_expired = (now - job.created_at) > max(ttl_seconds * 2, 1800)
                if finished_expired or hard_expired:
                    to_delete.append(self._jobs.pop(job_id))

        for job in to_delete:
            shutil.rmtree(job.work_dir, ignore_errors=True)

    def create_job(
        self,
        raw_url: str,
        playlist_index: int,
        quality_id: str,
        format_selector: str,
        is_audio_only: bool,
        use_cookies: bool,
        author_handle: str = "x",
    ) -> DownloadJob:
        self.cleanup_expired_jobs()
        normalized_url, tweet_id = normalize_and_validate_x_url(raw_url)

        # Validar format_selector para evitar inyección de opciones extrañas
        if len(format_selector) > 160 or any(ch in format_selector for ch in ("\n", "\r", ";", "`")):
            raise ValueError("Selector de formato inválido.")

        job_id = uuid.uuid4().hex
        work_dir = self._settings.temp_dir / job_id
        work_dir.mkdir(parents=True, exist_ok=True)

        job = DownloadJob(
            job_id=job_id,
            url=normalized_url,
            tweet_id=tweet_id,
            playlist_index=max(1, int(playlist_index)),
            quality_id=_sanitize_slug(quality_id, "best"),
            format_selector=format_selector,
            is_audio_only=is_audio_only,
            use_cookies=use_cookies,
            author_handle=_sanitize_slug(author_handle, "x"),
            work_dir=work_dir,
        )

        with self._lock:
            self._jobs[job_id] = job

        self._executor.submit(self._execute_job, job)
        return job

    def get_job(self, job_id: str) -> DownloadJob | None:
        self.cleanup_expired_jobs()
        with self._lock:
            return self._jobs.get(job_id)

    def _run_download_attempt(self, job: DownloadJob, use_cookies: bool) -> Path:
        out_template = str(job.work_dir / "media.%(ext)s")

        def on_progress(d: dict[str, Any]) -> None:
            st = d.get("status")
            if st == "downloading":
                job.status = "downloading"
                total = d.get("total_bytes") or d.get("total_bytes_estimate")
                downloaded = d.get("downloaded_bytes") or 0
                if total and total > 0:
                    job.progress = min(98.0, (float(downloaded) / float(total)) * 100.0)
                elif d.get("fragment_count"):
                    frag_idx = d.get("fragment_index") or 0
                    frag_cnt = d.get("fragment_count") or 1
                    job.progress = min(98.0, (float(frag_idx) / float(frag_cnt)) * 100.0)
                job.speed_text = _clean_ansi(str(d.get("_speed_str") or ""))
                eta = d.get("eta")
                job.eta_seconds = int(eta) if isinstance(eta, (int, float)) else None
            elif st == "finished":
                job.progress = 99.0
                job.status = "processing"
                job.speed_text = ""
                job.eta_seconds = None

        def on_postprocessor(d: dict[str, Any]) -> None:
            if d.get("status") in ("started", "processing"):
                job.status = "processing"

        ydl_opts: dict[str, Any] = {
            "quiet": True,
            "no_warnings": True,
            "format": job.format_selector,
            "outtmpl": out_template,
            "playlist_items": str(job.playlist_index),
            "progress_hooks": [on_progress],
            "postprocessor_hooks": [on_postprocessor],
            "socket_timeout": 25,
            "retries": 3,
            "fragment_retries": 3,
            "concurrent_fragment_downloads": 4,
        }

        if job.is_audio_only:
            ydl_opts["postprocessors"] = [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    "preferredquality": "192",
                }
            ]
        else:
            ydl_opts["merge_output_format"] = "mp4"
            # Añade +faststart para que el MP4 se reproduzca de inmediato en iOS, Android y WhatsApp
            ydl_opts["postprocessor_args"] = {"merger": ["-movflags", "+faststart"]}

        if use_cookies and self._settings.cookies_file_path.is_file():
            isolated_cookie = job.work_dir / "_cookies.txt"
            shutil.copy2(self._settings.cookies_file_path, isolated_cookie)
            ydl_opts["cookiefile"] = str(isolated_cookie)

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([job.url])

        # Buscar el archivo resultante en work_dir (ignorando cookies o temporales)
        candidates = [
            p
            for p in job.work_dir.iterdir()
            if p.is_file()
            and not p.name.startswith("_")
            and not p.name.endswith((".part", ".ytdl", ".txt"))
        ]
        if not candidates:
            raise RuntimeError("No se generó ningún archivo tras completar la descarga.")

        candidates.sort(key=lambda p: p.stat().st_size, reverse=True)
        return candidates[0]

    def _execute_job(self, job: DownloadJob) -> None:
        try:
            job.status = "downloading"
            has_cookies = (
                self._settings.cookies_file_path.is_file()
                and self._settings.cookies_file_path.stat().st_size > 0
            )

            try:
                result_file = self._run_download_attempt(job, use_cookies=job.use_cookies)
            except Exception:
                # Si falló sin cookies y existen cookies configuradas, reintentar con cookies
                if not job.use_cookies and has_cookies:
                    for f in job.work_dir.iterdir():
                        if f.is_file():
                            f.unlink(missing_ok=True)
                    result_file = self._run_download_attempt(job, use_cookies=True)
                else:
                    raise

            ext = result_file.suffix.lstrip(".") or ("mp3" if job.is_audio_only else "mp4")
            suffix_idx = f"_v{job.playlist_index}" if job.playlist_index > 1 else ""
            job.download_filename = (
                f"x_{job.author_handle}_{job.tweet_id}{suffix_idx}_{job.quality_id}.{ext}"
            )
            job.output_file = result_file
            job.progress = 100.0
            job.status = "ready"
            job.completed_at = time.time()
        except Exception as exc:
            logger.exception("Error ejecutando descarga para %s", job.url)
            job.status = "error"
            job.completed_at = time.time()
            job.error_message = (
                "Falló la descarga o conversión del video. Si es contenido +18, revisa las cookies NSFW."
                if "cookie" not in str(exc).lower()
                else "Las cookies NSFW parecen inválidas o expiradas."
            )
            # Limpiar parciales dejando solo el estado de error en memoria
            shutil.rmtree(job.work_dir, ignore_errors=True)

    def shutdown(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)
