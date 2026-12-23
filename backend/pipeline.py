"""Production render queue: bounded workers, cancellation, persistent logs, temp cleanup."""

from __future__ import annotations

import json
import shutil
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from backend import config, storage_backend
from backend.audio import mix_audio_track
from backend.composer import build_hyperframes_project, resolve_target_duration
from backend.models import Project, utc_now_iso
from backend.renderer import RenderCancelledError, render_with_hyperframes_and_ffmpeg
from backend.storage import (
    ensure_project_subdirs,
    fetch_project_file,
    get_project_dir,
    get_project_temp_dir,
    load_project,
    persist_project_file,
    project_storage_key,
    save_project,
)
from backend.voice import probe_media_duration


@dataclass
class JobState:
    id: str
    project_id: str
    kind: str
    status: str = "queued"  # queued | running | completed | failed | cancelled
    progress_stage: str = "Queued for rendering..."
    logs: List[str] = field(default_factory=list)
    error: Optional[str] = None
    result: Optional[dict] = None
    created_at: str = field(default_factory=utc_now_iso)
    finished_at: Optional[str] = None
    cancel_event: threading.Event = field(default_factory=threading.Event, repr=False)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "project_id": self.project_id,
            "kind": self.kind,
            "status": self.status,
            "progress_stage": self.progress_stage,
            "logs": self.logs[-120:],
            "error": self.error,
            "result": self.result,
            "created_at": self.created_at,
            "finished_at": self.finished_at,
        }


_JOBS: Dict[str, JobState] = {}
_JOBS_LOCK = threading.Lock()
_EXECUTOR = ThreadPoolExecutor(max_workers=config.MAX_CONCURRENT_RENDERS, thread_name_prefix="anantverse-render")


def _persist_job(job: JobState) -> None:
    try:
        proj_dir = ensure_project_subdirs(job.project_id)
        job_file = proj_dir / "jobs" / f"{job.id}.json"
        raw = json.dumps(job.to_dict(), ensure_ascii=False, indent=2)
        job_file.write_text(raw, encoding="utf-8")
        if config.USE_S3:
            storage_backend.put_bytes(
                raw.encode("utf-8"),
                project_storage_key(job.project_id, f"jobs/{job.id}.json"),
                content_type="application/json; charset=utf-8",
            )
    except Exception:
        pass


def create_job(project_id: str, kind: str) -> JobState:
    job = JobState(id=uuid.uuid4().hex[:10], project_id=project_id, kind=kind)
    with _JOBS_LOCK:
        _JOBS[job.id] = job
    _persist_job(job)
    return job


def get_job(job_id: str) -> Optional[JobState]:
    with _JOBS_LOCK:
        return _JOBS.get(job_id)


def get_job_dict(job_id: str, project_id: Optional[str] = None) -> Optional[dict]:
    job = get_job(job_id)
    if job:
        return job.to_dict()
    if project_id:
        try:
            job_file = fetch_project_file(project_id, f"jobs/{job_id}.json")
            if job_file.exists():
                return json.loads(job_file.read_text(encoding="utf-8"))
        except Exception:
            return None
    return None


def list_project_jobs(project_id: str) -> List[dict]:
    results: dict[str, dict] = {}
    with _JOBS_LOCK:
        for job in _JOBS.values():
            if job.project_id == project_id:
                results[job.id] = job.to_dict()

    try:
        proj_dir = ensure_project_subdirs(project_id)
        jobs_dir = proj_dir / "jobs"
        if jobs_dir.exists():
            for jf in jobs_dir.glob("*.json"):
                try:
                    data = json.loads(jf.read_text(encoding="utf-8"))
                    if data.get("id") not in results:
                        results[data["id"]] = data
                except Exception:
                    continue
    except Exception:
        pass

    items = list(results.values())
    items.sort(key=lambda x: x.get("created_at", ""), reverse=True)
    return items[:25]


def cancel_job(job_id: str) -> Optional[JobState]:
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        if not job:
            return None
        if job.status in ("completed", "failed", "cancelled"):
            return job
        job.cancel_event.set()
        if job.status == "queued":
            job.status = "cancelled"
            job.progress_stage = "Cancelled before starting."
            job.finished_at = utc_now_iso()
            job.logs.append(f"[{time.strftime('%H:%M:%S')}] Cancelled while queued.")
        else:
            job.progress_stage = "Cancelling render..."
            job.logs.append(f"[{time.strftime('%H:%M:%S')}] Cancellation requested by user.")
    _persist_job(job)
    return job


def _log(job: JobState, msg: str) -> None:
    stamp = time.strftime("%H:%M:%S")
    with _JOBS_LOCK:
        job.progress_stage = msg
        job.logs.append(f"[{stamp}] {msg}")
    _persist_job(job)


