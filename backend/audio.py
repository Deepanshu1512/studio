"""FFmpeg audio processing: voiceover prep, BGM loop, ducking, fades, loudnorm."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Optional

from backend.config import build_subprocess_env, get_tool_paths
from backend.models import AudioConfig
from backend.voice import probe_media_duration


def mix_audio_track(
    output_path: Path,
    total_duration_sec: float,
    audio_cfg: AudioConfig,
    voice_path: Optional[Path] = None,
    music_path: Optional[Path] = None,
    voice_delay_sec: float = 0.0,
) -> float:
    """Create a mastered stereo 48kHz audio track using FFmpeg.

    Handles:
    - voiceover-only, music-only, voice+music, or silent ambience fallback
    - volume scaling
    - optional soft background music ducking under speech
    - master fade-in / fade-out
    - EBU R128 loudness normalization (loudnorm)
    """
    ffmpeg = get_tool_paths().get("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("FFmpeg not found. Please install FFmpeg or set FFMPEG_BIN in .env.")

    duration = max(1.0, round(float(total_duration_sec), 3))
    output_path.parent.mkdir(parents=True, exist_ok=True)

    has_voice = bool(voice_path and voice_path.exists())
    has_music = bool(music_path and music_path.exists())

    fade_in = max(0.0, min(duration / 3.0, float(audio_cfg.fade_in_sec)))
    fade_out = max(0.0, min(duration / 2.0, float(audio_cfg.fade_out_sec)))
    fade_out_start = max(0.0, round(duration - fade_out, 3))

    voice_vol = max(0.0, min(2.0, float(audio_cfg.voice_volume)))
    music_vol = max(0.0, min(1.5, float(audio_cfg.music_volume)))
    delay_ms = max(0, int(round(voice_delay_sec * 1000)))

    cmd: list[str] = [ffmpeg, "-y"]

    if not has_voice and not has_music:
        # Generate clean silent stereo track matching target duration
        cmd.extend(
            [
                "-f",
                "lavfi",
                "-i",
                "anullsrc=r=48000:cl=stereo",
                "-t",
                f"{duration:.3f}",
                "-c:a",
                "pcm_s16le",
                str(output_path),
            ]
        )
    elif has_voice and not has_music:
        cmd.extend(["-i", str(voice_path)])
        filters = [
            f"aformat=sample_rates=48000:channel_layouts=stereo",
            f"volume={voice_vol:.3f}",
        ]
        if delay_ms > 0:
            filters.append(f"adelay={delay_ms}|{delay_ms}")
        filters.append(f"apad=whole_dur={duration:.3f}")
        filters.append(f"atrim=0:{duration:.3f}")
        if fade_in > 0:
            filters.append(f"afade=t=in:st=0:d={fade_in:.3f}")
        if fade_out > 0:
            filters.append(f"afade=t=out:st={fade_out_start:.3f}:d={fade_out:.3f}")
        if audio_cfg.normalize_loudness:
            filters.append("loudnorm=I=-16:TP=-1.5:LRA=11")
        cmd.extend(
            [
                "-filter_complex",
                f"[0:a]{','.join(filters)}[out]",
                "-map",
                "[out]",
                "-ar",
                "48000",
                "-ac",
                "2",
                "-t",
                f"{duration:.3f}",
                str(output_path),
            ]
        )
    elif has_music and not has_voice:
        if audio_cfg.music_loop:
            cmd.extend(["-stream_loop", "-1"])
        if audio_cfg.music_start_offset_sec > 0:
            cmd.extend(["-ss", f"{audio_cfg.music_start_offset_sec:.3f}"])
        cmd.extend(["-i", str(music_path)])
        filters = [
            "aformat=sample_rates=48000:channel_layouts=stereo",
            f"volume={music_vol:.3f}",
            f"atrim=0:{duration:.3f}",
        ]
        if fade_in > 0:
            filters.append(f"afade=t=in:st=0:d={fade_in:.3f}")
        if fade_out > 0:
            filters.append(f"afade=t=out:st={fade_out_start:.3f}:d={fade_out:.3f}")
        if audio_cfg.normalize_loudness:
            filters.append("loudnorm=I=-16:TP=-1.5:LRA=11")
        cmd.extend(
            [
                "-filter_complex",
                f"[0:a]{','.join(filters)}[out]",
                "-map",
                "[out]",
                "-ar",
                "48000",
                "-ac",
                "2",
                "-t",
                f"{duration:.3f}",
                str(output_path),
            ]
        )
    else:
        # Both voiceover and background music
        cmd.extend(["-i", str(voice_path)])
        if audio_cfg.music_loop:
            cmd.extend(["-stream_loop", "-1"])
        if audio_cfg.music_start_offset_sec > 0:
            cmd.extend(["-ss", f"{audio_cfg.music_start_offset_sec:.3f}"])
        cmd.extend(["-i", str(music_path)])

        voice_chain = [
            "aformat=sample_rates=48000:channel_layouts=stereo",
            f"volume={voice_vol:.3f}",
        ]
        if delay_ms > 0:
            voice_chain.append(f"adelay={delay_ms}|{delay_ms}")
        voice_chain.extend([f"apad=whole_dur={duration:.3f}", f"atrim=0:{duration:.3f}"])

        music_chain = [
            "aformat=sample_rates=48000:channel_layouts=stereo",
            f"volume={music_vol:.3f}",
            f"atrim=0:{duration:.3f}",
        ]
        if fade_in > 0:
            music_chain.append(f"afade=t=in:st=0:d={fade_in:.3f}")
        if fade_out > 0:
            music_chain.append(f"afade=t=out:st={fade_out_start:.3f}:d={fade_out:.3f}")

        if audio_cfg.duck_music:
            # Sidechain duck music smoothly beneath voiceover
            fc = (
                f"[0:a]{','.join(voice_chain)},asplit=2[v_sc][v_mix];"
                f"[1:a]{','.join(music_chain)}[m_raw];"
                f"[m_raw][v_sc]sidechaincompress=threshold=0.03:ratio=4.5:attack=120:release=450[m_duck];"
                f"[v_mix][m_duck]amix=inputs=2:duration=longest:dropout_transition=2:normalize=0"
            )
        else:
            fc = (
                f"[0:a]{','.join(voice_chain)}[v_mix];"
                f"[1:a]{','.join(music_chain)}[m_raw];"
                f"[v_mix][m_raw]amix=inputs=2:duration=longest:dropout_transition=2:normalize=0"
            )

        if audio_cfg.normalize_loudness:
            fc += ",loudnorm=I=-16:TP=-1.5:LRA=11"
        fc += f",atrim=0:{duration:.3f}[out]"

        cmd.extend(
            [
                "-filter_complex",
                fc,
                "-map",
                "[out]",
                "-ar",
                "48000",
                "-ac",
                "2",
                "-t",
                f"{duration:.3f}",
                str(output_path),
            ]
        )

    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
        env=build_subprocess_env(),
    )
    if proc.returncode != 0 or not output_path.exists():
        err = (proc.stderr or proc.stdout or "FFmpeg audio mixing failed").strip()
        raise RuntimeError(f"FFmpeg audio mix failed: {err}")

    return probe_media_duration(output_path) or duration


def generate_ambient_drone_wav(output_path: Path, duration_sec: float = 30.0) -> float:
    """Create a subtle, tasteful warm dark ambient room-tone bed via FFmpeg (test fixture only)."""
    ffmpeg = get_tool_paths().get("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("FFmpeg not found.")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    dur = max(2.0, float(duration_sec))
    fade_out_st = max(0.0, dur - 2.5)
    # Soft filtered harmonic drone (A1/E2/A2) — calm nocturnal atmosphere for testing
    expr = (
        "0.12*sin(2*PI*55*t)*(0.7+0.3*sin(2*PI*0.09*t))"
        "+0.07*sin(2*PI*82.41*t)*(0.6+0.4*sin(2*PI*0.13*t))"
        "+0.04*sin(2*PI*110*t)*(0.5+0.5*sin(2*PI*0.07*t))"
    )
    cmd = [
        ffmpeg,
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"aevalsrc='{expr}':s=48000:c=stereo:d={dur:.2f}",
        "-af",
        f"lowpass=f=320,afade=t=in:st=0:d=2.0,afade=t=out:st={fade_out_st:.2f}:d=2.5,volume=0.55",
        "-c:a",
        "pcm_s16le",
        str(output_path),
    ]
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        env=build_subprocess_env(),
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Ambient drone generation failed: {proc.stderr}")
    return probe_media_duration(output_path) or dur
