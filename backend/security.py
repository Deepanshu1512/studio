"""Authentication, media validation, rate limiting, and security headers."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import threading
import time
from collections import defaultdict, deque
from pathlib import Path
from typing import Deque, Dict, Optional

from fastapi import Header, HTTPException, Query, Request, UploadFile
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from backend import config

# Minimal magic-byte signatures for uploaded media validation
_IMAGE_MAGIC = (
    b"\xff\xd8\xff",         # JPEG
    b"\x89PNG\r\n\x1a\n",    # PNG
    b"RIFF",                 # WebP (verified below with WEBP at offset 8)
)
_AUDIO_MAGIC = (
    b"ID3",                  # MP3 ID3 tag
    b"\xff\xfb",             # MP3 frame sync
    b"\xff\xf3",             # MP3 frame sync
    b"\xff\xf2",             # MP3 frame sync
    b"\xff\xf1",             # AAC ADTS
    b"\xff\xf9",             # AAC ADTS
    b"RIFF",                 # WAV
    b"OggS",                 # OGG
    b"fLaC",                 # FLAC
)
_VIDEO_EXTS_MP4 = {".mp4", ".mov", ".m4v"}


def _constant_time_equal(a: str, b: str) -> bool:
    if not a or not b:
        return False
    return secrets.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def create_media_token(project_id: Optional[str] = None, ttl_sec: Optional[int] = None) -> str:
    """Create a short-lived HMAC-signed token for browser <img>/<video>/<audio>/download URLs."""
    secret = config.MEDIA_TOKEN_SECRET
    if not secret:
        return ""
    exp = int(time.time()) + (ttl_sec or config.MEDIA_TOKEN_TTL_SEC)
    scope = project_id or "*"
    payload = f"{scope}.{exp}"
    sig = hmac.new(secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).digest()
    sig_b64 = base64.urlsafe_b64encode(sig).decode("ascii").rstrip("=")
    return f"{payload}.{sig_b64}"


def verify_media_token(token: str, project_id: Optional[str] = None) -> bool:
    secret = config.MEDIA_TOKEN_SECRET
    if not secret or not token:
        return False
    parts = token.split(".")
    if len(parts) != 3:
        return False
    scope, exp_str, sig_b64 = parts
    try:
        exp = int(exp_str)
    except ValueError:
        return False
    if exp < int(time.time()):
        return False
    if scope != "*" and project_id and scope != project_id:
        return False
    payload = f"{scope}.{exp_str}"
    expected = hmac.new(secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).digest()
    expected_b64 = base64.urlsafe_b64encode(expected).decode("ascii").rstrip("=")
    return secrets.compare_digest(sig_b64, expected_b64)


def verify_api_credentials(
    authorization: Optional[str] = None,
    x_api_key: Optional[str] = None,
    media_token: Optional[str] = None,
    project_id: Optional[str] = None,
) -> bool:
    if not config.AUTH_REQUIRED:
        return True
    if not config.API_KEY:
        # Fail closed in production if operator forgot ANANTVERSE_API_KEY
        return False
    if x_api_key and _constant_time_equal(x_api_key.strip(), config.API_KEY):
        return True
    if authorization and authorization.lower().startswith("bearer "):
        bearer = authorization[7:].strip()
        if _constant_time_equal(bearer, config.API_KEY):
            return True
    if media_token and verify_media_token(media_token, project_id=project_id):
        return True
    return False


def require_auth(
    authorization: Optional[str] = Header(default=None),
    x_api_key: Optional[str] = Header(default=None),
) -> None:
    if not config.AUTH_REQUIRED:
        return
    if not config.API_KEY:
        raise HTTPException(
            status_code=503,
            detail="Server authentication is misconfigured: set ANANTVERSE_API_KEY (or AUTH_DISABLED=true for local dev).",
        )
    if not verify_api_credentials(authorization=authorization, x_api_key=x_api_key):
        raise HTTPException(
            status_code=401,
            detail="Authentication required. Provide a valid Bearer token or X-API-Key header.",
            headers={"WWW-Authenticate": "Bearer"},
        )


def require_auth_or_media_token(
    request: Request,
    authorization: Optional[str] = Header(default=None),
    x_api_key: Optional[str] = Header(default=None),
    token: Optional[str] = Query(default=None),
) -> None:
    if not config.AUTH_REQUIRED:
        return
    project_id = request.path_params.get("project_id")
    if not verify_api_credentials(
        authorization=authorization,
        x_api_key=x_api_key,
        media_token=token,
        project_id=project_id,
    ):
        raise HTTPException(
            status_code=401,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("X-XSS-Protection", "0")
        # Allow composition preview HTML to load cleanly if same-origin framed
        if "/composition/index.html" not in request.url.path:
            response.headers.setdefault("X-Frame-Options", "DENY")
        return response


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Lightweight sliding-window IP rate limiter protecting API and render endpoints."""

    def __init__(self, app):
        super().__init__(app)
        self._hits: Dict[str, Deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _client_ip(self, request: Request) -> str:
        fwd = request.headers.get("x-forwarded-for", "")
        if fwd:
            return fwd.split(",")[0].strip()
        return request.client.host if request.client else "unknown"

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if path in ("/health", "/health/ready") or not path.startswith("/api/"):
            return await call_next(request)

        # Reject obviously oversized Content-Length before reading body
        cl = request.headers.get("content-length")
        if cl:
            try:
                if int(cl) > config.MAX_REQUEST_BODY_MB * 1024 * 1024:
                    return JSONResponse(
                        status_code=413,
                        content={"detail": f"Request exceeds maximum allowed size ({config.MAX_REQUEST_BODY_MB} MB)."},
                    )
            except ValueError:
                pass

        heavy = (
            path.endswith("/render")
            or path.endswith("/voice/synthesize")
            or path.endswith("/subtitles/transcribe")
            or path.endswith("/generate-media")
        ) and request.method == "POST"

        limit = config.RATE_LIMIT_HEAVY_PER_MIN if heavy else config.RATE_LIMIT_PER_MIN
        bucket_key = f"{self._client_ip(request)}:{'heavy' if heavy else 'std'}"
        now = time.time()
        cutoff = now - 60.0

        with self._lock:
            q = self._hits[bucket_key]
            while q and q[0] < cutoff:
                q.popleft()
            if len(q) >= limit:
                return JSONResponse(
                    status_code=429,
                    content={"detail": "Rate limit exceeded. Please wait a moment and try again."},
                    headers={"Retry-After": "60"},
                )
            q.append(now)

        return await call_next(request)


async def save_upload_validated(
    upload: UploadFile,
    dest_path: Path,
    max_mb: int,
    media_kind: str,  # "image" | "video" | "audio"
    allowed_exts: set[str],
) -> int:
    """Stream upload to disk enforcing size cap and validating extension + magic bytes."""
    ext = dest_path.suffix.lower()
    if ext not in allowed_exts:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported {media_kind} format '{ext}'. Allowed: {sorted(allowed_exts)}",
        )

    max_bytes = max_mb * 1024 * 1024
    total = 0
    header = b""
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest_path.with_suffix(dest_path.suffix + ".uploading")

    try:
        with tmp_path.open("wb") as out:
            while True:
                chunk = await upload.read(1024 * 1024)
                if not chunk:
                    break
                if len(header) < 32:
                    header += chunk[: 32 - len(header)]
                total += len(chunk)
                if total > max_bytes:
                    raise HTTPException(
                        status_code=413,
                        detail=f"Uploaded {media_kind} exceeds {max_mb} MB limit.",
                    )
                out.write(chunk)

        if total == 0:
            raise HTTPException(status_code=400, detail="Uploaded file is empty.")

        if not _check_magic_bytes(header, ext, media_kind):
            raise HTTPException(
                status_code=400,
                detail=f"Uploaded file content does not match a valid {media_kind} ({ext}).",
            )

        tmp_path.replace(dest_path)
        return total
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def _check_magic_bytes(header: bytes, ext: str, media_kind: str) -> bool:
    if len(header) < 4:
        return False
    if media_kind == "image":
        if ext in (".jpg", ".jpeg"):
            return header.startswith(b"\xff\xd8\xff")
        if ext == ".png":
            return header.startswith(b"\x89PNG\r\n\x1a\n")
        if ext == ".webp":
            return header.startswith(b"RIFF") and len(header) >= 12 and header[8:12] == b"WEBP"
        return any(header.startswith(m) for m in _IMAGE_MAGIC)
    if media_kind == "video":
        if ext in _VIDEO_EXTS_MP4:
            return len(header) >= 12 and header[4:8] == b"ftyp"
        if ext in (".webm", ".mkv"):
            return header.startswith(b"\x1a\x45\xdf\xa3")
        return False
    if media_kind == "audio":
        if ext == ".wav":
            return header.startswith(b"RIFF") and len(header) >= 12 and header[8:12] == b"WAVE"
        if ext == ".m4a":
            return len(header) >= 12 and header[4:8] == b"ftyp"
        if ext == ".ogg":
            return header.startswith(b"OggS")
        if ext == ".flac":
            return header.startswith(b"fLaC")
        if ext in (".mp3", ".aac"):
            return any(header.startswith(m) for m in _AUDIO_MAGIC) or header[0] == 0xFF
        return False
    return False
