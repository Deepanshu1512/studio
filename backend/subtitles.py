"""OpenAI Whisper subtitle generation, SRT/VTT export, and poetry timing sync."""

from __future__ import annotations

import json
import re
import subprocess
import uuid
from pathlib import Path
from typing import List, Optional

from backend.config import build_subprocess_env, get_tool_paths
from backend.models import Scene, SubtitleCue
from backend.poetry import detect_script


def _format_srt_time(seconds: float) -> str:
    ms = max(0, int(round(seconds * 1000)))
    h, rem = divmod(ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, millis = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{millis:03d}"


def _format_vtt_time(seconds: float) -> str:
    return _format_srt_time(seconds).replace(",", ".")


def export_srt(cues: List[SubtitleCue]) -> str:
    lines: List[str] = []
    for idx, cue in enumerate(sorted(cues, key=lambda c: c.start_sec), start=1):
        lines.append(str(idx))
        lines.append(f"{_format_srt_time(cue.start_sec)} --> {_format_srt_time(cue.end_sec)}")
        lines.append(cue.text.strip())
        lines.append("")
    return "\n".join(lines)


def export_vtt(cues: List[SubtitleCue]) -> str:
    lines: List[str] = ["WEBVTT", ""]
    for cue in sorted(cues, key=lambda c: c.start_sec):
        lines.append(f"{_format_vtt_time(cue.start_sec)} --> {_format_vtt_time(cue.end_sec)}")
        lines.append(cue.text.strip())
        lines.append("")
    return "\n".join(lines)


def transcribe_with_whisper(
    audio_path: Path,
    output_dir: Path,
    model: str = "base",
    language: Optional[str] = "hi",
) -> List[SubtitleCue]:
    """Run installed OpenAI Whisper CLI and return structured subtitle cues."""
    whisper_bin = get_tool_paths().get("whisper")
    if not whisper_bin:
        raise RuntimeError(
            "OpenAI Whisper CLI not found. Install it with `uv tool install --python 3.12 openai-whisper` "
            "or set WHISPER_BIN in .env."
        )
    if not audio_path.exists():
        raise FileNotFoundError(f"Voiceover audio file not found: {audio_path}")

    output_dir.mkdir(parents=True, exist_ok=True)
    cmd = [
        whisper_bin,
        str(audio_path),
        "--model",
        model,
        "--output_dir",
        str(output_dir),
        "--output_format",
        "json",
        "--fp16",
        "False",
        "--word_timestamps",
        "True",
        "--verbose",
        "False",
    ]
    if language and language != "auto":
        cmd.extend(["--language", language])

    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=600,
        env=build_subprocess_env(),
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "Whisper failed").strip()
        raise RuntimeError(f"Whisper transcription failed: {err}")

    json_file = output_dir / f"{audio_path.stem}.json"
    if not json_file.exists():
        candidates = sorted(output_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        if not candidates:
            raise RuntimeError("Whisper completed but did not write a JSON transcript.")
        json_file = candidates[0]

    data = json.loads(json_file.read_text(encoding="utf-8"))
    segments = data.get("segments", [])
    cues: List[SubtitleCue] = []
    for seg in segments:
        text = (seg.get("text") or "").strip()
        if not text:
            continue
        start = round(float(seg.get("start", 0.0)), 2)
        end = round(max(start + 0.4, float(seg.get("end", start + 2.0))), 2)
        cues.append(
            SubtitleCue(
                id=f"cue-{uuid.uuid4().hex[:8]}",
                start_sec=start,
                end_sec=end,
                text=text,
                script=detect_script(text),
                source="whisper",
            )
        )
    return cues


def align_poetry_lines_to_timing(
    scenes: List[Scene],
    whisper_cues: Optional[List[SubtitleCue]],
    voice_duration_sec: float,
    title_offset_sec: float = 0.0,
    max_end_sec: Optional[float] = None,
) -> List[SubtitleCue]:
    """Preserve ORIGINAL poetry lines verbatim while using Whisper/scene timing."""
    # Flatten original non-empty lines from scenes
    orig_lines: List[str] = []
    for sc in scenes:
        for ln in (sc.poetry_text or "").splitlines():
            stripped = ln.strip()
            if stripped:
                orig_lines.append(stripped)

    if not orig_lines:
        return whisper_cues or []

    # Determine speech span from Whisper segments if available
    if whisper_cues and len(whisper_cues) > 0:
        span_start = max(0.0, whisper_cues[0].start_sec) + title_offset_sec
        span_end = max(span_start + 1.5, whisper_cues[-1].end_sec + title_offset_sec)
        # Direct 1:1 match if line count matches cue count
        if len(whisper_cues) == len(orig_lines):
            return [
                SubtitleCue(
                    id=f"cue-{uuid.uuid4().hex[:8]}",
                    start_sec=round(wc.start_sec + title_offset_sec, 2),
                    end_sec=round(wc.end_sec + title_offset_sec, 2),
                    text=orig_lines[i],
                    script=detect_script(orig_lines[i]),
                    source="poetry_synced",
                )
                for i, wc in enumerate(whisper_cues)
            ]
    else:
        span_start = title_offset_sec + 0.3
        effective = voice_duration_sec if voice_duration_sec > 0 else sum(s.duration_sec for s in scenes)
        span_end = max(span_start + 2.0, title_offset_sec + effective - 0.3)

    # Weight timing proportionally by word count
    if max_end_sec and max_end_sec > span_start + 1.5:
        span_end = min(span_end, max_end_sec - 0.35)
    total_span = max(1.5, span_end - span_start)
    weights = [max(1, len(re.split(r"\s+", ln))) for ln in orig_lines]
    total_w = sum(weights)
    cursor = span_start
    cues: List[SubtitleCue] = []
    for i, ln in enumerate(orig_lines):
        dur = (weights[i] / total_w) * total_span
        end = span_end if i == len(orig_lines) - 1 else cursor + dur
        cues.append(
            SubtitleCue(
                id=f"cue-{uuid.uuid4().hex[:8]}",
                start_sec=round(cursor, 2),
                end_sec=round(max(cursor + 0.5, end), 2),
                text=ln,
                script=detect_script(ln),
                source="poetry_synced",
            )
        )
        cursor = end
    return cues
