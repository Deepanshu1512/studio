"""Edge TTS voice generation and recorded voiceover inspection."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import List

from backend.config import build_subprocess_env, get_tool_paths
from backend.poetry import normalize_for_tts

# Verified Hindi / Urdu / Indian English voices available on Edge TTS
CURATED_VOICES: List[dict] = [
    {"id": "hi-IN-MadhurNeural", "label": "Madhur (Hindi · Male)", "locale": "hi-IN", "gender": "Male", "recommended_for": "Hindi & Roman Shayari"},
    {"id": "hi-IN-SwaraNeural", "label": "Swara (Hindi · Female)", "locale": "hi-IN", "gender": "Female", "recommended_for": "Hindi & Roman Shayari"},
    {"id": "ur-PK-AsadNeural", "label": "Asad (Urdu PK · Male)", "locale": "ur-PK", "gender": "Male", "recommended_for": "Urdu Ghazal & Nazm"},
    {"id": "ur-PK-UzmaNeural", "label": "Uzma (Urdu PK · Female)", "locale": "ur-PK", "gender": "Female", "recommended_for": "Urdu Ghazal & Nazm"},
    {"id": "ur-IN-SalmanNeural", "label": "Salman (Urdu IN · Male)", "locale": "ur-IN", "gender": "Male", "recommended_for": "Urdu & Hindustani"},
    {"id": "ur-IN-GulNeural", "label": "Gul (Urdu IN · Female)", "locale": "ur-IN", "gender": "Female", "recommended_for": "Urdu & Hindustani"},
    {"id": "en-IN-PrabhatNeural", "label": "Prabhat (Indian English · Male)", "locale": "en-IN", "gender": "Male", "recommended_for": "English / Roman"},
    {"id": "en-IN-NeerjaExpressiveNeural", "label": "Neerja Expressive (Indian English · Female)", "locale": "en-IN", "gender": "Female", "recommended_for": "English / Expressive"},
    {"id": "en-IN-NeerjaNeural", "label": "Neerja (Indian English · Female)", "locale": "en-IN", "gender": "Female", "recommended_for": "English / Roman"},
]


def probe_media_duration(file_path: Path) -> float:
    """Return duration in seconds using ffprobe, or 0.0 on failure."""
    ffprobe = get_tool_paths().get("ffprobe")
    if not ffprobe or not file_path.exists():
        return 0.0
    try:
        proc = subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-show_entries",
                "format=duration",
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
            return 0.0
        data = json.loads(proc.stdout or "{}")
        return round(float(data.get("format", {}).get("duration", 0.0)), 3)
    except Exception:
        return 0.0


def list_voices(refresh: bool = False) -> List[dict]:
    """Return curated Hindi/Urdu voices (optionally merging live Edge TTS listing)."""
    if not refresh:
        return CURATED_VOICES
    edge_tts = get_tool_paths().get("edge_tts")
    if not edge_tts:
        return CURATED_VOICES
    try:
        proc = subprocess.run(
            [edge_tts, "--list-voices"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=25,
            env=build_subprocess_env(),
        )
        if proc.returncode != 0:
            return CURATED_VOICES
        found: List[dict] = []
        seen = set()
        for line in proc.stdout.splitlines():
            m = re.match(r"^((hi-IN|ur-PK|ur-IN|en-IN)-[A-Za-z0-9]+)\s+(Male|Female)", line.strip())
            if m and m.group(1) not in seen:
                vid, locale, gender = m.group(1), m.group(2), m.group(3)
                seen.add(vid)
                short = vid.split("-", 2)[-1].replace("Neural", "")
                found.append(
                    {
                        "id": vid,
                        "label": f"{short} ({locale} · {gender})",
                        "locale": locale,
                        "gender": gender,
                        "recommended_for": "Urdu" if locale.startswith("ur") else ("Hindi" if locale.startswith("hi") else "Indian English"),
                    }
                )
        return found if found else CURATED_VOICES
    except Exception:
        return CURATED_VOICES


def _format_rate(rate_percent: int) -> str:
    val = max(-50, min(50, int(rate_percent)))
    return f"{val:+d}%"


def _format_pitch(pitch_hz: int) -> str:
    val = max(-30, min(30, int(pitch_hz)))
    return f"{val:+d}Hz"


def synthesize_voice_edge_tts(
    text: str,
    output_mp3: Path,
    voice_id: str = "hi-IN-MadhurNeural",
    rate_percent: int = 0,
    pitch_hz: int = 0,
    vtt_output: Path | None = None,
) -> float:
    """Synthesize Hindi/Urdu/Roman poetry using the installed edge-tts CLI."""
    edge_tts = get_tool_paths().get("edge_tts")
    if not edge_tts:
        raise RuntimeError(
            "edge-tts CLI not found. Install it with `uv tool install edge-tts` or set EDGE_TTS_BIN in .env."
        )

    cleaned = normalize_for_tts(text)
    if not cleaned:
        raise ValueError("Poetry text is empty — nothing to synthesize.")

    output_mp3.parent.mkdir(parents=True, exist_ok=True)
    tmp_mp3 = output_mp3.with_suffix(".tmp.mp3")
    text_file = output_mp3.with_suffix(".tts_input.txt")
    text_file.write_text(cleaned, encoding="utf-8")

    # Use explicit = syntax so negative values like -10% or -5Hz aren't parsed as CLI flags!
    cmd = [
        edge_tts,
        f"--voice={voice_id}",
        f"--rate={_format_rate(rate_percent)}",
        f"--pitch={_format_pitch(pitch_hz)}",
        f"--file={text_file}",
        f"--write-media={tmp_mp3}",
    ]
    if vtt_output is not None:
        vtt_output.parent.mkdir(parents=True, exist_ok=True)
        cmd.append(f"--write-subtitles={vtt_output}")

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
            env=build_subprocess_env(),
        )
        if proc.returncode != 0 or not tmp_mp3.exists() or tmp_mp3.stat().st_size == 0:
            tmp_mp3.unlink(missing_ok=True)
            err = (proc.stderr or proc.stdout or "Unknown edge-tts error").strip()
            raise RuntimeError(
                f"Edge TTS synthesis failed for voice '{voice_id}': {err}. "
                "Check your internet connection (Edge TTS requires Microsoft's speech endpoint) or import a recorded voiceover."
            )
        tmp_mp3.replace(output_mp3)
    finally:
        try:
            text_file.unlink(missing_ok=True)
        except Exception:
            pass
        try:
            if tmp_mp3.exists():
                tmp_mp3.unlink(missing_ok=True)
        except Exception:
            pass

    return probe_media_duration(output_mp3)
