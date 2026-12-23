"""Pydantic data models for Anantverse Studio projects."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import List, Literal, Optional
from pydantic import BaseModel, Field


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


ScriptType = Literal["devanagari", "urdu", "roman", "mixed"]
CameraMovement = Literal[
    "slow_zoom_in",
    "slow_zoom_out",
    "pan_up",
    "pan_down",
    "pan_left",
    "pan_right",
    "static",
]
TransitionType = Literal["crossfade", "fade_black", "dissolve", "none"]
AssetStatus = Literal[
    "prompt_only",
    "provider_not_configured",
    "imported_image",
    "imported_video",
    "sample_plate",
]
DurationPreset = Literal["15", "30", "60", "auto"]


class Scene(BaseModel):
    id: str
    order: int
    label: str = ""
    poetry_text: str = ""
    script: ScriptType = "roman"
    mood: str = "melancholic solitude"
    shot_type: str = "medium close-up"
    lighting: str = "low-key moonlight chiaroscuro"
    camera_movement: CameraMovement = "slow_zoom_in"
    transition: TransitionType = "crossfade"
    duration_sec: float = 5.0
    visual_prompt: str = ""
    negative_prompt: str = (
        "cartoon, anime, neon, saturated colors, CGI look, plastic skin, watermark, "
        "random text, blurry face, extra limbs, flashy lens flare, oversharpened HDR"
    )
    asset_status: AssetStatus = "prompt_only"
    asset_path: Optional[str] = None  # relative to project dir
    asset_type: Optional[Literal["image", "video"]] = None
    asset_note: str = "Prompt only — no image or video generated yet."
    provider_used: Optional[str] = None
    object_position: str = "center center"
    zoom_strength: float = 1.09


class SubtitleCue(BaseModel):
    id: str
    start_sec: float
    end_sec: float
    text: str
    script: ScriptType = "roman"
    source: Literal["whisper", "poetry_synced", "manual"] = "manual"


class VoiceConfig(BaseModel):
    source: Literal["edge_tts", "imported", "none"] = "edge_tts"
    voice_id: str = "hi-IN-MadhurNeural"
    rate_percent: int = 0       # -30 to +30
    pitch_hz: int = 0           # -20 to +10
    pause_between_lines_ms: int = 450
    generated_path: Optional[str] = None   # relative to project dir
    imported_path: Optional[str] = None    # relative to project dir
    duration_sec: float = 0.0
    last_error: Optional[str] = None


class AudioConfig(BaseModel):
    music_path: Optional[str] = None       # relative to project dir
    music_name: Optional[str] = None
    music_duration_sec: float = 0.0
    voice_volume: float = 1.0              # 0.0 to 1.5
    music_volume: float = 0.22             # 0.0 to 1.0
    duck_music: bool = True
    music_start_offset_sec: float = 0.0
    music_loop: bool = True
    fade_in_sec: float = 1.2
    fade_out_sec: float = 2.2
    normalize_loudness: bool = True
    mixed_path: Optional[str] = None       # relative to project dir
    mixed_duration_sec: float = 0.0


class AestheticConfig(BaseModel):
    grayscale: bool = True
    grayscale_amount: float = 0.96         # 0 to 1
    contrast: float = 1.12                 # 0.8 to 1.5
    brightness: float = 0.94               # 0.6 to 1.2
    vignette_strength: float = 0.58        # 0 to 1
    grain_opacity: float = 0.075           # 0 to 0.25
    crimson_accent: str = "#9E1B32"
    show_letterbox_hairlines: bool = True
    show_handle: bool = True
    handle_text: str = "@anant_sayar.07"
    handle_position: Literal["top", "bottom"] = "top"
    show_title_card: bool = True
    title_card_sec: float = 2.2


class SubtitleStyle(BaseModel):
    enabled: bool = True
    position: Literal["lower_third", "center", "upper_lower"] = "center"
    font_size_devanagari: int = 50
    font_size_urdu: int = 54
    font_size_roman: int = 44
    line_height: float = 1.55
    color: str = "#F3EFE8"
    show_backdrop_scrim: bool = True
    show_crimson_rule: bool = True
    animation: Literal["soft_fade", "static"] = "soft_fade"


class RenderConfig(BaseModel):
    width: int = 1080
    height: int = 1920
    fps: int = 30
    duration_preset: DurationPreset = "30"
    quality: Literal["draft", "looks", "delivery"] = "looks"
    last_render_path: Optional[str] = None
    last_render_info: Optional[dict] = None
    last_composition_dir: Optional[str] = None


class Project(BaseModel):
    id: str
    title: str = "Untitled Shayari"
    poet_credit: str = "@anant_sayar.07"
    raw_poetry: str = ""
    script: ScriptType = "roman"
    language_hint: Literal["hi", "ur", "en", "auto"] = "hi"
    split_mode: Literal["stanza", "delimiter", "manual", "line"] = "stanza"
    scenes: List[Scene] = Field(default_factory=list)
    subtitles: List[SubtitleCue] = Field(default_factory=list)
    voice: VoiceConfig = Field(default_factory=VoiceConfig)
    audio: AudioConfig = Field(default_factory=AudioConfig)
    aesthetic: AestheticConfig = Field(default_factory=AestheticConfig)
    subtitle_style: SubtitleStyle = Field(default_factory=SubtitleStyle)
    render: RenderConfig = Field(default_factory=RenderConfig)
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)


class ProviderInfo(BaseModel):
    id: str
    name: str
    capabilities: List[Literal["image", "video"]]
    configured: bool
    env_vars_required: List[str]
    note: str
