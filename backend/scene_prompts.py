"""Cinematic B&W visual prompt generator & honest external AI provider registry.

IMPORTANT:
- API keys are read strictly from backend environment variables (.env).
- Keys are NEVER returned to the frontend.
- We NEVER pretend an image or video was generated when only a prompt was created.
"""

from __future__ import annotations

import os
import uuid
from typing import Dict, List, Tuple

import httpx

from backend.models import CameraMovement, ProviderInfo, Scene, TransitionType
from backend.poetry import detect_script

# Keyword-to-cinematic imagery mapping (Hindi, Urdu, Roman Hindi, English cues)
_MOTIF_LIBRARY: List[Tuple[List[str], str, str, str, str]] = [
    (
        ["रात", "raat", "شب", "shab", "अँधेरा", "andhera", "अंधेरा", "स्याह", "चाँद", "चांद", "chand", "چاند", "qamar", "moon", "night"],
        "nocturnal quietude",
        "wide atmospheric shot",
        "silver moonlight cutting through heavy clouds, deep shadow falloff",
        "A solitary silhouette standing near an old arched stone veranda under a cloud-veiled moon, wet courtyard flagstones reflecting dim lantern light, fine mist drifting across dark trees",
    ),
    (
        ["बारिश", "barish", "بارش", "बरसात", "barsaat", "आँसू", "आंसू", "aansu", "آنسو", "नमी", "rain", "tears", "bheeg"],
        "tender grief",
        "intimate close-up",
        "soft overcast window light with backlit rain streaks",
        "Raindrops sliding down an antique rain-streaked glass window at dusk, blurred glowing streetlamp bokeh outside, dark wooden sill with subtle condensation, raw tactile texture",
    ),
    (
        ["ख़ामोशी", "खामोशी", "khamoshi", "خاموشی", "सन्नाटा", "sannata", "चुप", "chup", "तन्हा", "tanha", "تنہا", "अकेला", "akela", "silence", "alone", "solitude"],
        "austere solitude",
        "minimalist wide frame",
        "single-source side key light fading into velvet blackness",
        "An empty heritage room with tall weathered shutters ajar, a single chair resting in a narrow shaft of diagonal light, faint dust motes suspended in still air, timeless quiet",
    ),
    (
        ["याद", "yaad", "یاد", "इंतज़ार", "इंतजार", "intezaar", "انتظار", "ख़्वाब", "ख्वाब", "khwab", "خواب", "लौट", "laut", "memory", "wait"],
        "lingering memory",
        "medium portrait silhouette",
        "soft directional dusk light with gentle haze",
        "A handwritten Urdu/Hindi poetry letter resting beside a cooled ceramic teacup on dark weathered teak, faint breeze stirring a sheer curtain in deep monochrome shadows",
    ),
    (
        ["दिल", "dil", "دل", "इश्क़", "इश्क", "ishq", "عشق", "मोहब्बत", "mohabbat", "محبت", "चाहत", "chahat", "धड़कन", "dhadkan", "love", "heart"],
        "restrained longing",
        "cinematic over-the-shoulder",
        "chiaroscuro window rim light",
        "Two empty wrought-iron chairs facing a mist-covered river ghat at blue hour, soft ripples catching pale sky light, quiet emotional tension without sentimentality",
    ),
    (
        ["राह", "raah", "راہ", "रास्ता", "rasta", "सफ़र", "सफर", "safar", "سفر", "क़दम", "कदम", "qadam", "चल", "chal", "road", "path", "journey"],
        "enduring pilgrimage",
        "low-angle tracking composition",
        "moody twilight backlight through fog",
        "A quiet cobbled lane lined with old haveli walls disappearing into winter fog, a lone figure walking away in a long coat, damp shadows stretching across stone",
    ),
    (
        ["वक्त", "वक़्त", "waqt", "وقت", "ज़माना", "जमाना", "zamana", "ज़िंदगी", "जिंदगी", "zindagi", "زندگی", "उम्र", "umr", "time", "life"],
        "reflective transience",
        "macro still-life",
        "dramatic low-key side lighting",
        "Antique brass pocket watch and dried rose petals resting on dark velvet-textured stone, shallow depth of field, delicate film grain, timeless royal stillness",
    ),
    (
        ["आग", "aag", "آگ", "जल", "jal", "धुआँ", "धुआं", "dhuan", "राख", "raakh", "चिराग़", "चिराग", "chirag", "چراغ", "दीया", "diya", "fire", "lamp", "candle"],
        "fragile devotion",
        "tight atmospheric close-up",
        "warm practical ember glow rendered in rich monochrome tonal range",
        "A single earthen diya / brass oil lamp flickering against an ancient textured stone alcove, delicate wisp of smoke curling upward into dark shadows, velvety blacks",
    ),
]

