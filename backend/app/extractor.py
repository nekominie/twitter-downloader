from __future__ import annotations

import re
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import yt_dlp
from yt_dlp.utils import DownloadError

from .config import Settings

ALLOWED_X_HOSTS = {
    "x.com",
    "www.x.com",
    "mobile.x.com",
    "twitter.com",
    "www.twitter.com",
    "mobile.twitter.com",
    "fxtwitter.com",
    "www.fxtwitter.com",
    "vxtwitter.com",
    "www.vxtwitter.com",
    "fixupx.com",
    "www.fixupx.com",
    "twittpr.com",
}

# Detecta una URL dentro de texto compartido desde la app móvil de X
_URL_IN_TEXT_RE = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)
# Valida ruta /<usuario o i>/status/<id_numerico>
_STATUS_PATH_RE = re.compile(
    r"^/(?:(?P<user>[A-Za-z0-9_]{1,30})|i(?:/web)?)/status/(?P<id>\d{5,25})(?:/.*)?$"
)


class ExtractionError(Exception):
    def __init__(self, message: str, needs_cookies: bool = False) -> None:
        super().__init__(message)
        self.message = message
        self.needs_cookies = needs_cookies


def normalize_and_validate_x_url(raw_input: str) -> tuple[str, str]:
    """
    Extrae, valida (anti-SSRF) y normaliza un enlace de X/Twitter.
    Devuelve (normalized_url, tweet_id).
    """
    text = (raw_input or "").strip()
    if not text:
        raise ExtractionError("Por favor ingresa un enlace de X / Twitter.")

    match_url = _URL_IN_TEXT_RE.search(text)
    candidate = match_url.group(0) if match_url else text

    # Limpiar puntuación final común al copiar texto
    candidate = candidate.rstrip(".,;:!?)")

    parsed = urlparse(candidate)
    if parsed.scheme.lower() not in ("http", "https"):
        raise ExtractionError("El enlace debe comenzar con https://x.com/... o https://twitter.com/...")

    host = (parsed.hostname or "").lower()
    if host not in ALLOWED_X_HOSTS:
        raise ExtractionError(
            "Dominio no permitido. Solo se aceptan enlaces de X / Twitter (x.com o twitter.com)."
        )

    path_match = _STATUS_PATH_RE.match(parsed.path or "")
    if not path_match:
        raise ExtractionError(
            "El enlace no parece ser una publicación válida de X (debe contener /status/ID)."
        )

    tweet_id = path_match.group("id")
    user = path_match.group("user") or "i"
    normalized = f"https://x.com/{user}/status/{tweet_id}"
    return normalized, tweet_id


def inspect_cookies_file(cookies_path: Path) -> dict[str, Any]:
    """Inspecciona metadatos de cookies.txt sin exponer jamás los valores secretos."""
    if not cookies_path.is_file():
        return {
            "configured": False,
            "has_auth_token": False,
            "has_ct0": False,
            "cookie_count": 0,
            "updated_at": None,
        }

    content = cookies_path.read_text(encoding="utf-8", errors="ignore")
    has_auth_token = False
    has_ct0 = False
    cookie_count = 0

    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or (line.startswith("#") and not line.startswith("#HttpOnly_")):
            continue
        parts = line.split("\t")
        if len(parts) >= 7:
            domain = parts[0].lower()
            name = parts[5].strip()
            if "twitter.com" in domain or "x.com" in domain:
                cookie_count += 1
                if name == "auth_token" and parts[6].strip():
                    has_auth_token = True
                elif name == "ct0" and parts[6].strip():
                    has_ct0 = True

    mtime = datetime.fromtimestamp(cookies_path.stat().st_mtime, tz=timezone.utc).isoformat()
    return {
        "configured": cookie_count > 0,
        "has_auth_token": has_auth_token,
        "has_ct0": has_ct0,
        "cookie_count": cookie_count,
        "updated_at": mtime,
    }


