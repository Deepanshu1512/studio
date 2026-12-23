"""Poetry script detection and verbatim scene splitting.

Never alters, paraphrases, translates, or deletes poetry words.
"""

from __future__ import annotations

import re
from typing import List, Literal, Tuple

from backend.models import ScriptType

_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
_URDU_ARABIC_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")
_LATIN_RE = re.compile(r"[A-Za-z]")
_DELIMITER_RE = re.compile(r"^\s*(?:---+|===+|\*\*\*+|\[scene\]|//)\s*$", re.IGNORECASE | re.MULTILINE)


def detect_script(text: str) -> ScriptType:
    """Detect whether poetry is Devanagari (Hindi), Urdu (Perso-Arabic), Roman, or Mixed."""
    if not text or not text.strip():
        return "roman"
    deva = len(_DEVANAGARI_RE.findall(text))
    urdu = len(_URDU_ARABIC_RE.findall(text))
    latin = len(_LATIN_RE.findall(text))
    total = deva + urdu + latin
    if total == 0:
        return "roman"

    deva_ratio = deva / total
    urdu_ratio = urdu / total
    latin_ratio = latin / total

    if deva_ratio >= 0.65:
        return "devanagari"
    if urdu_ratio >= 0.65:
        return "urdu"
    if latin_ratio >= 0.75:
        return "roman"
    if deva > 0 and urdu == 0 and deva_ratio >= 0.35:
        return "devanagari"
    if urdu > 0 and deva == 0 and urdu_ratio >= 0.35:
        return "urdu"
    return "mixed"


def recommend_voice_for_script(script: ScriptType) -> str:
    if script == "urdu":
        return "ur-PK-AsadNeural"
    if script == "devanagari":
        return "hi-IN-MadhurNeural"
    return "hi-IN-MadhurNeural"


def split_poetry_verbatim(
    raw_poetry: str,
    mode: Literal["stanza", "delimiter", "manual", "line"] = "stanza",
) -> List[str]:
    """Split poetry into scene chunks while keeping every word verbatim.

    - 'delimiter': split on explicit `---`, `===`, `***`, or `[scene]` lines.
    - 'stanza': split on blank lines (or explicit delimiters if present).
    - 'line': one non-empty line per scene.
    - 'manual': keeps text as a single chunk if no delimiter is present.
    """
    normalized = (raw_poetry or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        return []

    if mode == "delimiter" or (mode == "manual" and _DELIMITER_RE.search(normalized)):
        chunks = _DELIMITER_RE.split(normalized)
        return [c.strip("\n") for c in chunks if c.strip()]

    if mode == "manual":
        return [normalized]

    if mode == "line":
        return [ln.strip() for ln in normalized.split("\n") if ln.strip()]

    # stanza mode: honor explicit delimiters first, then blank lines
    if _DELIMITER_RE.search(normalized):
        raw_parts = _DELIMITER_RE.split(normalized)
    else:
        raw_parts = re.split(r"\n\s*\n+", normalized)

    chunks = [p.strip("\n") for p in raw_parts if p.strip()]
    # If single stanza has 4+ lines, gently group into couplets (2 lines per scene) for cinematic pacing
    if len(chunks) == 1:
        lines = [ln.rstrip() for ln in chunks[0].split("\n") if ln.strip()]
        if len(lines) >= 4:
            grouped: List[str] = []
            for i in range(0, len(lines), 2):
                grouped.append("\n".join(lines[i : i + 2]))
            return grouped
    return chunks


def normalize_for_tts(text: str) -> str:
    """Clean only structural scene delimiters for TTS while preserving poetry words."""
    cleaned = _DELIMITER_RE.sub("", text or "")
    cleaned = re.sub(r"\n+", " , ", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip(" ,")
    return cleaned


def estimate_reading_duration(text: str, rate_percent: int = 0) -> float:
    """Estimate natural slow poetic delivery duration in seconds."""
    words = [w for w in re.split(r"\s+", (text or "").strip()) if w]
    if not words:
        return 4.0
    # Poetic Hindi/Urdu delivery averages ~1.55 words/sec with dramatic pauses
    base_wps = 1.55 * (1.0 + (rate_percent / 100.0))
    base_wps = max(0.95, min(2.4, base_wps))
    lines = [ln for ln in (text or "").splitlines() if ln.strip()]
    pause_bonus = max(0, len(lines) - 1) * 0.65 + 1.0
    return round(max(3.5, (len(words) / base_wps) + pause_bonus), 2)


def compute_scene_durations(
    scene_texts: List[str],
    target_total_sec: float | None,
    title_card_sec: float = 0.0,
) -> Tuple[List[float], float]:
    """Distribute durations proportionally across scenes for 15/30/60s or auto."""
    if not scene_texts:
        return [], float(target_total_sec or 15.0)
    weights = [max(2.0, estimate_reading_duration(t)) for t in scene_texts]
    sum_w = sum(weights)
    if target_total_sec is None or target_total_sec <= 0:
        durs = [round(w, 2) for w in weights]
        return durs, round(sum(durs) + title_card_sec, 2)

    usable = max(3.0, target_total_sec - max(0.0, title_card_sec))
    durs = [round((w / sum_w) * usable, 2) for w in weights]
    # Fix rounding drift on the final scene
    drift = round(usable - sum(durs), 2)
    durs[-1] = round(max(1.5, durs[-1] + drift), 2)
    return durs, round(float(target_total_sec), 2)
