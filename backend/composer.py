"""HyperFrames HTML/CSS/GSAP composition generator for Anantverse Studio.

Strictly follows the verified HyperFrames v0.10.63 composition schema:
- hyperframes.json
- index.html with data-composition-id="main", data-width, data-height, data-start, data-duration
- Local vendor/gsap.min.js and local fonts/ so renders work reliably offline
- Paused GSAP timeline registered on window.__timelines["main"]
"""

from __future__ import annotations

import html
import json
import shutil
from pathlib import Path
from typing import List, Optional, Tuple

from backend.config import FONTS_DIR, VENDOR_DIR
from backend.models import Project, Scene, SubtitleCue
from backend.poetry import compute_scene_durations, detect_script
from backend.storage import get_project_dir, safe_resolve_within


def _copy_if_exists(src: Path, dst: Path) -> bool:
    if src.exists():
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        return True
    return False


def resolve_target_duration(project: Project) -> Tuple[List[float], float]:
    """Compute scene durations and total film duration respecting 15/30/60/auto preset."""
    preset = project.render.duration_preset
    title_sec = project.aesthetic.title_card_sec if project.aesthetic.show_title_card else 0.0
    voice_dur = project.voice.duration_sec or 0.0

    if preset == "auto":
        if voice_dur > 0:
            target = round(voice_dur + title_sec + 1.4, 2)
        elif project.scenes:
            sum_sc = sum(max(2.0, s.duration_sec) for s in project.scenes)
            target = round(sum_sc + title_sec, 2)
        else:
            target = 15.0
    else:
        target = float(preset)

    scene_texts = [s.poetry_text for s in project.scenes]
    if not scene_texts:
        return [], target

    # If user explicitly adjusted durations in 'auto' mode without voice, preserve them
    if preset == "auto" and voice_dur <= 0:
        durs = [round(max(2.0, s.duration_sec), 2) for s in project.scenes]
        return durs, round(sum(durs) + title_sec, 2)

    return compute_scene_durations(scene_texts, target_total_sec=target, title_card_sec=title_sec)


def _camera_motion_js(element_id: str, movement: str, zoom: float, start: float, duration: float) -> str:
    z = max(1.02, min(1.22, float(zoom or 1.09)))
    if movement == "slow_zoom_in":
        from_vars = '{ scale: 1.0, x: 0, y: 0 }'
        to_vars = f'{{ scale: {z:.3f}, x: 0, y: 0, duration: {duration:.3f}, ease: "none" }}'
    elif movement == "slow_zoom_out":
        from_vars = f'{{ scale: {z:.3f}, x: 0, y: 0 }}'
        to_vars = f'{{ scale: 1.0, x: 0, y: 0, duration: {duration:.3f}, ease: "none" }}'
    elif movement == "pan_up":
        from_vars = f'{{ scale: {z:.3f}, x: 0, y: 34 }}'
        to_vars = f'{{ scale: {z:.3f}, x: 0, y: -34, duration: {duration:.3f}, ease: "none" }}'
    elif movement == "pan_down":
        from_vars = f'{{ scale: {z:.3f}, x: 0, y: -34 }}'
        to_vars = f'{{ scale: {z:.3f}, x: 0, y: 34, duration: {duration:.3f}, ease: "none" }}'
    elif movement == "pan_left":
        from_vars = f'{{ scale: {z:.3f}, x: 30, y: 0 }}'
        to_vars = f'{{ scale: {z:.3f}, x: -30, y: 0, duration: {duration:.3f}, ease: "none" }}'
    elif movement == "pan_right":
        from_vars = f'{{ scale: {z:.3f}, x: -30, y: 0 }}'
        to_vars = f'{{ scale: {z:.3f}, x: 30, y: 0, duration: {duration:.3f}, ease: "none" }}'
    else:
        return ""
    return f'tl.fromTo("#{element_id}", {from_vars}, {to_vars}, {start:.3f});'


