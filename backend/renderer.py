"""HyperFrames lint/render execution with cancellable subprocesses and FFmpeg finalize."""

from __future__ import annotations

import os
import signal
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable, Optional

from backend import config
from backend.config import build_subprocess_env, get_tool_paths
from backend.visuals import probe_media_info


class RenderCancelledError(RuntimeError):
    """Raised when a user cancels an active render job."""


def _emit(log_cb: Optional[Callable[[str], None]], msg: str) -> None:
    if log_cb:
        log_cb(msg)


def _terminate_process_tree(proc: subprocess.Popen) -> None:
    """Terminate subprocess and any child Chromium/FFmpeg processes cleanly."""
    if proc.poll() is not None:
        return
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                capture_output=True,
                timeout=10,
            )
        else:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def _run_cancellable_cmd(
    cmd: list[str],
    timeout_sec: int,
    cancel_event: Optional[threading.Event] = None,
    log_cb: Optional[Callable[[str], None]] = None,
    stage_label: str = "command",
) -> tuple[int, str]:
    popen_kwargs: dict = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.STDOUT,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "env": build_subprocess_env(),
    }
    if os.name == "nt":
        popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        popen_kwargs["start_new_session"] = True

    proc = subprocess.Popen(cmd, **popen_kwargs)
    lines: list[str] = []

    def _reader():
        if not proc.stdout:
            return
        for raw_line in proc.stdout:
            line = raw_line.rstrip()
            if line:
                lines.append(line)
                # Keep only concise meaningful lines in live logs
                if len(line) <= 260 and any(
                    k in line.lower() for k in ("render", "frame", "error", "warn", "done", "saved", "export", "encode")
                ):
                    _emit(log_cb, f"  {line}")

    reader_t = threading.Thread(target=_reader, daemon=True)
    reader_t.start()
    deadline = time.time() + timeout_sec

    try:
        while proc.poll() is None:
            if cancel_event and cancel_event.is_set():
                _emit(log_cb, f"Cancellation requested — stopping {stage_label}...")
                _terminate_process_tree(proc)
                raise RenderCancelledError(f"Cancelled during {stage_label}.")
            if time.time() > deadline:
                _terminate_process_tree(proc)
                raise TimeoutError(f"{stage_label} timed out after {timeout_sec}s.")
            time.sleep(0.35)
    finally:
        reader_t.join(timeout=3)

    return proc.returncode or 0, "\n".join(lines)


def run_hyperframes_lint(comp_dir: Path, log_cb: Optional[Callable[[str], None]] = None) -> tuple[bool, str]:
    hf = get_tool_paths().get("hyperframes")
    if not hf:
        return False, "HyperFrames CLI not found."
    cmd = [hf, "lint", str(comp_dir)]
    _emit(log_cb, f"Running HyperFrames lint on {comp_dir.name}...")
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=90,
        env=build_subprocess_env(),
    )
    out = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
    return proc.returncode == 0, out.strip()


def render_with_hyperframes_and_ffmpeg(
    comp_dir: Path,
    final_output_mp4: Path,
    fps: int = 30,
    quality: str = "looks",
    target_duration_sec: Optional[float] = None,
    width: int = 1080,
    height: int = 1920,
    temp_dir: Optional[Path] = None,
    cancel_event: Optional[threading.Event] = None,
    log_cb: Optional[Callable[[str], None]] = None,
) -> dict:
    """Render HyperFrames composition to MP4, then polish with FFmpeg for Instagram Reels."""
    tools = get_tool_paths()
    hf = tools.get("hyperframes")
    ffmpeg = tools.get("ffmpeg")
    if not hf:
        raise RuntimeError("HyperFrames CLI not found. Install globally with `npm install -g hyperframes`.")
    if not ffmpeg:
        raise RuntimeError("FFmpeg not found. Please install FFmpeg.")

    final_output_mp4.parent.mkdir(parents=True, exist_ok=True)
    raw_dir = temp_dir or final_output_mp4.parent
    raw_dir.mkdir(parents=True, exist_ok=True)
    raw_mp4 = raw_dir / f"{final_output_mp4.stem}_hf_raw.mp4"

    # 1. Lint first
    if cancel_event and cancel_event.is_set():
        raise RenderCancelledError("Render cancelled before lint.")
    lint_ok, lint_out = run_hyperframes_lint(comp_dir, log_cb=log_cb)
    if not lint_ok:
        _emit(log_cb, f"HyperFrames lint reported issues:\n{lint_out[-1200:]}")
    else:
        _emit(log_cb, "HyperFrames lint passed (0 errors).")

    # 2. Render composition via HyperFrames CLI (cancellable)
    cmd = [
        hf,
        "render",
        str(comp_dir),
        "--output",
        str(raw_mp4),
        "--fps",
        str(int(fps)),
        "--quality",
        quality if quality in ("draft", "looks", "delivery") else "looks",
        "--no-browser-gpu",
        "--workers",
        str(config.HYPERFRAMES_WORKERS),
    ]
    _emit(
        log_cb,
        f"Rendering via HyperFrames ({width}x{height}, {fps}fps, quality={quality}, workers={config.HYPERFRAMES_WORKERS})...",
    )
    try:
        rc, out = _run_cancellable_cmd(
            cmd,
            timeout_sec=config.RENDER_TIMEOUT_SEC,
            cancel_event=cancel_event,
            log_cb=log_cb,
            stage_label="HyperFrames render",
        )
        if rc != 0 or not raw_mp4.exists():
            raise RuntimeError(f"HyperFrames render failed:\n{out[-1500:]}")

        _emit(log_cb, "HyperFrames render completed. Finalizing Instagram-ready MP4 with FFmpeg...")

        # 3. FFmpeg Instagram delivery pass: H.264 High, yuv420p, AAC 48kHz, +faststart, exact 1080x1920
        ff_cmd = [
            ffmpeg,
            "-y",
            "-i",
            str(raw_mp4),
            "-vf",
            f"scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,format=yuv420p",
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "19",
            "-profile:v",
            "high",
            "-level",
            "4.1",
            "-r",
            str(int(fps)),
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "48000",
            "-ac",
            "2",
            "-movflags",
            "+faststart",
        ]
        if target_duration_sec and target_duration_sec > 0:
            ff_cmd.extend(["-t", f"{target_duration_sec:.3f}"])
        ff_cmd.append(str(final_output_mp4))

        ff_rc, ff_out = _run_cancellable_cmd(
            ff_cmd,
            timeout_sec=300,
            cancel_event=cancel_event,
            log_cb=log_cb,
            stage_label="FFmpeg encoding",
        )
        if ff_rc != 0 or not final_output_mp4.exists():
            raise RuntimeError(f"FFmpeg Instagram encoding pass failed:\n{ff_out[-1200:]}")
    finally:
        try:
            raw_mp4.unlink(missing_ok=True)
        except Exception:
            pass

    info = probe_media_info(final_output_mp4)
    info["filename"] = final_output_mp4.name
    info["lint_passed"] = lint_ok
    info["engine"] = "HyperFrames + FFmpeg"
    _emit(
        log_cb,
        f"Export ready: {final_output_mp4.name} ({info.get('width')}x{info.get('height')}, {info.get('duration_sec')}s)",
    )
    return info