def save_cookies_content(cookies_path: Path, raw_content: str) -> dict[str, Any]:
    cleaned = (raw_content or "").replace("\r\n", "\n").strip()
    if not cleaned:
        raise ValueError("El contenido de cookies está vacío.")

    valid_lines = 0
    for line in cleaned.splitlines():
        s = line.strip()
        if not s or (s.startswith("#") and not s.startswith("#HttpOnly_")):
            continue
        parts = s.split("\t")
        if len(parts) >= 7 and ("x.com" in parts[0].lower() or "twitter.com" in parts[0].lower()):
            valid_lines += 1

    if valid_lines == 0:
        raise ValueError(
            "No se encontraron cookies válidas de x.com o twitter.com en formato Netscape (separadas por tabuladores)."
        )

    if not cleaned.startswith("# Netscape HTTP Cookie File"):
        cleaned = "# Netscape HTTP Cookie File\n" + cleaned

    cookies_path.parent.mkdir(parents=True, exist_ok=True)
    cookies_path.write_text(cleaned + "\n", encoding="utf-8")
    return inspect_cookies_file(cookies_path)


def _build_qualities(entry: dict[str, Any]) -> list[dict[str, Any]]:
    formats = entry.get("formats") or []
    duration = entry.get("duration") or 0

    # Agrupar formatos de video por resolución (width, height)
    by_resolution: dict[tuple[int, int], dict[str, Any]] = {}

    for fmt in formats:
        vcodec = fmt.get("vcodec")
        if vcodec == "none":
            continue

        width = int(fmt.get("width") or 0)
        height = int(fmt.get("height") or 0)
        if width <= 0 or height <= 0:
            continue

        key = (width, height)
        protocol = (fmt.get("protocol") or "").lower()
        is_direct_http = protocol in ("https", "http") and (fmt.get("ext") == "mp4")
        has_audio = fmt.get("acodec") not in (None, "none")
        tbr = float(fmt.get("tbr") or 0.0)

        est_size = fmt.get("filesize") or fmt.get("filesize_approx")
        if not est_size and tbr > 0 and duration:
            est_size = int((tbr * 1000 / 8) * float(duration))

        candidate = {
            "format_id": fmt.get("format_id"),
            "width": width,
            "height": height,
            "is_direct_http": is_direct_http,
            "has_audio": has_audio,
            "tbr": tbr,
            "filesize_approx": est_size,
        }

        existing = by_resolution.get(key)
        if existing is None:
            by_resolution[key] = candidate
        else:
            # Preferir MP4 directo con audio integrado (mucho más rápido), luego mayor bitrate
            cand_score = (1 if (is_direct_http and has_audio) else 0, tbr)
            exist_score = (
                1 if (existing["is_direct_http"] and existing["has_audio"]) else 0,
                existing["tbr"],
            )
            if cand_score > exist_score:
                by_resolution[key] = candidate

    sorted_res = sorted(
        by_resolution.values(),
        key=lambda item: (item["width"] * item["height"], item["tbr"]),
        reverse=True,
    )

    qualities: list[dict[str, Any]] = []
    for idx, item in enumerate(sorted_res):
        w, h = item["width"], item["height"]
        short_side = min(w, h)
        badge = "HD" if short_side >= 720 else "SD"
        label = f"{short_side}p {badge}"
        if idx == 0:
            label = f"{short_side}p {badge} (Máxima)"

        fmt_id = item["format_id"]
        if item["is_direct_http"] and item["has_audio"]:
            selector = f"{fmt_id}/bestvideo[width={w}][height={h}]+bestaudio/best"
        else:
            selector = f"{fmt_id}+bestaudio/{fmt_id}/bestvideo[width={w}][height={h}]+bestaudio/best"

        qualities.append(
            {
                "id": f"{w}x{h}",
                "label": label,
                "resolution": f"{w}×{h}",
                "format_selector": selector,
                "filesize_approx": item["filesize_approx"],
                "is_audio_only": False,
            }
        )

    if not qualities:
        qualities.append(
            {
                "id": "best",
                "label": "Mejor calidad disponible",
                "resolution": "Auto",
                "format_selector": "bestvideo+bestaudio/best",
                "filesize_approx": None,
                "is_audio_only": False,
            }
        )

    # Opción para extraer únicamente el audio en MP3 si el video no es un GIF mudo
    has_any_audio = any(
        f.get("acodec") not in (None, "none") for f in formats
    ) or not formats
    if has_any_audio:
        qualities.append(
            {
                "id": "audio-mp3",
                "label": "Solo audio (MP3)",
                "resolution": "Audio",
                "format_selector": "bestaudio/best",
                "filesize_approx": None,
                "is_audio_only": True,
            }
        )

    return qualities