def _font_face_css(comp_fonts_dir: Path) -> str:
    rules: List[str] = []
    font_map = [
        ("Cormorant Garamond", "CormorantGaramond-Regular.ttf", "normal", "300 700"),
        ("Cormorant Garamond", "CormorantGaramond-Italic.ttf", "italic", "300 700"),
        ("Noto Serif Devanagari", "NotoSerifDevanagari.ttf", "normal", "300 700"),
        ("Noto Sans Devanagari", "NotoSansDevanagari.ttf", "normal", "300 700"),
        ("Noto Nastaliq Urdu", "NotoNastaliqUrdu.ttf", "normal", "400 700"),
        ("Inter", "Inter.ttf", "normal", "300 700"),
    ]
    for family, filename, style, weight in font_map:
        src = FONTS_DIR / filename
        if src.exists():
            shutil.copy2(src, comp_fonts_dir / filename)
            rules.append(
                f"""@font-face {{
  font-family: '{family}';
  src: url('fonts/{filename}') format('truetype');
  font-style: {style};
  font-weight: {weight};
  font-display: block;
}}"""
            )
    return "\n".join(rules)


def _script_class(script: str) -> str:
    if script == "urdu":
        return "script-urdu"
    if script == "devanagari":
        return "script-devanagari"
    return "script-roman"


def _subtitle_font_size(cue: SubtitleCue, project: Project) -> int:
    st = project.subtitle_style
    if cue.script == "urdu":
        return st.font_size_urdu
    if cue.script == "devanagari":
        return st.font_size_devanagari
    return st.font_size_roman