_FALLBACK_MOTIFS: List[Tuple[str, str, str, str]] = [
    (
        "royal contemplation",
        "cinematic medium wide",
        "soft diffused storm light with deep obsidian shadows",
        "Old stone arches of a quiet North Indian courtyard in overcast twilight, gentle shadow geometry across worn marble floor, serene poetic emptiness",
    ),
    (
        "quiet resilience",
        "editorial portrait framing",
        "rim-lit monochrome silhouette in mist",
        "A solitary tree silhouetted against layered monsoon clouds above a still dark lake, minimal negative space ideal for vertical typography",
    ),
    (
        "nostalgic poise",
        "detail establishing shot",
        "low-key natural side light",
        "Weathered wooden balcony overlooking a misty historic skyline at dawn, subtle drifting smoke, authentic 35mm film grain and silver-gelatin contrast",
    ),
]

_CAMERA_CYCLE: List[CameraMovement] = [
    "slow_zoom_in",
    "pan_up",
    "slow_zoom_out",
    "pan_down",
    "slow_zoom_in",
]

_TRANSITION_CYCLE: List[TransitionType] = [
    "crossfade",
    "fade_black",
    "dissolve",
]

_ROYAL_STYLE_SUFFIX = (
    "Vertical 9:16 composition, authentic black and white 35mm monochrome photography, "
    "shot on Leica M Monochrom with 50mm f/1.4 lens, silver-gelatin print tonal depth, "
    "deep matte obsidian shadows, luminous alabaster highlights, organic fine film grain, "
    "generous clean dark negative space in the center for poetry typography, "
    "realistic documentary photograph, restrained royal minimalism, zero flashy effects, "
    "no text, no captions, no watermark."
)

NEGATIVE_PROMPT_DEFAULT = (
    "cartoon, anime, illustration, painting, 3D render, CGI, plastic skin, neon colors, "
    "oversaturated, flashy lens flare, cyberpunk, watermark, text overlay, typography, "
    "logo, distorted hands, extra limbs, oversharpened HDR, artificial glow"
)


def _match_motif(text: str, idx: int) -> Tuple[str, str, str, str]:
    lower = (text or "").lower()
    for keywords, mood, shot, lighting, subject in _MOTIF_LIBRARY:
        if any(kw in lower for kw in keywords):
            return mood, shot, lighting, subject
    return _FALLBACK_MOTIFS[idx % len(_FALLBACK_MOTIFS)]


def build_scene_from_text(
    poetry_text: str,
    order: int,
    duration_sec: float = 5.0,
    total_scenes: int = 1,
) -> Scene:
    """Create a rich cinematic scene object with honest `prompt_only` status."""
    mood, shot_type, lighting, subject = _match_motif(poetry_text, order)
    script = detect_script(poetry_text)
    cam = _CAMERA_CYCLE[order % len(_CAMERA_CYCLE)]
    if order == 0:
        trans: TransitionType = "fade_black"
    elif order == total_scenes - 1:
        trans = "fade_black"
    else:
        trans = _TRANSITION_CYCLE[order % len(_TRANSITION_CYCLE)]

    prompt = (
        f"{subject}. Shot framing: {shot_type}. Lighting: {lighting}. "
        f"Emotional mood: {mood}. {_ROYAL_STYLE_SUFFIX}"
    )

    label_preview = " ".join(poetry_text.strip().splitlines()[0].split()[:5])
    if len(poetry_text.strip().splitlines()[0].split()) > 5:
        label_preview += "…"

    return Scene(
        id=f"scene-{order + 1}-{uuid.uuid4().hex[:6]}",
        order=order,
        label=label_preview or f"Scene {order + 1}",
        poetry_text=poetry_text,
        script=script,
        mood=mood,
        shot_type=shot_type,
        lighting=lighting,
        camera_movement=cam,
        transition=trans,
        duration_sec=round(max(2.0, duration_sec), 2),
        visual_prompt=prompt,
        negative_prompt=NEGATIVE_PROMPT_DEFAULT,
        asset_status="prompt_only",
        asset_path=None,
        asset_type=None,
        asset_note="Prompt only — no image or video generated yet. Import media or configure an external provider.",
        provider_used=None,
    )