def _run_ytdlp_extract(url: str, cookies_source: Path | None) -> dict[str, Any]:
    temp_cookie_dir: str | None = None
    try:
        ydl_opts: dict[str, Any] = {
            "quiet": True,
            "no_warnings": True,
            "noplaylist": False,
            "skip_download": True,
            "socket_timeout": 20,
        }

        if cookies_source and cookies_source.is_file():
            # Copiar cookies a un archivo temporal aislado para que yt-dlp no bloquee ni corrompa el original
            temp_cookie_dir = tempfile.mkdtemp(prefix="xdl_ck_")
            isolated_cookie = Path(temp_cookie_dir) / "cookies.txt"
            shutil.copy2(cookies_source, isolated_cookie)
            ydl_opts["cookiefile"] = str(isolated_cookie)

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
            if not info:
                raise ExtractionError("No se pudo obtener información del tweet.")
            return info
    finally:
        if temp_cookie_dir:
            shutil.rmtree(temp_cookie_dir, ignore_errors=True)


def _friendly_error_message(raw_err: str, had_cookies: bool) -> ExtractionError:
    lower = raw_err.lower()
    nsfw_signals = (
        "nsfw",
        "age-restricted",
        "sensitive",
        "authentication",
        "login",
        "--cookies",
        "sign in",
        "guest token",
    )
    if any(sig in lower for sig in nsfw_signals):
        if not had_cookies:
            return ExtractionError(
                "Este tweet tiene contenido sensible (+18/NSFW) o exige iniciar sesión. "
                "Carga el archivo cookies.txt de tu cuenta secundaria en el botón 'Cookies NSFW'.",
                needs_cookies=True,
            )
        return ExtractionError(
            "X rechazó el acceso incluso con cookies. Es probable que la sesión de tu cuenta secundaria haya expirado o le falte activar 'Mostrar contenido sensible' en ajustes de X.",
            needs_cookies=True,
        )

    if "no video could be found" in lower or "there's no video" in lower:
        return ExtractionError("Este tweet no contiene ningún video ni GIF descargable.")

    if "status code 404" in lower or "not found" in lower or "deleted" in lower:
        return ExtractionError("El tweet no existe, fue eliminado o pertenece a una cuenta privada.")

    return ExtractionError("No se pudo extraer el video de este enlace. Verifica que el tweet sea público y tenga video.")


def extract_tweet_videos(raw_url: str, settings: Settings) -> dict[str, Any]:
    normalized_url, tweet_id = normalize_and_validate_x_url(raw_url)
    cookies_path = settings.cookies_file_path
    has_cookies = cookies_path.is_file() and cookies_path.stat().st_size > 0

    used_cookies = False
    info: dict[str, Any] | None = None

    # Paso 1: Intentar sin cookies para no desgastar la sesión secundaria en tweets públicos normales
    try:
        info = _run_ytdlp_extract(normalized_url, cookies_source=None)
    except (DownloadError, ExtractionError) as err:
        if has_cookies:
            # Paso 2: Reintentar automáticamente con cookies (contenido NSFW / sensible)
            try:
                info = _run_ytdlp_extract(normalized_url, cookies_source=cookies_path)
                used_cookies = True
            except (DownloadError, ExtractionError) as err2:
                raise _friendly_error_message(str(err2), had_cookies=True) from err2
        else:
            raise _friendly_error_message(str(err), had_cookies=False) from err

    entries: list[dict[str, Any]]
    if info.get("_type") == "playlist":
        entries = [e for e in (info.get("entries") or []) if e]
    else:
        entries = [info]

    if not entries:
        raise ExtractionError("No se encontraron videos dentro de este tweet.")

    first = entries[0]
    author_name = first.get("uploader") or info.get("uploader") or "Usuario de X"
    author_handle = (
        first.get("uploader_id")
        or info.get("uploader_id")
        or first.get("channel_id")
        or "x_video"
    )
    tweet_text = (first.get("description") or info.get("description") or first.get("title") or "").strip()

    videos = []
    for idx, entry in enumerate(entries, start=1):
        videos.append(
            {
                "index": idx,
                "video_id": str(entry.get("id") or f"{tweet_id}_{idx}"),
                "thumbnail": entry.get("thumbnail"),
                "duration": entry.get("duration"),
                "qualities": _build_qualities(entry),
            }
        )

    return {
        "tweet_id": tweet_id,
        "normalized_url": normalized_url,
        "author_name": author_name,
        "author_handle": str(author_handle).lstrip("@"),
        "text": tweet_text,
        "used_cookies": used_cookies,
        "video_count": len(videos),
        "videos": videos,
    }