def build_hyperframes_project(
    project: Project,
    master_audio_path: Optional[Path] = None,
    output_dir: Optional[Path] = None,
) -> Tuple[Path, float]:
    """Generate a self-contained HyperFrames composition directory."""
    proj_dir = get_project_dir(project.id)
    comp_dir = output_dir or (proj_dir / "composition")
    if comp_dir.exists():
        # Clear generated assets/fonts safely to keep composition clean
        for sub in ("assets", "fonts", "vendor"):
            sub_p = comp_dir / sub
            if sub_p.exists():
                shutil.rmtree(sub_p)
    assets_dir = comp_dir / "assets"
    fonts_dir = comp_dir / "fonts"
    vendor_dir = comp_dir / "vendor"
    for d in (comp_dir, assets_dir, fonts_dir, vendor_dir):
        d.mkdir(parents=True, exist_ok=True)

    # Copy local GSAP
    gsap_src = VENDOR_DIR / "gsap.min.js"
    gsap_tag = '<script src="https://cdn.jsdelivr.net/npm/gsap@3.15.0/dist/gsap.min.js"></script>'
    if _copy_if_exists(gsap_src, vendor_dir / "gsap.min.js"):
        gsap_tag = '<script src="vendor/gsap.min.js"></script>'

    # Copy fonts
    font_css = _font_face_css(fonts_dir)

    # Write hyperframes.json
    hf_config = {
        "$schema": "https://hyperframes.heygen.com/schema/hyperframes.json",
        "registry": "https://raw.githubusercontent.com/heygen-com/hyperframes/main/registry",
        "paths": {"blocks": "compositions", "components": "compositions/components", "assets": "assets"},
        "media": {"autoProxy": False},
    }
    (comp_dir / "hyperframes.json").write_text(json.dumps(hf_config, indent=2), encoding="utf-8")

    width = int(project.render.width or 1080)
    height = int(project.render.height or 1920)
    fps = int(project.render.fps or 30)
    aes = project.aesthetic
    st = project.subtitle_style

    scene_durs, total_dur = resolve_target_duration(project)
    title_sec = float(aes.title_card_sec) if aes.show_title_card else 0.0

    # Copy master audio if supplied
    audio_html = ""
    if master_audio_path and master_audio_path.exists():
        ext = master_audio_path.suffix.lower() or ".wav"
        dest_audio = assets_dir / f"master_audio{ext}"
        shutil.copy2(master_audio_path, dest_audio)
        audio_html = (
            f'<audio id="master-audio" class="clip" src="assets/master_audio{ext}" '
            f'data-start="0" data-duration="{total_dur:.3f}" data-track-index="5" data-volume="1"></audio>'
        )

    # Build scenes HTML + GSAP commands
    scenes_html_parts: List[str] = []
    gsap_cmds: List[str] = []

    gray_pct = round((aes.grayscale_amount if aes.grayscale else 0.0) * 100, 1)
    media_filter = (
        f"grayscale({gray_pct}%) contrast({aes.contrast:.2f}) brightness({aes.brightness:.2f})"
    )

    # Background title card (optional opening visual over dark obsidian or first scene)
    cursor = title_sec
    if aes.show_title_card and title_sec > 0.4:
        safe_title = html.escape(project.title.strip() or "ANANTVERSE")
        safe_credit = html.escape(project.poet_credit.strip() or aes.handle_text)
        t_class = _script_class(detect_script(project.title))
        t_dir = ' dir="rtl"' if detect_script(project.title) == "urdu" else ""
        scenes_html_parts.append(
            f"""      <div id="title-card" class="clip title-card" data-start="0" data-duration="{title_sec:.3f}" data-track-index="3">
        <div class="title-inner">
          <div class="title-eyebrow">ANANTVERSE STUDIO</div>
          <div class="title-rule"></div>
          <h1 class="title-heading {t_class}"{t_dir}>{safe_title}</h1>
          <div class="title-credit">{safe_credit}</div>
        </div>
      </div>"""
        )
        in_d = min(0.55, title_sec * 0.3)
        out_d = min(0.55, title_sec * 0.3)
        out_st = max(in_d, title_sec - out_d)
        gsap_cmds.append(
            f'tl.fromTo("#title-card", {{ opacity: 0, y: 12 }}, {{ opacity: 1, y: 0, duration: {in_d:.3f}, ease: "power2.out" }}, 0);'
        )
        gsap_cmds.append(
            f'tl.to("#title-card", {{ opacity: 0, duration: {out_d:.3f}, ease: "power2.in" }}, {out_st:.3f});'
        )

    # Scenes
    for idx, scene in enumerate(project.scenes):
        dur = scene_durs[idx] if idx < len(scene_durs) else max(2.0, scene.duration_sec)
        overlap = 0.55 if scene.transition in ("crossfade", "dissolve") and idx > 0 else 0.0
        st_time = max(0.0, cursor - overlap)
        clip_dur = round(dur + overlap, 3)
        cursor += dur

        scene_el_id = f"scene-{idx}"
        media_el_id = f"media-{idx}"

        copied_rel: Optional[str] = None
        if scene.asset_path:
            try:
                src_asset = safe_resolve_within(proj_dir, scene.asset_path)
                if src_asset.exists():
                    dest_name = f"scene_{idx:02d}{src_asset.suffix.lower()}"
                    shutil.copy2(src_asset, assets_dir / dest_name)
                    copied_rel = f"assets/{dest_name}"
            except Exception:
                copied_rel = None

        if copied_rel and scene.asset_type == "video":
            inner_html = (
                f'<video id="{media_el_id}" class="clip scene-media scene-video" '
                f'src="{copied_rel}" muted playsinline loop '
                f'data-start="{st_time:.3f}" data-duration="{clip_dur:.3f}" data-media-start="0" '
                f'data-track-index="0" style="object-position:{html.escape(scene.object_position)};"></video>'
            )
            media_motion_id = media_el_id
        elif copied_rel:
            inner_html = (
                f'<img id="{media_el_id}" class="scene-media" src="{copied_rel}" alt="" '
                f'style="object-position:{html.escape(scene.object_position)};" />'
            )
            media_motion_id = media_el_id
        else:
            # Honest minimal obsidian architectural backdrop when scene is prompt_only
            inner_html = (
                f'<div id="{media_el_id}" class="scene-media prompt-only-plate">'
                f'<div class="plate-arch"></div>'
                f'</div>'
            )
            media_motion_id = media_el_id

        scenes_html_parts.append(
            f"""      <div id="{scene_el_id}" class="clip scene-layer" data-start="{st_time:.3f}" data-duration="{clip_dur:.3f}" data-track-index="{idx % 2}">
        {inner_html}
      </div>"""
        )

        # Fade transitions (calm, royal — never flashy)
        if scene.transition == "fade_black":
            fi = min(0.75, clip_dur * 0.25)
            fo = min(0.75, clip_dur * 0.25)
            gsap_cmds.append(
                f'tl.fromTo("#{scene_el_id}", {{ opacity: 0 }}, {{ opacity: 1, duration: {fi:.3f}, ease: "power1.inOut" }}, {st_time:.3f});'
            )
            gsap_cmds.append(
                f'tl.to("#{scene_el_id}", {{ opacity: 0, duration: {fo:.3f}, ease: "power1.inOut" }}, {max(st_time, st_time + clip_dur - fo):.3f});'
            )
        elif scene.transition in ("crossfade", "dissolve"):
            fi = min(0.65, clip_dur * 0.22)
            gsap_cmds.append(
                f'tl.fromTo("#{scene_el_id}", {{ opacity: 0 }}, {{ opacity: 1, duration: {fi:.3f}, ease: "power1.out" }}, {st_time:.3f});'
            )
            if idx == len(project.scenes) - 1:
                fo = min(0.9, clip_dur * 0.28)
                gsap_cmds.append(
                    f'tl.to("#{scene_el_id}", {{ opacity: 0, duration: {fo:.3f}, ease: "power1.in" }}, {max(st_time, st_time + clip_dur - fo):.3f});'
                )
        else:
            gsap_cmds.append(f'tl.set("#{scene_el_id}", {{ opacity: 1 }}, {st_time:.3f});')

        # Subtle Ken Burns camera motion
        cam_js = _camera_motion_js(media_motion_id, scene.camera_movement, scene.zoom_strength, st_time, clip_dur)
        if cam_js:
            gsap_cmds.append(cam_js)

    # Subtitles
    subtitle_html_parts: List[str] = []
    if st.enabled:
        cues = list(project.subtitles)
        if not cues and project.scenes:
            # Fallback: display scene poetry lines directly across each scene's duration
            sc_cursor = title_sec
            for i, sc in enumerate(project.scenes):
                d = scene_durs[i] if i < len(scene_durs) else sc.duration_sec
                cues.append(
                    SubtitleCue(
                        id=f"auto-sc-{i}",
                        start_sec=round(sc_cursor + 0.15, 2),
                        end_sec=round(max(sc_cursor + 0.8, sc_cursor + d - 0.15), 2),
                        text=sc.poetry_text,
                        script=sc.script,
                        source="poetry_synced",
                    )
                )
                sc_cursor += d

        pos_class = {
            "lower_third": "sub-lower",
            "center": "sub-center",
            "upper_lower": "sub-upper-lower",
        }.get(st.position, "sub-center")

        for i, cue in enumerate(cues):
            c_start = max(0.0, float(cue.start_sec))
            c_end = min(total_dur, max(c_start + 0.35, float(cue.end_sec)))
            if c_start >= total_dur:
                continue
            c_dur = round(c_end - c_start, 3)
            cid = f"sub-{i}"
            script_type = cue.script or detect_script(cue.text)
            s_cls = _script_class(script_type)
            dir_attr = ' dir="rtl"' if script_type == "urdu" else ""
            fsize = _subtitle_font_size(cue, project)
            rendered_text = "<br/>".join(html.escape(ln) for ln in (cue.text or "").splitlines())
            accent_bar = '<div class="sub-crimson-rule"></div>' if st.show_crimson_rule else ""
            scrim_cls = " with-scrim" if st.show_backdrop_scrim else ""
            subtitle_html_parts.append(
                f"""      <div id="{cid}" class="clip subtitle-wrap {pos_class}{scrim_cls}" data-start="{c_start:.3f}" data-duration="{c_dur:.3f}" data-track-index="4">
        <div class="subtitle-box">
          {accent_bar}
          <p class="subtitle-text {s_cls}"{dir_attr} style="font-size:{fsize}px;line-height:{st.line_height:.2f};color:{html.escape(st.color)};">{rendered_text}</p>
        </div>
      </div>"""
            )
            if st.animation == "soft_fade":
                fi = min(0.45, c_dur * 0.22)
                fo = min(0.45, c_dur * 0.22)
                gsap_cmds.append(
                    f'tl.fromTo("#{cid}", {{ opacity: 0, y: 10 }}, {{ opacity: 1, y: 0, duration: {fi:.3f}, ease: "power2.out" }}, {c_start:.3f});'
                )
                gsap_cmds.append(
                    f'tl.to("#{cid}", {{ opacity: 0, y: -6, duration: {fo:.3f}, ease: "power2.in" }}, {max(c_start, c_end - fo):.3f});'
                )
            else:
                gsap_cmds.append(f'tl.set("#{cid}", {{ opacity: 1 }}, {c_start:.3f});')

    # Subtle handle watermark (start after title card so it never duplicates on opening frame)
    handle_html = ""
    if aes.show_handle and aes.handle_text.strip():
        hpos = "handle-top" if aes.handle_position == "top" else "handle-bottom"
        h_start = round(title_sec, 3) if (aes.show_title_card and title_sec > 0.4) else 0.0
        h_dur = round(max(0.5, total_dur - h_start), 3)
        handle_html = (
            f'      <div id="brand-handle" class="clip brand-handle {hpos}" '
            f'data-start="{h_start:.3f}" data-duration="{h_dur:.3f}" data-track-index="6">'
            f'<span class="handle-dot"></span><span>{html.escape(aes.handle_text.strip())}</span></div>'
        )

    hairlines_html = ""
    if aes.show_letterbox_hairlines:
        hairlines_html = """      <div class="royal-frame">
        <div class="frame-line top"></div>
        <div class="frame-line bottom"></div>
      </div>"""

    grain_opacity = max(0.0, min(0.3, float(aes.grain_opacity)))
    vignette_alpha = max(0.0, min(0.95, float(aes.vignette_strength)))
    crimson = html.escape(aes.crimson_accent or "#9E1B32")

    html_doc = f"""<!doctype html>
<html lang="en" data-resolution="portrait">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width={width}, height={height}" />
    <title>{html.escape(project.title)} — ANANTVERSE STUDIO</title>
    {gsap_tag}
    <style>
{font_css}
      :root {{
        --obsidian: #08080A;
        --charcoal: #121216;
        --ivory: #F3EFE8;
        --muted: #A39E96;
        --crimson: {crimson};
      }}
      * {{
        margin: 0;
        padding: 0;
        box-sizing: border-box;
      }}
      html, body {{
        width: {width}px;
        height: {height}px;
        overflow: hidden;
        background: var(--obsidian);
        color: var(--ivory);
        -webkit-font-smoothing: antialiased;
      }}
      #root {{
        position: relative;
        width: {width}px;
        height: {height}px;
        overflow: hidden;
        background: var(--obsidian);
      }}
      .clip {{
        position: absolute;
        inset: 0;
      }}
      .scene-layer {{
        width: {width}px;
        height: {height}px;
        overflow: hidden;
        background: var(--obsidian);
        opacity: 0;
      }}
      .scene-media {{
        position: absolute;
        inset: 0;
        width: 100%;
        height: 100%;
        object-fit: cover;
        filter: {media_filter};
        transform-origin: center center;
        will-change: transform;
      }}
      .prompt-only-plate {{
        background:
          radial-gradient(ellipse at 50% 26%, rgba(210, 205, 198, 0.12) 0%, rgba(18, 18, 22, 0.94) 55%, #070709 100%);
        display: flex;
        align-items: center;
        justify-content: center;
      }}
      .plate-arch {{
        width: 68%;
        height: 76%;
        border: 1px solid rgba(243, 239, 232, 0.08);
        border-radius: 460px 460px 0 0;
        background: linear-gradient(180deg, rgba(255,255,255,0.03), transparent 60%);
      }}
      .vignette-overlay {{
        position: absolute;
        inset: 0;
        pointer-events: none;
        z-index: 20;
        background: radial-gradient(
          ellipse at center,
          rgba(0, 0, 0, 0.12) 30%,
          rgba(0, 0, 0, {vignette_alpha * 0.65:.2f}) 72%,
          rgba(0, 0, 0, {vignette_alpha:.2f}) 100%
        );
      }}
      .grain-overlay {{
        position: absolute;
        inset: 0;
        pointer-events: none;
        z-index: 21;
        opacity: {grain_opacity:.3f};
        background-image:
          repeating-radial-gradient(circle at 17% 32%, rgba(255,255,255,0.6) 0, rgba(0,0,0,0.4) 1px, transparent 2px),
          repeating-radial-gradient(circle at 82% 68%, rgba(255,255,255,0.5) 0, rgba(0,0,0,0.3) 1px, transparent 2px);
        background-size: 3px 3px, 4px 4px;
        mix-blend-mode: overlay;
      }}
      .royal-frame {{
        position: absolute;
        inset: 0;
        pointer-events: none;
        z-index: 30;
      }}
      .frame-line {{
        position: absolute;
        left: 72px;
        right: 72px;
        height: 1px;
        background: linear-gradient(90deg, transparent, rgba(243,239,232,0.22) 22%, var(--crimson) 50%, rgba(243,239,232,0.22) 78%, transparent);
      }}
      .frame-line.top {{ top: 88px; }}
      .frame-line.bottom {{ bottom: 138px; }}

      .brand-handle {{
        inset: auto;
        left: 0;
        right: 0;
        z-index: 45;
        display: flex;
        align-items: center;
        justify-content: center;
        gap: 12px;
        font-family: 'Inter', sans-serif;
        font-size: 23px;
        letter-spacing: 0.22em;
        color: rgba(243, 239, 232, 0.78);
        text-transform: lowercase;
      }}
      .handle-top {{ top: 112px; }}
      .handle-bottom {{ bottom: 162px; }}
      .handle-dot {{
        width: 7px;
        height: 7px;
        border-radius: 50%;
        background: var(--crimson);
        display: inline-block;
      }}

      .title-card {{
        z-index: 40;
        display: flex;
        align-items: center;
        justify-content: center;
        background: radial-gradient(ellipse at center, rgba(16, 16, 20, 0.78), rgba(7, 7, 9, 0.94));
        padding: 0 96px;
        text-align: center;
        opacity: 0;
      }}
      .title-eyebrow {{
        font-family: 'Inter', sans-serif;
        font-size: 20px;
        letter-spacing: 0.42em;
        color: rgba(243, 239, 232, 0.56);
        margin-bottom: 28px;
      }}
      .title-rule {{
        width: 84px;
        height: 2px;
        background: var(--crimson);
        margin: 0 auto 38px auto;
      }}
      .title-heading {{
        font-size: 64px;
        font-weight: 500;
        line-height: 1.38;
        color: var(--ivory);
        letter-spacing: 0.02em;
      }}
      .title-credit {{
        margin-top: 34px;
        font-family: 'Inter', sans-serif;
        font-size: 24px;
        letter-spacing: 0.18em;
        color: rgba(243, 239, 232, 0.65);
      }}

      .subtitle-wrap {{
        z-index: 42;
        display: flex;
        justify-content: center;
        padding: 0 88px;
        opacity: 0;
        pointer-events: none;
      }}
      .sub-center {{ align-items: center; padding-bottom: 40px; }}
      .sub-lower {{ align-items: flex-end; padding-bottom: 300px; }}
      .sub-upper-lower {{ align-items: flex-end; padding-bottom: 460px; }}
      .subtitle-wrap.with-scrim .subtitle-box {{
        background: linear-gradient(180deg, transparent 0%, rgba(8,8,10,0.52) 50%, transparent 100%);
        padding: 46px 44px;
      }}
      .subtitle-box {{
        width: 100%;
        text-align: center;
      }}
      .sub-crimson-rule {{
        width: 64px;
        height: 2px;
        background: var(--crimson);
        margin: 0 auto 26px auto;
        opacity: 0.95;
      }}
      .subtitle-text {{
        text-shadow: 0 4px 28px rgba(0, 0, 0, 0.92), 0 1px 6px rgba(0, 0, 0, 0.85);
        font-weight: 500;
        letter-spacing: 0.015em;
      }}
      .script-devanagari {{
        font-family: 'Noto Serif Devanagari', 'Noto Sans Devanagari', serif;
      }}
      .script-urdu {{
        font-family: 'Noto Nastaliq Urdu', serif;
        line-height: 2.05 !important;
      }}
      .script-roman {{
        font-family: 'Cormorant Garamond', serif;
        font-style: italic;
        font-weight: 500;
        letter-spacing: 0.025em;
      }}
    </style>
  </head>
  <body>
    <div
      id="root"
      data-composition-id="main"
      data-start="0"
      data-duration="{total_dur:.3f}"
      data-width="{width}"
      data-height="{height}"
      data-fps="{fps}"
    >
{chr(10).join(scenes_html_parts)}
      <div class="vignette-overlay"></div>
      <div class="grain-overlay"></div>
{hairlines_html}
{handle_html}
{chr(10).join(subtitle_html_parts)}
      {audio_html}
    </div>
    <script>
      const tl = gsap.timeline({{ paused: true }});
      {chr(10).join("      " + c for c in gsap_cmds)}
      window.__timelines = window.__timelines || {{}};
      window.__timelines["main"] = tl;
      tl.seek(0);
    </script>
  </body>
</html>
"""
    (comp_dir / "index.html").write_text(html_doc, encoding="utf-8")
    return comp_dir, total_dur
