"""FastAPI backend server for ANANTVERSE STUDIO (@anant_sayar.07)."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import List, Literal, Optional

from fastapi import Depends, FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from backend import config, storage_backend
from backend.audio import generate_ambient_drone_wav
from backend.composer import build_hyperframes_project, resolve_target_duration
from backend.config import BRAND_HANDLE, BRAND_NAME, FONTS_DIR, FRONTEND_DIR, get_system_capabilities
from backend.models import Project, Scene, SubtitleCue
from backend.pipeline import (
    cancel_job,
    get_job_dict,
    list_project_jobs,
    run_mix_audio_for_project,
    start_render_job,
)
from backend.poetry import (
    compute_scene_durations,
    detect_script,
    recommend_voice_for_script,
    split_poetry_verbatim,
)
from backend.scene_prompts import (
    ProviderNotConfiguredError,
    build_scene_from_text,
    generate_asset_with_provider,
    list_providers,
    regenerate_prompt_for_scene,
)
from backend.security import (
    RateLimitMiddleware,
    SecurityHeadersMiddleware,
    create_media_token,
    require_auth,
    require_auth_or_media_token,
    save_upload_validated,
    verify_api_credentials,
)
from backend.storage import (
    delete_project,
    ensure_project_subdirs,
    fetch_project_file,
    get_project_dir,
    get_project_temp_dir,
    list_projects,
    load_project,
    make_project_id,
    persist_project_file,
    project_storage_key,
    safe_resolve_within,
    sanitize_filename,
    save_project,
)
from backend.subtitles import align_poetry_lines_to_timing, export_srt, export_vtt, transcribe_with_whisper
from backend.visuals import (
    ALLOWED_AUDIO_EXTS,
    ALLOWED_IMAGE_EXTS,
    ALLOWED_VIDEO_EXTS,
    create_atmospheric_sample_plate,
    probe_media_info,
)
from backend.voice import list_voices, probe_media_duration, synthesize_voice_edge_tts

app = FastAPI(
    title=f"{BRAND_NAME} API",
    version="1.1.0",
    docs_url="/docs" if not config.IS_PRODUCTION else None,
    redoc_url=None,
)

# Security & Rate Limiting Middleware
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(RateLimitMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-API-Key"],
)


# ─── Request Schemas ───────────────────────────────────────────────

class AuthVerifyRequest(BaseModel):
    api_key: str = ""


class CreateProjectRequest(BaseModel):
    title: str = "Khamosh Raatein"
    raw_poetry: str = ""
    poet_credit: str = BRAND_HANDLE
    split_mode: Literal["stanza", "delimiter", "manual", "line"] = "stanza"
    duration_preset: Literal["15", "30", "60", "auto"] = "30"


class GenerateScenesRequest(BaseModel):
    split_mode: Optional[Literal["stanza", "delimiter", "manual", "line"]] = None
    preserve_existing_media: bool = True


class ScenePromptRegenRequest(BaseModel):
    direction: str = ""


class ProviderGenerateRequest(BaseModel):
    provider_id: str
    media_type: Literal["image", "video"] = "image"


class VoiceSynthesizeRequest(BaseModel):
    voice_id: Optional[str] = None
    rate_percent: Optional[int] = None
    pitch_hz: Optional[int] = None
    text_override: Optional[str] = None


class SubtitleWhisperRequest(BaseModel):
    model: Literal["tiny", "base", "small", "medium"] = "small"
    language: Literal["hi", "ur", "en", "auto"] = "hi"
    preserve_original_poetry: bool = True


class SubtitlesUpdateRequest(BaseModel):
    subtitles: List[SubtitleCue]


class SplitSceneRequest(BaseModel):
    split_after_line: int = 1


# ─── Health Checks (No Auth Required) ──────────────────────────────

@app.get("/health")
def health_liveness():
    return {
        "status": "ok",
        "service": BRAND_NAME,
        "handle": BRAND_HANDLE,
        "environment": "production" if config.IS_PRODUCTION else "development",
        "storage_mode": "s3" if config.USE_S3 else "local",
    }


@app.get("/health/ready")
def health_readiness():
    caps = get_system_capabilities()
    s3_status = storage_backend.check_s3_health()
    required_tools_ok = all(
        caps.get(t, {}).get("available", False)
        for t in ("ffmpeg", "ffprobe", "hyperframes", "edge_tts", "whisper")
    )
    auth_configured_ok = (not config.AUTH_REQUIRED) or bool(config.API_KEY)
    ready = required_tools_ok and s3_status["ok"] and auth_configured_ok
    return {
        "ready": ready,
        "storage": s3_status,
        "auth_required": config.AUTH_REQUIRED,
        "auth_configured": auth_configured_ok,
        "tools": {
            k: caps.get(k, {}).get("available", False)
            for k in ("ffmpeg", "ffprobe", "hyperframes", "edge_tts", "whisper")
        },
        "local_fonts_count": len(caps.get("local_fonts", [])),
        "gsap_local": caps.get("gsap_local", False),
    }


# ─── Auth Endpoints ────────────────────────────────────────────────

@app.get("/api/auth/status")
def api_auth_status():
    return {
        "auth_required": config.AUTH_REQUIRED,
        "environment": "production" if config.IS_PRODUCTION else "development",
    }


@app.post("/api/auth/verify")
def api_auth_verify(req: AuthVerifyRequest):
    if not config.AUTH_REQUIRED:
        return {"authenticated": True, "auth_required": False, "media_token": ""}
    if not config.API_KEY:
        raise HTTPException(
            status_code=503,
            detail="Server authentication is not configured. Set ANANTVERSE_API_KEY in Railway environment variables.",
        )
    if not verify_api_credentials(x_api_key=req.api_key):
        raise HTTPException(status_code=401, detail="Invalid studio access key.")
    return {
        "authenticated": True,
        "auth_required": True,
        "media_token": create_media_token(project_id="*"),
        "expires_in_sec": config.MEDIA_TOKEN_TTL_SEC,
    }


@app.post("/api/auth/media-token", dependencies=[Depends(require_auth)])
def api_media_token(project_id: Optional[str] = Query(default=None)):
    return {
        "media_token": create_media_token(project_id=project_id or "*"),
        "expires_in_sec": config.MEDIA_TOKEN_TTL_SEC,
    }


# ─── System & Capabilities ─────────────────────────────────────────

@app.get("/api/system/capabilities", dependencies=[Depends(require_auth)])
def api_capabilities():
    return {
        "brand": {"name": BRAND_NAME, "handle": BRAND_HANDLE},
        "tools": get_system_capabilities(),
        "providers": [p.model_dump() for p in list_providers()],
        "limits": {
            "max_image_mb": config.MAX_UPLOAD_IMAGE_MB,
            "max_video_mb": config.MAX_UPLOAD_VIDEO_MB,
            "max_audio_mb": config.MAX_UPLOAD_AUDIO_MB,
            "max_concurrent_renders": config.MAX_CONCURRENT_RENDERS,
        },
    }


@app.get("/api/voices", dependencies=[Depends(require_auth)])
def api_voices(refresh: bool = Query(default=False)):
    return {"voices": list_voices(refresh=refresh)}


@app.get("/api/providers", dependencies=[Depends(require_auth)])
def api_providers():
    # Strictly returns metadata & configured boolean — NEVER exposes API keys
    return {"providers": [p.model_dump() for p in list_providers()]}


# ─── Projects CRUD ─────────────────────────────────────────────────

@app.get("/api/projects", dependencies=[Depends(require_auth)])
def api_list_projects():
    return {"projects": list_projects()}


@app.post("/api/projects", dependencies=[Depends(require_auth)])
def api_create_project(req: CreateProjectRequest):
    pid = make_project_id(req.title)
    ensure_project_subdirs(pid)
    script = detect_script(req.raw_poetry)
    project = Project(
        id=pid,
        title=req.title.strip() or "Untitled Shayari",
        poet_credit=req.poet_credit.strip() or BRAND_HANDLE,
        raw_poetry=req.raw_poetry,
        script=script,
        language_hint="ur" if script == "urdu" else ("hi" if script == "devanagari" else "hi"),
        split_mode=req.split_mode,
    )
    project.voice.voice_id = recommend_voice_for_script(script)
    project.render.duration_preset = req.duration_preset

    if req.raw_poetry.strip():
        chunks = split_poetry_verbatim(req.raw_poetry, req.split_mode)
        target = None if req.duration_preset == "auto" else float(req.duration_preset)
        title_sec = project.aesthetic.title_card_sec if project.aesthetic.show_title_card else 0.0
        durs, _ = compute_scene_durations(chunks, target, title_card_sec=title_sec)
        project.scenes = [
            build_scene_from_text(chunk, i, duration_sec=durs[i], total_scenes=len(chunks))
            for i, chunk in enumerate(chunks)
        ]

    save_project(project)
    return project.model_dump()


@app.get("/api/projects/{project_id}", dependencies=[Depends(require_auth)])
def api_get_project(project_id: str):
    try:
        return load_project(project_id).model_dump()
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Project not found.")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.put("/api/projects/{project_id}", dependencies=[Depends(require_auth)])
def api_update_project(project_id: str, payload: Project):
    if payload.id != project_id:
        raise HTTPException(status_code=400, detail="Project ID mismatch.")
    try:
        payload.script = detect_script(payload.raw_poetry)
        saved = save_project(payload)
        return saved.model_dump()
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.delete("/api/projects/{project_id}", dependencies=[Depends(require_auth)])
def api_delete_project(project_id: str):
    try:
        deleted = delete_project(project_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Project not found.")
        return {"deleted": True, "id": project_id}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# ─── Secure Project Files Serving (Auth Header or Signed Token) ───

@app.get("/api/projects/{project_id}/files/{rel_path:path}", dependencies=[Depends(require_auth_or_media_token)])
def api_serve_project_file(project_id: str, rel_path: str, request: Request, presign: bool = Query(default=False)):
    try:
        # Handle ephemeral composition preview HTML stored in TEMP_DIR
        if rel_path.startswith("composition/"):
            temp_comp = get_project_temp_dir(project_id, suffix="preview")
            target = safe_resolve_within(temp_comp, rel_path)
            if not target.exists():
                proj_dir = get_project_dir(project_id)
                target = safe_resolve_within(proj_dir, rel_path)
            if not target.exists() or not target.is_file():
                raise HTTPException(status_code=404, detail="Composition preview not found. Build preview first.")
            return FileResponse(target)

        if config.USE_S3 and presign:
            key = project_storage_key(project_id, rel_path)
            if not storage_backend.object_exists(key):
                raise HTTPException(status_code=404, detail="File not found in object storage.")
            url = storage_backend.create_presigned_download_url(key, filename=Path(rel_path).name)
            return RedirectResponse(url=url, status_code=307)

        target = fetch_project_file(project_id, rel_path)
        if not target.exists() or not target.is_file():
            raise HTTPException(status_code=404, detail="File not found.")
        return FileResponse(target)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# ─── Scene Generator ───────────────────────────────────────────────

@app.post("/api/projects/{project_id}/scenes/generate", dependencies=[Depends(require_auth)])
def api_generate_scenes(project_id: str, req: GenerateScenesRequest):
    try:
        project = load_project(project_id)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Project not found.")

    if not project.raw_poetry.strip():
        raise HTTPException(status_code=400, detail="Poetry editor is empty. Enter poetry before generating scenes.")

    mode = req.split_mode or project.split_mode
    project.split_mode = mode
    project.script = detect_script(project.raw_poetry)
    chunks = split_poetry_verbatim(project.raw_poetry, mode)

    target = None if project.render.duration_preset == "auto" else float(project.render.duration_preset)
    title_sec = project.aesthetic.title_card_sec if project.aesthetic.show_title_card else 0.0
    durs, _ = compute_scene_durations(chunks, target, title_card_sec=title_sec)

    old_scenes = project.scenes
    new_scenes: List[Scene] = []
    for i, chunk in enumerate(chunks):
        sc = build_scene_from_text(chunk, i, duration_sec=durs[i], total_scenes=len(chunks))
        if req.preserve_existing_media and i < len(old_scenes) and old_scenes[i].asset_path:
            sc.asset_path = old_scenes[i].asset_path
            sc.asset_type = old_scenes[i].asset_type
            sc.asset_status = old_scenes[i].asset_status
            sc.asset_note = old_scenes[i].asset_note
            sc.provider_used = old_scenes[i].provider_used
        new_scenes.append(sc)

    project.scenes = new_scenes
    save_project(project)
    return project.model_dump()


@app.post("/api/projects/{project_id}/scenes/{scene_id}/split", dependencies=[Depends(require_auth)])
def api_split_scene(project_id: str, scene_id: str, req: SplitSceneRequest):
    project = load_project(project_id)
    idx = next((i for i, s in enumerate(project.scenes) if s.id == scene_id), None)
    if idx is None:
        raise HTTPException(status_code=404, detail="Scene not found.")
    scene = project.scenes[idx]
    lines = [ln for ln in scene.poetry_text.splitlines()]
    if len(lines) < 2:
        raise HTTPException(status_code=400, detail="Scene needs at least 2 lines to split.")
    cut = max(1, min(len(lines) - 1, req.split_after_line))
    part1 = "\n".join(lines[:cut]).strip()
    part2 = "\n".join(lines[cut:]).strip()
    half_dur = round(max(2.0, scene.duration_sec / 2.0), 2)
    scene.poetry_text = part1
    scene.duration_sec = half_dur
    scene.script = detect_script(part1)
    regenerate_prompt_for_scene(scene)
    new_sc = build_scene_from_text(part2, idx + 1, duration_sec=half_dur, total_scenes=len(project.scenes) + 1)
    project.scenes.insert(idx + 1, new_sc)
    for i, s in enumerate(project.scenes):
        s.order = i
    save_project(project)
    return project.model_dump()


@app.post("/api/projects/{project_id}/scenes/{scene_id}/regenerate-prompt", dependencies=[Depends(require_auth)])
def api_regen_scene_prompt(project_id: str, scene_id: str, req: ScenePromptRegenRequest):
    project = load_project(project_id)
    scene = next((s for s in project.scenes if s.id == scene_id), None)
    if not scene:
        raise HTTPException(status_code=404, detail="Scene not found.")
    regenerate_prompt_for_scene(scene, user_direction=req.direction)
    save_project(project)
    return project.model_dump()


@app.post("/api/projects/{project_id}/scenes/{scene_id}/generate-media", dependencies=[Depends(require_auth)])
async def api_generate_scene_media(project_id: str, scene_id: str, req: ProviderGenerateRequest):
    project = load_project(project_id)
    scene = next((s for s in project.scenes if s.id == scene_id), None)
    if not scene:
        raise HTTPException(status_code=404, detail="Scene not found.")
    try:
        content, ext = await generate_asset_with_provider(
            provider_id=req.provider_id,
            media_type=req.media_type,
            prompt=scene.visual_prompt,
            negative_prompt=scene.negative_prompt,
            width=project.render.width,
            height=project.render.height,
        )
    except ProviderNotConfiguredError as exc:
        if not scene.asset_path:
            scene.asset_status = "provider_not_configured"
        scene.asset_note = str(exc)
        save_project(project)
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"External provider request failed: {exc}")

    proj_dir = ensure_project_subdirs(project_id)
    filename = f"{scene.id}_{uuid.uuid4().hex[:6]}{ext}"
    out_path = proj_dir / "assets" / filename
    out_path.write_bytes(content)
    rel_path = f"assets/{filename}"
    persist_project_file(project_id, rel_path, out_path)

    scene.asset_path = rel_path
    scene.asset_type = req.media_type
    scene.asset_status = "imported_video" if req.media_type == "video" else "imported_image"
    scene.provider_used = req.provider_id
    scene.asset_note = f"Generated via configured provider '{req.provider_id}'."
    save_project(project)
    return project.model_dump()


@app.post("/api/projects/{project_id}/scenes/{scene_id}/upload-media", dependencies=[Depends(require_auth)])
async def api_upload_scene_media(project_id: str, scene_id: str, file: UploadFile = File(...)):
    project = load_project(project_id)
    scene = next((s for s in project.scenes if s.id == scene_id), None)
    if not scene:
        raise HTTPException(status_code=404, detail="Scene not found.")

    safe_name = sanitize_filename(file.filename or "media.png", fallback="scene_media")
    ext = Path(safe_name).suffix.lower()
    if ext in ALLOWED_IMAGE_EXTS:
        mtype, status, max_mb, allowed = "image", "imported_image", config.MAX_UPLOAD_IMAGE_MB, ALLOWED_IMAGE_EXTS
    elif ext in ALLOWED_VIDEO_EXTS:
        mtype, status, max_mb, allowed = "video", "imported_video", config.MAX_UPLOAD_VIDEO_MB, ALLOWED_VIDEO_EXTS
    else:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported media format '{ext}'. Allowed images: {sorted(ALLOWED_IMAGE_EXTS)}, videos: {sorted(ALLOWED_VIDEO_EXTS)}",
        )

    proj_dir = ensure_project_subdirs(project_id)
    dest = proj_dir / "assets" / f"{scene.id}_{safe_name}"
    await save_upload_validated(file, dest, max_mb=max_mb, media_kind=mtype, allowed_exts=allowed)

    info = probe_media_info(dest)
    if mtype == "video" and (not info.get("duration_sec") or not info.get("width")):
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="Uploaded video could not be decoded by FFprobe.")

    rel_path = f"assets/{dest.name}"
    persist_project_file(project_id, rel_path, dest)

    scene.asset_path = rel_path
    scene.asset_type = mtype
    scene.asset_status = status
    scene.provider_used = "local_import"
    dims = f"{info.get('width')}x{info.get('height')}" if info.get("width") else "unknown dimensions"
    scene.asset_note = f"Imported {mtype}: {file.filename} ({dims})"
    save_project(project)
    return {"project": project.model_dump(), "media_info": info}


@app.delete("/api/projects/{project_id}/scenes/{scene_id}/media", dependencies=[Depends(require_auth)])
def api_clear_scene_media(project_id: str, scene_id: str):
    project = load_project(project_id)
    scene = next((s for s in project.scenes if s.id == scene_id), None)
    if not scene:
        raise HTTPException(status_code=404, detail="Scene not found.")
    scene.asset_path = None
    scene.asset_type = None
    scene.asset_status = "prompt_only"
    scene.provider_used = None
    scene.asset_note = "Prompt only — no image or video imported."
    save_project(project)
    return project.model_dump()


@app.post("/api/projects/{project_id}/scenes/generate-sample-plates", dependencies=[Depends(require_auth)])
def api_generate_sample_plates(project_id: str):
    """Create clearly labeled monochrome test plates for local pipeline verification."""
    project = load_project(project_id)
    if not project.scenes:
        raise HTTPException(status_code=400, detail="Create scenes first before attaching sample plates.")
    proj_dir = ensure_project_subdirs(project_id)
    for i, sc in enumerate(project.scenes):
        if sc.asset_status in ("imported_image", "imported_video") and sc.asset_path:
            continue
        out = proj_dir / "assets" / f"sample_plate_{i + 1:02d}.jpg"
        create_atmospheric_sample_plate(out, variant=i, size=(1080, 1920))
        rel_path = f"assets/{out.name}"
        persist_project_file(project_id, rel_path, out)
        sc.asset_path = rel_path
        sc.asset_type = "image"
        sc.asset_status = "sample_plate"
        sc.provider_used = "local_test_plate"
        sc.asset_note = "Sample monochrome test plate (not AI-generated photography). Replace with real footage/photos in Visual Studio."
    save_project(project)
    return project.model_dump()


# ─── Voice Studio ──────────────────────────────────────────────────

@app.post("/api/projects/{project_id}/voice/synthesize", dependencies=[Depends(require_auth)])
def api_synthesize_voice(project_id: str, req: VoiceSynthesizeRequest):
    project = load_project(project_id)
    proj_dir = ensure_project_subdirs(project_id)

    voice_id = req.voice_id or project.voice.voice_id or recommend_voice_for_script(project.script)
    rate = project.voice.rate_percent if req.rate_percent is None else int(req.rate_percent)
    pitch = project.voice.pitch_hz if req.pitch_hz is None else int(req.pitch_hz)

    if req.text_override and req.text_override.strip():
        text = req.text_override.strip()
    elif project.scenes:
        text = "\n\n".join(s.poetry_text for s in project.scenes if s.poetry_text.strip())
    else:
        text = project.raw_poetry

    if not text.strip():
        raise HTTPException(status_code=400, detail="No poetry text available to synthesize.")

    out_mp3 = proj_dir / "voice" / "voiceover_edge_tts.mp3"
    out_vtt = proj_dir / "subtitles" / "edge_tts_raw.vtt"

    try:
        dur = synthesize_voice_edge_tts(
            text=text,
            output_mp3=out_mp3,
            voice_id=voice_id,
            rate_percent=rate,
            pitch_hz=pitch,
            vtt_output=out_vtt,
        )
    except Exception as exc:
        project.voice.last_error = str(exc)
        save_project(project)
        raise HTTPException(status_code=500, detail=str(exc))

    persist_project_file(project_id, "voice/voiceover_edge_tts.mp3", out_mp3)
    if out_vtt.exists():
        persist_project_file(project_id, "subtitles/edge_tts_raw.vtt", out_vtt)

    project.voice.source = "edge_tts"
    project.voice.voice_id = voice_id
    project.voice.rate_percent = rate
    project.voice.pitch_hz = pitch
    project.voice.generated_path = "voice/voiceover_edge_tts.mp3"
    project.voice.duration_sec = round(dur, 3)
    project.voice.last_error = None
    save_project(project)
    return project.model_dump()


@app.post("/api/projects/{project_id}/voice/upload", dependencies=[Depends(require_auth)])
async def api_upload_voice(project_id: str, file: UploadFile = File(...)):
    project = load_project(project_id)
    safe_name = sanitize_filename(file.filename or "voiceover.wav", fallback="voiceover")
    proj_dir = ensure_project_subdirs(project_id)
    dest = proj_dir / "voice" / f"imported_{safe_name}"
    await save_upload_validated(
        file,
        dest,
        max_mb=config.MAX_UPLOAD_AUDIO_MB,
        media_kind="audio",
        allowed_exts=ALLOWED_AUDIO_EXTS,
    )
    dur = probe_media_duration(dest)
    if dur <= 0:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="Uploaded file could not be read as valid audio.")
    rel_path = f"voice/{dest.name}"
    persist_project_file(project_id, rel_path, dest)

    project.voice.source = "imported"
    project.voice.imported_path = rel_path
    project.voice.duration_sec = round(dur, 3)
    project.voice.last_error = None
    save_project(project)
    return project.model_dump()


# ─── Subtitle Studio (Whisper) ─────────────────────────────────────

@app.post("/api/projects/{project_id}/subtitles/transcribe", dependencies=[Depends(require_auth)])
def api_transcribe_subtitles(project_id: str, req: SubtitleWhisperRequest):
    project = load_project(project_id)
    proj_dir = ensure_project_subdirs(project_id)

    rel_voice = (
        project.voice.imported_path if project.voice.source == "imported" else project.voice.generated_path
    )
    if not rel_voice:
        raise HTTPException(
            status_code=400,
            detail="No voiceover available yet. Generate speech in Voice Studio or upload a recorded voiceover first.",
        )
    voice_file = fetch_project_file(project_id, rel_voice)
    if not voice_file.exists():
        raise HTTPException(status_code=404, detail="Voiceover file is missing.")

    try:
        whisper_cues = transcribe_with_whisper(
            audio_path=voice_file,
            output_dir=proj_dir / "subtitles",
            model=req.model,
            language=req.language,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))

    title_offset = project.aesthetic.title_card_sec if project.aesthetic.show_title_card else 0.0
    _, total_dur = resolve_target_duration(project)
    if req.preserve_original_poetry and project.scenes:
        final_cues = align_poetry_lines_to_timing(
            scenes=project.scenes,
            whisper_cues=whisper_cues,
            voice_duration_sec=project.voice.duration_sec,
            title_offset_sec=title_offset,
            max_end_sec=total_dur,
        )
    else:
        for wc in whisper_cues:
            wc.start_sec = round(wc.start_sec + title_offset, 2)
            wc.end_sec = round(wc.end_sec + title_offset, 2)
        final_cues = whisper_cues

    project.subtitles = final_cues
    srt_path = proj_dir / "subtitles" / "subtitles.srt"
    vtt_path = proj_dir / "subtitles" / "subtitles.vtt"
    srt_path.write_text(export_srt(final_cues), encoding="utf-8")
    vtt_path.write_text(export_vtt(final_cues), encoding="utf-8")
    persist_project_file(project_id, "subtitles/subtitles.srt", srt_path)
    persist_project_file(project_id, "subtitles/subtitles.vtt", vtt_path)
    save_project(project)
    return {"project": project.model_dump(), "raw_whisper_count": len(whisper_cues)}


@app.post("/api/projects/{project_id}/subtitles/sync-poetry", dependencies=[Depends(require_auth)])
def api_sync_poetry_subtitles(project_id: str):
    project = load_project(project_id)
    title_offset = project.aesthetic.title_card_sec if project.aesthetic.show_title_card else 0.0
    _, total_dur = resolve_target_duration(project)
    cues = align_poetry_lines_to_timing(
        scenes=project.scenes,
        whisper_cues=None,
        voice_duration_sec=project.voice.duration_sec,
        title_offset_sec=title_offset,
        max_end_sec=total_dur,
    )
    project.subtitles = cues
    save_project(project)
    return project.model_dump()


@app.put("/api/projects/{project_id}/subtitles", dependencies=[Depends(require_auth)])
def api_update_subtitles(project_id: str, req: SubtitlesUpdateRequest):
    project = load_project(project_id)
    for cue in req.subtitles:
        cue.script = detect_script(cue.text)
    project.subtitles = sorted(req.subtitles, key=lambda c: c.start_sec)
    proj_dir = ensure_project_subdirs(project_id)
    srt_path = proj_dir / "subtitles" / "subtitles.srt"
    vtt_path = proj_dir / "subtitles" / "subtitles.vtt"
    srt_path.write_text(export_srt(project.subtitles), encoding="utf-8")
    vtt_path.write_text(export_vtt(project.subtitles), encoding="utf-8")
    persist_project_file(project_id, "subtitles/subtitles.srt", srt_path)
    persist_project_file(project_id, "subtitles/subtitles.vtt", vtt_path)
    save_project(project)
    return project.model_dump()


@app.get("/api/projects/{project_id}/subtitles/export.{fmt}", dependencies=[Depends(require_auth_or_media_token)])
def api_export_subtitles(project_id: str, fmt: Literal["srt", "vtt"]):
    project = load_project(project_id)
    text = export_srt(project.subtitles) if fmt == "srt" else export_vtt(project.subtitles)
    return PlainTextResponse(
        content=text,
        headers={"Content-Disposition": f'attachment; filename="{project.id}.{fmt}"'},
    )


# ─── Audio Studio ──────────────────────────────────────────────────

@app.post("/api/projects/{project_id}/audio/upload-music", dependencies=[Depends(require_auth)])
async def api_upload_music(project_id: str, file: UploadFile = File(...)):
    project = load_project(project_id)
    safe_name = sanitize_filename(file.filename or "music.mp3", fallback="bgm")
    proj_dir = ensure_project_subdirs(project_id)
    dest = proj_dir / "music" / safe_name
    await save_upload_validated(
        file,
        dest,
        max_mb=config.MAX_UPLOAD_AUDIO_MB,
        media_kind="audio",
        allowed_exts=ALLOWED_AUDIO_EXTS,
    )
    dur = probe_media_duration(dest)
    if dur <= 0:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="Uploaded music file could not be decoded by FFmpeg.")
    rel_path = f"music/{dest.name}"
    persist_project_file(project_id, rel_path, dest)

    project.audio.music_path = rel_path
    project.audio.music_name = file.filename
    project.audio.music_duration_sec = round(dur, 3)
    save_project(project)
    return project.model_dump()


@app.delete("/api/projects/{project_id}/audio/music", dependencies=[Depends(require_auth)])
def api_remove_music(project_id: str):
    project = load_project(project_id)
    project.audio.music_path = None
    project.audio.music_name = None
    project.audio.music_duration_sec = 0.0
    save_project(project)
    return project.model_dump()


@app.post("/api/projects/{project_id}/audio/create-ambient-bed", dependencies=[Depends(require_auth)])
def api_create_ambient_bed(project_id: str):
    project = load_project(project_id)
    proj_dir = ensure_project_subdirs(project_id)
    _, total_dur = resolve_target_duration(project)
    out = proj_dir / "music" / "anantverse_ambient_bed.wav"
    dur = generate_ambient_drone_wav(out, duration_sec=max(15.0, total_dur))
    rel_path = "music/anantverse_ambient_bed.wav"
    persist_project_file(project_id, rel_path, out)

    project.audio.music_path = rel_path
    project.audio.music_name = "Anantverse Ambient Bed (Generated Local Test Tone)"
    project.audio.music_duration_sec = round(dur, 3)
    save_project(project)
    return project.model_dump()


@app.post("/api/projects/{project_id}/audio/mix", dependencies=[Depends(require_auth)])
def api_mix_audio(project_id: str):
    project = load_project(project_id)
    try:
        updated = run_mix_audio_for_project(project)
        return updated.model_dump()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


# ─── Composition & Rendering Jobs ──────────────────────────────────

@app.post("/api/projects/{project_id}/composition/build", dependencies=[Depends(require_auth)])
def api_build_composition(project_id: str):
    project = load_project(project_id)
    for sc in project.scenes:
        if sc.asset_path:
            fetch_project_file(project_id, sc.asset_path)
    master_audio = (
        fetch_project_file(project_id, project.audio.mixed_path)
        if project.audio.mixed_path
        else None
    )
    temp_preview = get_project_temp_dir(project_id, suffix="preview") / "composition"
    comp_dir, total_dur = build_hyperframes_project(
        project,
        master_audio_path=master_audio,
        output_dir=temp_preview,
    )
    return {
        "composition_dir": str(comp_dir),
        "total_duration_sec": total_dur,
        "preview_url": f"/api/projects/{project.id}/files/composition/index.html",
    }


@app.post("/api/projects/{project_id}/render", dependencies=[Depends(require_auth)])
def api_start_render(project_id: str):
    try:
        load_project(project_id)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Project not found.")
    job = start_render_job(project_id)
    return {"job_id": job.id, "status": job.status, "progress_stage": job.progress_stage}


@app.get("/api/projects/{project_id}/jobs", dependencies=[Depends(require_auth)])
def api_list_project_jobs(project_id: str):
    return {"jobs": list_project_jobs(project_id)}


@app.get("/api/jobs/{job_id}", dependencies=[Depends(require_auth)])
def api_get_job(job_id: str, project_id: Optional[str] = Query(default=None)):
    job = get_job_dict(job_id, project_id=project_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    return job


@app.post("/api/jobs/{job_id}/cancel", dependencies=[Depends(require_auth)])
def api_cancel_job(job_id: str):
    job = cancel_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    return job.to_dict()


# ─── Static Fonts & Optional Local Studio Frontend ─────────────────

if FONTS_DIR.exists():
    app.mount("/fonts", StaticFiles(directory=str(FONTS_DIR)), name="fonts")

if config.SERVE_FRONTEND and FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