def regenerate_prompt_for_scene(scene: Scene, user_direction: str = "") -> Scene:
    """Refresh a scene's photographic prompt while keeping its poetry untouched."""
    mood, shot_type, lighting, subject = _match_motif(scene.poetry_text, scene.order)
    extra = f" Additional art direction: {user_direction.strip()}." if user_direction.strip() else ""
    scene.mood = mood
    scene.shot_type = shot_type
    scene.lighting = lighting
    scene.visual_prompt = (
        f"{subject}. Shot framing: {shot_type}. Lighting: {lighting}. "
        f"Emotional mood: {mood}.{extra} {_ROYAL_STYLE_SUFFIX}"
    )
    scene.negative_prompt = NEGATIVE_PROMPT_DEFAULT
    return scene


def list_providers() -> List[ProviderInfo]:
    """Return honest provider configuration status WITHOUT exposing any keys."""
    return [
        ProviderInfo(
            id="openai_image",
            name="OpenAI Images (gpt-image-1)",
            capabilities=["image"],
            configured=bool(os.environ.get("OPENAI_API_KEY", "").strip()),
            env_vars_required=["OPENAI_API_KEY"],
            note="Generates vertical PNG stills via OpenAI Images API.",
        ),
        ProviderInfo(
            id="stability_image",
            name="Stability AI (SD3 / Core)",
            capabilities=["image"],
            configured=bool(os.environ.get("STABILITY_API_KEY", "").strip()),
            env_vars_required=["STABILITY_API_KEY"],
            note="Generates 9:16 realistic monochrome stills via Stability REST API.",
        ),
        ProviderInfo(
            id="replicate",
            name="Replicate (Custom Image/Video Model)",
            capabilities=["image", "video"],
            configured=bool(
                os.environ.get("REPLICATE_API_TOKEN", "").strip()
                and (
                    os.environ.get("REPLICATE_IMAGE_MODEL", "").strip()
                    or os.environ.get("REPLICATE_VIDEO_MODEL", "").strip()
                )
            ),
            env_vars_required=["REPLICATE_API_TOKEN", "REPLICATE_IMAGE_MODEL / REPLICATE_VIDEO_MODEL"],
            note="Set model slug in .env to run external predictions.",
        ),
        ProviderInfo(
            id="fal",
            name="Fal.ai (Custom Image/Video Model)",
            capabilities=["image", "video"],
            configured=bool(
                os.environ.get("FAL_KEY", "").strip()
                and (os.environ.get("FAL_IMAGE_MODEL", "").strip() or os.environ.get("FAL_VIDEO_MODEL", "").strip())
            ),
            env_vars_required=["FAL_KEY", "FAL_IMAGE_MODEL / FAL_VIDEO_MODEL"],
            note="Set Fal endpoint slug in .env to run external generation.",
        ),
        ProviderInfo(
            id="custom_http",
            name="Custom HTTP Image/Video Provider",
            capabilities=["image", "video"],
            configured=bool(
                os.environ.get("CUSTOM_IMAGE_API_URL", "").strip()
                or os.environ.get("CUSTOM_VIDEO_API_URL", "").strip()
            ),
            env_vars_required=["CUSTOM_IMAGE_API_URL or CUSTOM_VIDEO_API_URL"],
            note="POSTs {prompt, negative_prompt, width, height} JSON to your configured endpoint.",
        ),
    ]