def run_mix_audio_for_project(project: Project) -> Project:
    proj_dir = ensure_project_subdirs(project.id)
    _, total_dur = resolve_target_duration(project)

    voice_path: Optional[Path] = None
    rel_voice = (
        project.voice.generated_path
        if project.voice.source == "edge_tts"
        else (project.voice.imported_path if project.voice.source == "imported" else None)
    )
    if rel_voice:
        cand = fetch_project_file(project.id, rel_voice)
        if cand.exists():
            voice_path = cand

    music_path: Optional[Path] = None
    if project.audio.music_path:
        cand = fetch_project_file(project.id, project.audio.music_path)
        if cand.exists():
            music_path = cand

    title_offset = project.aesthetic.title_card_sec if project.aesthetic.show_title_card else 0.0
    voice_delay = max(0.0, title_offset + 0.15) if voice_path else 0.0

    out_wav = proj_dir / "audio" / "master_audio.wav"
    dur = mix_audio_track(
        output_path=out_wav,
        total_duration_sec=total_dur,
        audio_cfg=project.audio,
        voice_path=voice_path,
        music_path=music_path,
        voice_delay_sec=voice_delay,
    )
    persist_project_file(project.id, "audio/master_audio.wav", out_wav)
    project.audio.mixed_path = "audio/master_audio.wav"
    project.audio.mixed_duration_sec = round(dur, 3)
    return save_project(project)


def execute_render_pipeline(project_id: str, job: JobState) -> dict:
    with _JOBS_LOCK:
        if job.cancel_event.is_set() or job.status == "cancelled":
            job.status = "cancelled"
            job.finished_at = utc_now_iso()
            _persist_job(job)
            return {}
        job.status = "running"
    _persist_job(job)

    temp_work = get_project_temp_dir(project_id, suffix=f"job_{job.id}")
    comp_temp_dir = temp_work / "composition"

    try:
        project = load_project(project_id)
        proj_dir = ensure_project_subdirs(project_id)

        # Ensure all scene media assets are available locally if S3 storage is enabled
        for sc in project.scenes:
            if sc.asset_path:
                fetch_project_file(project_id, sc.asset_path)

        if job.cancel_event.is_set():
            raise RenderCancelledError("Render cancelled.")

        _log(job, "Mixing master audio track (voiceover + music + fades + loudnorm)...")
        project = run_mix_audio_for_project(project)
        master_audio = fetch_project_file(project_id, project.audio.mixed_path) if project.audio.mixed_path else None

        if job.cancel_event.is_set():
            raise RenderCancelledError("Render cancelled.")

        _log(job, "Building HyperFrames 9:16 composition in temporary workspace...")
        comp_dir, total_dur = build_hyperframes_project(
            project,
            master_audio_path=master_audio,
            output_dir=comp_temp_dir,
        )

        ts = time.strftime("%Y%m%d_%H%M%S")
        preset_tag = f"{project.render.duration_preset}s" if project.render.duration_preset != "auto" else "auto"
        out_name = f"anantverse_{project.id[:12]}_{preset_tag}_{ts}.mp4"
        final_mp4 = proj_dir / "renders" / out_name

        info = render_with_hyperframes_and_ffmpeg(
            comp_dir=comp_dir,
            final_output_mp4=final_mp4,
            fps=project.render.fps,
            quality=project.render.quality,
            target_duration_sec=total_dur,
            width=project.render.width,
            height=project.render.height,
            temp_dir=temp_work,
            cancel_event=job.cancel_event,
            log_cb=lambda m: _log(job, m),
        )

        rel_render = f"renders/{out_name}"
        persist_project_file(project_id, rel_render, final_mp4)

        project.render.last_render_path = rel_render
        project.render.last_render_info = info
        save_project(project)

        result = {
            "render_path": rel_render,
            "info": info,
            "duration_sec": probe_media_duration(final_mp4) or total_dur,
            "storage_mode": "s3" if config.USE_S3 else "local",
        }
        with _JOBS_LOCK:
            job.status = "completed"
            job.result = result
            job.finished_at = utc_now_iso()
            job.progress_stage = "Render completed successfully."
            job.logs.append(f"[{time.strftime('%H:%M:%S')}] Render completed successfully.")
        _persist_job(job)
        return result
    except RenderCancelledError as exc:
        with _JOBS_LOCK:
            job.status = "cancelled"
            job.error = str(exc)
            job.finished_at = utc_now_iso()
            job.progress_stage = "Render cancelled."
            job.logs.append(f"[{time.strftime('%H:%M:%S')}] {exc}")
        _persist_job(job)
        return {}
    except Exception as exc:
        with _JOBS_LOCK:
            job.status = "failed"
            job.error = str(exc)
            job.finished_at = utc_now_iso()
            job.progress_stage = f"Failed: {exc}"
            job.logs.append(f"[ERROR] {exc}")
        _persist_job(job)
        raise
    finally:
        # Always clean temporary composition/intermediate render artifacts
        try:
            shutil.rmtree(temp_work, ignore_errors=True)
        except Exception:
            pass


def start_render_job(project_id: str) -> JobState:
    job = create_job(project_id, kind="render")
    _EXECUTOR.submit(_safe_run, execute_render_pipeline, project_id, job)
    return job


def _safe_run(fn, project_id: str, job: JobState) -> None:
    try:
        fn(project_id, job)
    except Exception:
        pass
