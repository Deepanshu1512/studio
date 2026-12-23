"""Configuration, paths, tool discovery, and environment handling."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Dict, List, Optional

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

ENVIRONMENT = os.environ.get("ENVIRONMENT", "").strip().lower()
IS_RAILWAY = bool(os.environ.get("RAILWAY_ENVIRONMENT") or os.environ.get("RAILWAY_PROJECT_ID"))
IS_PRODUCTION = ENVIRONMENT == "production" or IS_RAILWAY

FRONTEND_DIR = BASE_DIR / "frontend"
VENDOR_DIR = FRONTEND_DIR / "vendor"
FONTS_DIR = BASE_DIR / "fonts"

# Separate permanent local project assets from ephemeral temporary render workspace
DATA_DIR = Path(os.environ.get("DATA_DIR", str(BASE_DIR / "data"))).resolve()
PROJECTS_DIR = DATA_DIR / "projects"
SAMPLES_DIR = DATA_DIR / "samples"
TEMP_DIR = Path(
    os.environ.get("TEMP_DIR", str(Path(tempfile.gettempdir()) / "anantverse_work"))
).resolve()

BRAND_NAME = "ANANTVERSE STUDIO"
BRAND_HANDLE = "@anant_sayar.07"

for _d in (PROJECTS_DIR, SAMPLES_DIR, TEMP_DIR, FONTS_DIR, VENDOR_DIR):
    _d.mkdir(parents=True, exist_ok=True)


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name, "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    try:
        return int(raw) if raw else default
    except ValueError:
        return default


# Security & Auth
API_KEY = os.environ.get("ANANTVERSE_API_KEY", "").strip()
AUTH_DISABLED = _env_bool("AUTH_DISABLED", default=False)
# Fail-closed in production; in local dev require key only when ANANTVERSE_API_KEY is set
AUTH_REQUIRED = (not AUTH_DISABLED) if IS_PRODUCTION else bool(API_KEY and not AUTH_DISABLED)
MEDIA_TOKEN_SECRET = os.environ.get("MEDIA_TOKEN_SECRET", "").strip() or API_KEY
MEDIA_TOKEN_TTL_SEC = max(60, _env_int("MEDIA_TOKEN_TTL_SEC", 3600))

# CORS
_DEFAULT_DEV_ORIGINS = [
    "http://127.0.0.1:8765",
    "http://localhost:8765",
    "http://127.0.0.1:3000",
    "http://localhost:3000",
    "http://127.0.0.1:5173",
    "http://localhost:5173",
]
_raw_origins = os.environ.get("ALLOWED_ORIGINS", "").strip()
if _raw_origins:
    ALLOWED_ORIGINS: List[str] = [o.strip().rstrip("/") for o in _raw_origins.split(",") if o.strip()]
elif IS_PRODUCTION:
    ALLOWED_ORIGINS = []
else:
    ALLOWED_ORIGINS = _DEFAULT_DEV_ORIGINS

# Request & Upload Limits
MAX_UPLOAD_IMAGE_MB = max(1, _env_int("MAX_UPLOAD_IMAGE_MB", 20))
MAX_UPLOAD_VIDEO_MB = max(5, _env_int("MAX_UPLOAD_VIDEO_MB", 150))
MAX_UPLOAD_AUDIO_MB = max(1, _env_int("MAX_UPLOAD_AUDIO_MB", 50))
MAX_REQUEST_BODY_MB = max(10, _env_int("MAX_REQUEST_BODY_MB", 160))
RATE_LIMIT_PER_MIN = max(10, _env_int("RATE_LIMIT_PER_MIN", 120))
RATE_LIMIT_HEAVY_PER_MIN = max(2, _env_int("RATE_LIMIT_HEAVY_PER_MIN", 12))

# Video Processing Concurrency
MAX_CONCURRENT_RENDERS = max(1, min(4, _env_int("MAX_CONCURRENT_RENDERS", 1)))
RENDER_TIMEOUT_SEC = max(60, _env_int("RENDER_TIMEOUT_SEC", 900))
HYPERFRAMES_WORKERS = max(1, min(4, _env_int("HYPERFRAMES_WORKERS", 2)))
WHISPER_DEFAULT_MODEL = os.environ.get("WHISPER_DEFAULT_MODEL", "small").strip() or "small"

# Object Storage (S3-compatible: AWS S3, Cloudflare R2, MinIO, Backblaze B2, Railway Buckets)
STORAGE_MODE = os.environ.get("STORAGE_MODE", "").strip().lower()
S3_BUCKET = os.environ.get("S3_BUCKET", "").strip()
S3_REGION = os.environ.get("S3_REGION", "auto").strip() or "auto"
S3_ENDPOINT_URL = os.environ.get("S3_ENDPOINT_URL", "").strip() or None
S3_ACCESS_KEY_ID = os.environ.get("S3_ACCESS_KEY_ID", "").strip() or None
S3_SECRET_ACCESS_KEY = os.environ.get("S3_SECRET_ACCESS_KEY", "").strip() or None
S3_PREFIX = os.environ.get("S3_PREFIX", "anantverse").strip().strip("/")
S3_PRESIGNED_TTL_SEC = max(60, _env_int("S3_PRESIGNED_TTL_SEC", 3600))
USE_S3 = STORAGE_MODE == "s3" or (STORAGE_MODE != "local" and bool(S3_BUCKET))

# Frontend serving (false on API-only Railway deployment when Vercel serves frontend)
SERVE_FRONTEND = _env_bool("SERVE_FRONTEND", default=not IS_PRODUCTION)


def _win_user_candidates(exe_name: str) -> list[Path]:
    """Known Windows install paths when a shell has a stale PATH."""
    home = Path.home()
    local_app = Path(os.environ.get("LOCALAPPDATA", str(home / "AppData" / "Local")))
    app_data = Path(os.environ.get("APPDATA", str(home / "AppData" / "Roaming")))
    return [
        local_app / "Microsoft" / "WinGet" / "Links" / exe_name,
        home / ".local" / "bin" / exe_name,
        app_data / "npm" / exe_name,
        Path("C:/ProgramData/chocolatey/bin") / exe_name,
    ]


def resolve_tool(env_var: str, names: list[str]) -> Optional[str]:
    """Locate a CLI executable from env override, PATH, or known Windows paths."""
    override = os.environ.get(env_var, "").strip()
    if override and Path(override).exists():
        return override

    for name in names:
        found = shutil.which(name)
        if found:
            return found

    for name in names:
        for cand in _win_user_candidates(name):
            if cand.exists():
                return str(cand)
    return None


def get_tool_paths() -> Dict[str, Optional[str]]:
    return {
        "ffmpeg": resolve_tool("FFMPEG_BIN", ["ffmpeg.exe", "ffmpeg"]),
        "ffprobe": resolve_tool("FFPROBE_BIN", ["ffprobe.exe", "ffprobe"]),
        "whisper": resolve_tool("WHISPER_BIN", ["whisper.exe", "whisper"]),
        "edge_tts": resolve_tool("EDGE_TTS_BIN", ["edge-tts.exe", "edge-tts"]),
        "hyperframes": resolve_tool("HYPERFRAMES_BIN", ["hyperframes.cmd", "hyperframes.ps1", "hyperframes"]),
    }


def build_subprocess_env() -> Dict[str, str]:
    """Return environment dict with resolved FFmpeg/tool paths injected."""
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    tools = get_tool_paths()

    extra_dirs: list[str] = []
    for path_str in tools.values():
        if path_str:
            parent = str(Path(path_str).parent)
            if parent not in extra_dirs:
                extra_dirs.append(parent)

    if extra_dirs:
        current = env.get("PATH", "")
        env["PATH"] = os.pathsep.join(extra_dirs + ([current] if current else []))

    if tools["ffmpeg"]:
        env["HYPERFRAMES_FFMPEG_PATH"] = tools["ffmpeg"]
    if tools["ffprobe"]:
        env["HYPERFRAMES_FFPROBE_PATH"] = tools["ffprobe"]

    env["HYPERFRAMES_SKIP_SKILLS"] = "1"
    return env


def probe_tool_version(cmd: list[str], timeout: int = 12) -> Optional[str]:
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=build_subprocess_env(),
        )
        out = (proc.stdout or proc.stderr or "").strip()
        return out.splitlines()[0] if out else None
    except Exception:
        return None


def get_system_capabilities() -> Dict[str, object]:
    """Inspect installed tools and available capabilities honestly."""
    tools = get_tool_paths()
    capabilities: Dict[str, object] = {}

    for key, flag in (("ffmpeg", "-version"), ("ffprobe", "-version"), ("hyperframes", "--version"), ("edge_tts", "--version")):
        if tools[key]:
            ver = probe_tool_version([tools[key], flag])
            capabilities[key] = {"available": True, "path": tools[key], "version": ver}
        else:
            capabilities[key] = {"available": False, "path": None, "version": None}

    if tools["whisper"]:
        capabilities["whisper"] = {
            "available": True,
            "path": tools["whisper"],
            "version": "openai-whisper CLI",
        }
    else:
        capabilities["whisper"] = {"available": False, "path": None, "version": None}

    fonts = sorted(p.name for p in FONTS_DIR.glob("*") if p.suffix.lower() in {".ttf", ".otf", ".woff2"})
    capabilities["local_fonts"] = fonts
    capabilities["gsap_local"] = (VENDOR_DIR / "gsap.min.js").exists()
    capabilities["storage_mode"] = "s3" if USE_S3 else "local"
    capabilities["auth_required"] = AUTH_REQUIRED
    capabilities["brand"] = {"name": BRAND_NAME, "handle": BRAND_HANDLE}
    return capabilities