class ProviderNotConfiguredError(RuntimeError):
    """Raised honestly when a user requests AI generation without configured keys."""


async def generate_asset_with_provider(
    provider_id: str,
    media_type: str,
    prompt: str,
    negative_prompt: str,
    width: int = 1080,
    height: int = 1920,
) -> Tuple[bytes, str]:
    """Call a configured external provider. Never fakes output."""
    providers = {p.id: p for p in list_providers()}
    info = providers.get(provider_id)
    if not info:
        raise ProviderNotConfiguredError(f"Unknown provider '{provider_id}'.")
    if media_type not in info.capabilities:
        raise ProviderNotConfiguredError(
            f"Provider '{info.name}' does not support '{media_type}' generation."
        )
    if not info.configured:
        req = ", ".join(info.env_vars_required)
        raise ProviderNotConfiguredError(
            f"Provider '{info.name}' is not configured. Add {req} to your local .env file and restart Anantverse Studio. "
            "No image or video was generated — the scene remains prompt_only."
        )

    async with httpx.AsyncClient(timeout=120.0) as client:
        if provider_id == "openai_image":
            api_key = os.environ["OPENAI_API_KEY"].strip()
            resp = await client.post(
                "https://api.openai.com/v1/images/generations",
                headers={"Authorization": f"Bearer {api_key}"},
                json={
                    "model": "gpt-image-1",
                    "prompt": prompt,
                    "size": "1024x1536",
                    "n": 1,
                },
            )
            if resp.status_code >= 400:
                raise RuntimeError(f"OpenAI Images API error ({resp.status_code}): {resp.text[:300]}")
            import base64

            data = resp.json()
            item = (data.get("data") or [{}])[0]
            if item.get("b64_json"):
                return base64.b64decode(item["b64_json"]), ".png"
            if item.get("url"):
                img_resp = await client.get(item["url"])
                img_resp.raise_for_status()
                return img_resp.content, ".png"
            raise RuntimeError("OpenAI Images API returned no image payload.")

        if provider_id == "stability_image":
            api_key = os.environ["STABILITY_API_KEY"].strip()
            resp = await client.post(
                "https://api.stability.ai/v2beta/stable-image/generate/core",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Accept": "image/*",
                },
                files={
                    "prompt": (None, prompt),
                    "negative_prompt": (None, negative_prompt),
                    "aspect_ratio": (None, "9:16"),
                    "output_format": (None, "png"),
                },
            )
            if resp.status_code >= 400:
                raise RuntimeError(f"Stability API error ({resp.status_code}): {resp.text[:300]}")
            return resp.content, ".png"

        if provider_id == "custom_http":
            url_env = "CUSTOM_VIDEO_API_URL" if media_type == "video" else "CUSTOM_IMAGE_API_URL"
            key_env = "CUSTOM_VIDEO_API_KEY" if media_type == "video" else "CUSTOM_IMAGE_API_KEY"
            url = os.environ.get(url_env, "").strip()
            if not url:
                raise ProviderNotConfiguredError(f"Missing {url_env} in .env.")
            headers = {"Content-Type": "application/json"}
            key = os.environ.get(key_env, "").strip()
            if key:
                headers["Authorization"] = f"Bearer {key}"
            resp = await client.post(
                url,
                headers=headers,
                json={
                    "prompt": prompt,
                    "negative_prompt": negative_prompt,
                    "width": width,
                    "height": height,
                    "media_type": media_type,
                },
            )
            if resp.status_code >= 400:
                raise RuntimeError(f"Custom provider error ({resp.status_code}): {resp.text[:300]}")
            ctype = resp.headers.get("content-type", "")
            if ctype.startswith("image/"):
                return resp.content, ".png"
            if ctype.startswith("video/"):
                return resp.content, ".mp4"
            raise RuntimeError(
                f"Custom provider returned unsupported content-type '{ctype}'. Expected image/* or video/*."
            )

        raise ProviderNotConfiguredError(
            f"Adapter for '{provider_id}' requires polling model configuration specific to your chosen model slug. "
            "Use OpenAI, Stability, Custom HTTP, or import generated media directly in Visual Studio."
        )
