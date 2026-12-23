"""Project persistence, temp workspace separation, and S3-compatible asset sync."""

from __future__ import annotations

import json
import re
import shutil
import uuid
from pathlib import Path
from typing import List

from backend import config, storage_backend
from backend.models import Project, utc_now_iso

_SAFE_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{3,64}$")
_PERM_SUBDIRS = ("assets", "voice", "music", "audio", "subtitles", "renders", "jobs")


def make_project_id(title: str = "") -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", (title or "shayari").lower()).strip("-")[:28]
    if not slug:
        slug = "shayari"
    return f"{slug}-{uuid.uuid4().hex[:8]}"


def validate_project_id(project_id: str) -> str:
    if not _SAFE_ID_RE.match(project_id or ""):
        raise ValueError("Invalid project ID.")
    return project_id


def get_project_dir(project_id: str) -> Path:
    validate_project_id(project_id)
    p = (config.PROJECTS_DIR / project_id).resolve()
    if config.PROJECTS_DIR.resolve() not in p.parents:
        raise ValueError("Project path escapes storage directory.")
    return p


def get_project_temp_dir(project_id: str, suffix: str = "") -> Path:
    """Ephemeral working directory separated from permanent project assets."""
    validate_project_id(project_id)
    name = f"{project_id}_{suffix}" if suffix else project_id
    p = (config.TEMP_DIR / name).resolve()
    if config.TEMP_DIR.resolve() not in p.parents:
        raise ValueError("Temp path escapes temp directory.")
    p.mkdir(parents=True, exist_ok=True)
    return p


def ensure_project_subdirs(project_id: str) -> Path:
    root = get_project_dir(project_id)
    for sub in _PERM_SUBDIRS:
        (root / sub).mkdir(parents=True, exist_ok=True)
    return root


def safe_resolve_within(base_dir: Path, rel_path: str) -> Path:
    if not rel_path:
        raise ValueError("Empty path.")
    target = (base_dir / rel_path).resolve()
    if target != base_dir.resolve() and base_dir.resolve() not in target.parents:
        raise ValueError("Path escapes project directory.")
    return target


def project_storage_key(project_id: str, rel_path: str) -> str:
    clean = rel_path.replace("\\", "/").lstrip("/")
    return f"projects/{project_id}/{clean}"


def persist_project_file(project_id: str, rel_path: str, local_path: Path) -> None:
    """Push a permanent project file to S3 when object storage is enabled."""
    if config.USE_S3 and local_path.exists():
        storage_backend.put_file(local_path, project_storage_key(project_id, rel_path))


def fetch_project_file(project_id: str, rel_path: str) -> Path:
    """Ensure a permanent project file exists locally (fetching from S3 if needed)."""
    proj_dir = ensure_project_subdirs(project_id)
    local_path = safe_resolve_within(proj_dir, rel_path)
    if config.USE_S3 and not local_path.exists():
        storage_backend.get_file(project_storage_key(project_id, rel_path), local_path)
    return local_path


def save_project(project: Project) -> Project:
    root = ensure_project_subdirs(project.id)
    project.updated_at = utc_now_iso()
    payload = json.dumps(project.model_dump(), ensure_ascii=False, indent=2)
    meta_file = root / "project.json"
    tmp_file = root / "project.json.tmp"
    tmp_file.write_text(payload, encoding="utf-8")
    tmp_file.replace(meta_file)
    if config.USE_S3:
        storage_backend.put_bytes(
            payload.encode("utf-8"),
            project_storage_key(project.id, "project.json"),
            content_type="application/json; charset=utf-8",
        )
    return project


def load_project(project_id: str) -> Project:
    root = get_project_dir(project_id)
    meta_file = root / "project.json"
    if not meta_file.exists() and config.USE_S3:
        root.mkdir(parents=True, exist_ok=True)
        found = storage_backend.get_file(project_storage_key(project_id, "project.json"), meta_file)
        if not found:
            raise FileNotFoundError(f"Project '{project_id}' not found.")
    if not meta_file.exists():
        raise FileNotFoundError(f"Project '{project_id}' not found.")
    data = json.loads(meta_file.read_text(encoding="utf-8"))
    return Project.model_validate(data)


def list_projects() -> List[dict]:
    items_by_id: dict[str, dict] = {}
    if config.USE_S3:
        for key in storage_backend.list_keys("projects"):
            parts = key.split("/")
            if len(parts) == 3 and parts[0] == "projects" and parts[2] == "project.json":
                pid = parts[1]
                try:
                    p = load_project(pid)
                    items_by_id[p.id] = _project_summary(p.model_dump())
                except Exception:
                    continue
    if config.PROJECTS_DIR.exists():
        for child in config.PROJECTS_DIR.iterdir():
            if not child.is_dir():
                continue
            meta_file = child / "project.json"
            if not meta_file.exists() or child.name in items_by_id:
                continue
            try:
                data = json.loads(meta_file.read_text(encoding="utf-8"))
                pid = data.get("id", child.name)
                items_by_id[pid] = _project_summary(data, fallback_id=child.name)
            except Exception:
                continue
    items = list(items_by_id.values())
    items.sort(key=lambda x: x.get("updated_at", ""), reverse=True)
    return items


def _project_summary(data: dict, fallback_id: str = "") -> dict:
    return {
        "id": data.get("id", fallback_id),
        "title": data.get("title", "Untitled Shayari"),
        "script": data.get("script", "roman"),
        "scene_count": len(data.get("scenes", [])),
        "duration_preset": data.get("render", {}).get("duration_preset", "30"),
        "has_render": bool(data.get("render", {}).get("last_render_path")),
        "updated_at": data.get("updated_at", ""),
        "created_at": data.get("created_at", ""),
    }


def delete_project(project_id: str) -> bool:
    root = get_project_dir(project_id)
    existed = root.exists()
    if existed:
        shutil.rmtree(root)
    if config.USE_S3:
        deleted = storage_backend.delete_prefix(f"projects/{project_id}")
        existed = existed or deleted > 0
    return existed


def sanitize_filename(name: str, fallback: str = "file") -> str:
    stem = Path(name or fallback).stem
    ext = Path(name or fallback).suffix.lower()
    safe_stem = re.sub(r"[^a-zA-Z0-9._-]+", "_", stem).strip("._-")[:60] or fallback
    safe_ext = re.sub(r"[^a-zA-Z0-9.]", "", ext)[:10]
    return f"{safe_stem}{safe_ext}"
