"""Visual media inspection, upload validation, and labeled monochrome test plate generator."""

from __future__ import annotations

import json
import math
import random
import subprocess
from pathlib import Path
from typing import Dict, Tuple

from PIL import Image, ImageDraw, ImageFilter

from backend.config import build_subprocess_env, get_tool_paths

ALLOWED_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
ALLOWED_VIDEO_EXTS = {".mp4", ".mov", ".webm", ".mkv", ".m4v"}
ALLOWED_AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".ogg", ".flac", ".aac"}


def probe_media_info(file_path: Path) -> Dict[str, object]:
    """Probe media width, height, duration, codec using ffprobe."""
    ffprobe = get_tool_paths().get("ffprobe")
    if not ffprobe or not file_path.exists():
        return {}
    try:
        proc = subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-show_format",
                "-show_streams",
                "-of",
                "json",
                str(file_path),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
            env=build_subprocess_env(),
        )
        if proc.returncode != 0:
            return {}
        data = json.loads(proc.stdout or "{}")
        streams = data.get("streams", [])
        fmt = data.get("format", {})
        video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
        audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
        return {
            "duration_sec": round(float(fmt.get("duration", 0.0)), 3),
            "size_bytes": int(fmt.get("size", 0) or 0),
            "format_name": fmt.get("format_name"),
            "width": int(video_stream.get("width", 0)) if video_stream else None,
            "height": int(video_stream.get("height", 0)) if video_stream else None,
            "video_codec": video_stream.get("codec_name") if video_stream else None,
            "pix_fmt": video_stream.get("pix_fmt") if video_stream else None,
            "fps": video_stream.get("r_frame_rate") if video_stream else None,
            "audio_codec": audio_stream.get("codec_name") if audio_stream else None,
            "sample_rate": int(audio_stream.get("sample_rate", 0)) if audio_stream and audio_stream.get("sample_rate") else None,
        }
    except Exception:
        return {}


def create_atmospheric_sample_plate(
    output_path: Path,
    variant: int = 0,
    size: Tuple[int, int] = (1080, 1920),
) -> Path:
    """Create a subtle monochrome architectural/mist photographic test plate.

    ALWAYS labeled as `sample_plate` in the project — never misrepresented as AI video/photo generation.
    """
    w, h = size
    rng = random.Random(107 + variant * 31)
    img = Image.new("L", (w, h), 10)
    px = img.load()

    # Moody directional light gradient
    style = variant % 3
    for y in range(h):
        ny = y / h
        for x in range(w):
            nx = x / w
            if style == 0:
                # Moonlight glow from upper-right arch
                dx = (nx - 0.72) * 1.15
                dy = (ny - 0.24) * 0.9
                glow = math.exp(-(dx * dx + dy * dy) * 4.8) * 108
                base = 10 + (1.0 - ny) * 14
            elif style == 1:
                # Diagonal shaft of window light
                diag = (nx * 0.72 + ny * 0.45) - 0.56
                glow = math.exp(-(diag * diag) * 16.0) * 92 * (1.0 - ny * 0.55)
                base = 8 + ny * 8
            else:
                # Mist horizon above dark courtyard
                dist = abs(ny - 0.36)
                glow = math.exp(-(dist * dist) * 12.0) * 86 * (0.65 + 0.35 * math.cos((nx - 0.5) * math.pi))
                base = 9 + (1.0 - ny) * 12
            v = int(max(4, min(195, base + glow)))
            px[x, y] = v

    draw = ImageDraw.Draw(img)
    if style == 0:
        # Subtle heritage stone arch silhouette
        draw.rectangle([0, 0, int(w * 0.14), h], fill=6)
        draw.rectangle([int(w * 0.86), 0, w, h], fill=6)
        draw.pieslice([int(w * 0.12), int(h * 0.08), int(w * 0.88), int(h * 0.52)], 180, 360, fill=8)
        draw.rectangle([0, int(h * 0.78), w, h], fill=5)
        # Soft horizontal water/stone reflection lines
        for i in range(12):
            ry = int(h * 0.785 + i * 18)
            alpha = max(12, 34 - i * 2)
            draw.line([(int(w * 0.25 + i * 10), ry), (int(w * 0.82 - i * 6), ry)], fill=alpha, width=2)
    elif style == 1:
        # Tall minimal window mullions / shadow bars
        draw.rectangle([int(w * 0.48), 0, int(w * 0.505), h], fill=7)
        draw.rectangle([0, int(h * 0.42), w, int(h * 0.44)], fill=7)
        draw.rectangle([0, int(h * 0.74), w, int(h * 0.755)], fill=7)
    else:
        # Minimal nocturnal ridge & distant mist bands
        pts = [(0, int(h * 0.68))]
        for i in range(1, 14):
            pts.append((int(w * i / 13), int(h * (0.62 + rng.uniform(-0.04, 0.05)))))
        pts.extend([(w, h), (0, h)])
        draw.polygon(pts, fill=5)
        # Delicate falling rain/mist streaks
        for _ in range(90):
            rx = rng.randint(0, w - 1)
            ry = rng.randint(0, int(h * 0.7))
            length = rng.randint(25, 95)
            tone = rng.randint(40, 88)
            draw.line([(rx, ry), (rx - 4, ry + length)], fill=tone, width=1)

    img = img.filter(ImageFilter.GaussianBlur(radius=14))

    # Add subtle authentic silver-gelatin grain
    noise = Image.effect_noise((w, h), 14).convert("L")
    img = Image.blend(img, noise, 0.14)

    # Convert to RGB with tiny obsidian warmth (still authentic B&W)
    rgb = Image.merge("RGB", (img, img, img))
    output_path.parent.mkdir(parents=True, exist_ok=True)
    rgb.save(output_path, quality=92)
    return output_path
