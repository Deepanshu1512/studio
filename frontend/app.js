/* ANANTVERSE STUDIO — Client Controller (@anant_sayar.07) */

const SAMPLE_POETRY = {
  hindi: {
    title: "ख़ामोश रातें",
    poetry: `रात की ख़ामोशी में एक नाम बाकी है,
जो कहा नहीं गया, वो कलाम बाकी है।

---

बारिश ने धो दिए हैं सारे निशान,
फिर भी पलकों पे तेरा शाम-ए-ग़म बाकी है।`,
  },
  urdu: {
    title: "تنہا چاند",
    poetry: `خاموش راتوں میں بھی تیری صدا آتی ہے،
چاند کی روشنی میں تیری یاد ساتی ہے۔

---

ہم نے زمانے سے چھپا کر رکھا ہے تجھے،
دل کے ہر کونے میں تیرا ہی نام آتا ہے۔`,
  },
  roman: {
    title: "Khamosh Ishq",
    poetry: `Raat ki khamoshi mein ek naam baaki hai,
Jo kaha nahi gaya, woh kalaam baaki hai.

---

Waqt ke saath badal jaate hain log yahan,
Par mere alfaaz mein tera intezaar baaki hai.`,
  },
};

const API_BASE = (window.__ANANTVERSE_CONFIG__?.API_BASE_URL || "").replace(/\/+$/, "");
const AUTH_KEY_STORAGE = "anantverse_api_key";

const state = {
  projects: [],
  current: null,
  voices: [],
  providers: [],
  activeSceneIdx: 0,
  renderPollTimer: null,
  activeJobId: null,
  authRequired: false,
  apiKey: sessionStorage.getItem(AUTH_KEY_STORAGE) || "",
  mediaToken: "",
};

const $ = (id) => document.getElementById(id);

function apiUrl(path) {
  return `${API_BASE}${path}`;
}

function mediaUrl(path, cacheBust = false) {
  const url = new URL(apiUrl(path), window.location.origin);
  if (state.mediaToken) url.searchParams.set("token", state.mediaToken);
  if (cacheBust) url.searchParams.set("t", String(Date.now()));
  return API_BASE ? url.toString() : `${url.pathname}${url.search}`;
}

function showToast(msg, type = "info") {
  const el = $("toast");
  el.textContent = msg;
  el.className = `toast show ${type}`;
  clearTimeout(showToast._t);
  showToast._t = setTimeout(() => el.classList.remove("show"), 3600);
}

async function api(path, opts = {}) {
  const headers = new Headers(opts.headers || {});
  if (state.apiKey) {
    headers.set("Authorization", `Bearer ${state.apiKey}`);
  }
  const res = await fetch(apiUrl(path), { ...opts, headers });
  const ctype = res.headers.get("content-type") || "";
  const data = ctype.includes("application/json") ? await res.json() : await res.text();
  if (res.status === 401 && state.authRequired) {
    sessionStorage.removeItem(AUTH_KEY_STORAGE);
    state.apiKey = "";
    state.mediaToken = "";
    showAuthOverlay("Session expired or invalid access key.");
  }
  if (!res.ok) {
    const detail = typeof data === "object" && data?.detail ? data.detail : String(data || res.statusText);
    throw new Error(detail);
  }
  return data;
}

function showAuthOverlay(errMsg = "") {
  $("authOverlay").style.display = "flex";
  $("authError").textContent = errMsg;
  $("btnSignOut").style.display = "none";
}

function hideAuthOverlay() {
  $("authOverlay").style.display = "none";
  $("authError").textContent = "";
  $("btnSignOut").style.display = state.authRequired ? "inline-flex" : "none";
}

async function refreshMediaToken() {
  if (!state.authRequired) return;
  const res = await api("/api/auth/media-token", { method: "POST" });
  state.mediaToken = res.media_token || "";
}

function detectScriptLocal(text) {
  if (/[\u0600-\u06FF\uFB50-\uFDFF\uFE70-\uFEFF]/.test(text || "")) return "urdu";
  if (/[\u0900-\u097F]/.test(text || "")) return "devanagari";
  return "roman";
}

function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function assetBadgeClass(status) {
  if (status === "imported_image" || status === "imported_video") return "badge-ok";
  if (status === "sample_plate") return "badge-warn";
  if (status === "provider_not_configured") return "badge-err";
  return "badge-crimson";
}

function assetBadgeLabel(status) {
  const map = {
    prompt_only: "PROMPT ONLY",
    provider_not_configured: "PROVIDER NOT CONFIGURED",
    imported_image: "IMPORTED IMAGE",
    imported_video: "IMPORTED VIDEO",
    sample_plate: "SAMPLE TEST PLATE",
  };
  return map[status] || status;
}

/* ─── Init ─── */
async function init() {
  bindTabs();
  bindEvents();
  $("authForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const key = $("inputApiKey").value.trim();
    if (!key) return;
    $("btnAuthSubmit").disabled = true;
    try {
      const res = await fetch(apiUrl("/api/auth/verify"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ api_key: key }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.detail || "Invalid access key.");
      }
      state.apiKey = key;
      state.mediaToken = data.media_token || "";
      sessionStorage.setItem(AUTH_KEY_STORAGE, key);
      $("inputApiKey").value = "";
      hideAuthOverlay();
      await bootStudio();
    } catch (err) {
      $("authError").textContent = err.message;
    } finally {
      $("btnAuthSubmit").disabled = false;
    }
  });

  $("btnSignOut").addEventListener("click", () => {
    sessionStorage.removeItem(AUTH_KEY_STORAGE);
    state.apiKey = "";
    state.mediaToken = "";
    showAuthOverlay();
  });

  try {
    const authRes = await fetch(apiUrl("/api/auth/status"));
    const authStatus = await authRes.json();
    state.authRequired = Boolean(authStatus.auth_required);
    if (state.authRequired) {
      if (!state.apiKey) {
        showAuthOverlay();
        return;
      }
      await refreshMediaToken();
      hideAuthOverlay();
    }
    await bootStudio();
  } catch (err) {
    showToast(`Cannot reach backend API (${API_BASE || "same-origin"}): ${err.message}`, "err");
  }
}

async function bootStudio() {
  await Promise.all([loadCapabilities(), loadVoices(false)]);
  await loadProjects();
}

async function loadCapabilities() {
  try {
    const data = await api("/api/system/capabilities");
    state.providers = data.providers || [];
    const bar = $("toolStatusBar");
    const tools = data.tools || {};
    const names = [
      ["hyperframes", "HF"],
      ["ffmpeg", "FFmpeg"],
      ["whisper", "Whisper"],
      ["edge_tts", "TTS"],
    ];
    bar.innerHTML = names
      .map(([k, lbl]) => {
        const ok = Boolean(tools[k]?.available);
        return `<span class="tool-pill ${ok ? "ok" : ""}" title="${esc(tools[k]?.version || "Missing")}"><span class="dot"></span>${lbl}</span>`;
      })
      .join("");
    renderProviders();
  } catch (e) {
    console.warn("Capabilities load error:", e);
  }
}

async function loadVoices(refresh = false) {
  try {
    const data = await api(`/api/voices?refresh=${refresh}`);
    state.voices = data.voices || [];
    const sel = $("selectVoice");
    const cur = state.current?.voice?.voice_id || sel.value;
    sel.innerHTML = state.voices
      .map((v) => `<option value="${esc(v.id)}">${esc(v.label)} — ${esc(v.recommended_for)}</option>`)
      .join("");
    if (cur) sel.value = cur;
    if (refresh) showToast("Voice list refreshed from Edge TTS.", "ok");
  } catch (e) {
    showToast(`Failed to load voices: ${e.message}`, "err");
  }
}

async function loadProjects(selectId = null) {
  const data = await api("/api/projects");
  state.projects = data.projects || [];
  const sel = $("projectSelect");
  if (state.projects.length === 0) {
    // Auto-create initial royal sample project on first launch
    const created = await api("/api/projects", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        title: SAMPLE_POETRY.roman.title,
        raw_poetry: SAMPLE_POETRY.roman.poetry,
        poet_credit: "@anant_sayar.07",
        split_mode: "delimiter",
        duration_preset: "30",
      }),
    });
    state.projects = [{ id: created.id, title: created.title }];
    selectId = created.id;
  }
  sel.innerHTML = state.projects
    .map((p) => `<option value="${esc(p.id)}">${esc(p.title)}</option>`)
    .join("");
  const target = selectId || state.projects[0].id;
  sel.value = target;
  await openProject(target);
}

async function openProject(projectId) {
  const proj = await api(`/api/projects/${projectId}`);
  state.current = proj;
  state.activeSceneIdx = 0;
  syncFormFromProject();
  renderAll();
}

function collectFormIntoProject() {
  const p = state.current;
  if (!p) return null;
  p.title = $("inputTitle").value.trim() || "Untitled Shayari";
  p.poet_credit = $("inputCredit").value.trim() || "@anant_sayar.07";
  p.raw_poetry = $("inputPoetry").value;
  p.split_mode = $("selectSplitMode").value;
  p.render.duration_preset = $("selectPoetryPreset").value;

  p.voice.voice_id = $("selectVoice").value || p.voice.voice_id;
  p.voice.source = $("selectVoiceSource").value;
  p.voice.rate_percent = Number($("rangeVoiceRate").value);
  p.voice.pitch_hz = Number($("rangeVoicePitch").value);

  p.aesthetic.grayscale_amount = Number($("rangeGray").value) / 100;
  p.aesthetic.grayscale = p.aesthetic.grayscale_amount > 0.02;
  p.aesthetic.contrast = Number($("rangeContrast").value);
  p.aesthetic.brightness = Number($("rangeBrightness").value);
  p.aesthetic.vignette_strength = Number($("rangeVignette").value) / 100;
  p.aesthetic.grain_opacity = Number($("rangeGrain").value) / 100;
  p.aesthetic.crimson_accent = $("inputCrimson").value;
  p.aesthetic.show_title_card = $("chkTitleCard").checked;
  p.aesthetic.show_letterbox_hairlines = $("chkHairlines").checked;
  p.aesthetic.show_handle = $("chkHandle").checked;
  p.aesthetic.title_card_sec = Number($("inputTitleSec").value || 0);
  p.aesthetic.handle_position = $("selectHandlePos").value;

  p.subtitle_style.enabled = $("chkSubEnabled").checked;
  p.subtitle_style.position = $("selectSubPos").value;
  p.subtitle_style.font_size_devanagari = Number($("inputFontDeva").value || 50);
  p.subtitle_style.font_size_urdu = Number($("inputFontUrdu").value || 54);
  p.subtitle_style.font_size_roman = Number($("inputFontRoman").value || 44);
  p.subtitle_style.show_backdrop_scrim = $("chkSubScrim").checked;
  p.subtitle_style.show_crimson_rule = $("chkSubRule").checked;

  p.audio.voice_volume = Number($("rangeVoiceVol").value) / 100;
  p.audio.music_volume = Number($("rangeMusicVol").value) / 100;
  p.audio.fade_in_sec = Number($("inputFadeIn").value || 0);
  p.audio.fade_out_sec = Number($("inputFadeOut").value || 0);
  p.audio.music_start_offset_sec = Number($("inputMusicOffset").value || 0);
  p.audio.duck_music = $("chkDuckMusic").checked;
  p.audio.music_loop = $("chkMusicLoop").checked;
  p.audio.normalize_loudness = $("chkLoudnorm").checked;

  const [w, h] = $("selectResolution").value.split("x").map(Number);
  p.render.width = w || 1080;
  p.render.height = h || 1920;
  p.render.fps = Number($("selectFps").value || 30);
  p.render.quality = $("selectQuality").value;
  return p;
}

async function saveProject(silent = false) {
  const p = collectFormIntoProject();
  if (!p) return;
  const saved = await api(`/api/projects/${p.id}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(p),
  });
  state.current = saved;
  const opt = $("projectSelect").querySelector(`option[value="${saved.id}"]`);
  if (opt) opt.textContent = saved.title;
  if (!silent) showToast("Project saved.", "ok");
  updateLivePreview();
}

function syncFormFromProject() {
  const p = state.current;
  if (!p) return;
  $("inputTitle").value = p.title || "";
  $("inputCredit").value = p.poet_credit || "@anant_sayar.07";
  $("inputPoetry").value = p.raw_poetry || "";
  $("selectSplitMode").value = p.split_mode || "stanza";
  $("selectPoetryPreset").value = p.render.duration_preset || "30";
  updatePoetryScriptUi();

  $("selectVoice").value = p.voice.voice_id || "hi-IN-MadhurNeural";
  $("selectVoiceSource").value = p.voice.source || "edge_tts";
  $("rangeVoiceRate").value = p.voice.rate_percent ?? 0;
  $("valVoiceRate").textContent = `${p.voice.rate_percent >= 0 ? "+" : ""}${p.voice.rate_percent}%`;
  $("rangeVoicePitch").value = p.voice.pitch_hz ?? 0;
  $("valVoicePitch").textContent = `${p.voice.pitch_hz >= 0 ? "+" : ""}${p.voice.pitch_hz} Hz`;

  $("rangeGray").value = Math.round((p.aesthetic.grayscale_amount ?? 0.96) * 100);
  $("valGray").textContent = `${$("rangeGray").value}%`;
  $("rangeContrast").value = p.aesthetic.contrast ?? 1.12;
  $("valContrast").textContent = Number(p.aesthetic.contrast ?? 1.12).toFixed(2);
  $("rangeBrightness").value = p.aesthetic.brightness ?? 0.94;
  $("valBrightness").textContent = Number(p.aesthetic.brightness ?? 0.94).toFixed(2);
  $("rangeVignette").value = Math.round((p.aesthetic.vignette_strength ?? 0.58) * 100);
  $("valVignette").textContent = `${$("rangeVignette").value}%`;
  $("rangeGrain").value = Number(((p.aesthetic.grain_opacity ?? 0.075) * 100).toFixed(1));
  $("valGrain").textContent = `${$("rangeGrain").value}%`;
  $("inputCrimson").value = p.aesthetic.crimson_accent || "#9E1B32";
  $("chkTitleCard").checked = Boolean(p.aesthetic.show_title_card);
  $("chkHairlines").checked = Boolean(p.aesthetic.show_letterbox_hairlines);
  $("chkHandle").checked = Boolean(p.aesthetic.show_handle);
  $("inputTitleSec").value = p.aesthetic.title_card_sec ?? 2.2;
  $("selectHandlePos").value = p.aesthetic.handle_position || "top";

  $("chkSubEnabled").checked = Boolean(p.subtitle_style.enabled);
  $("selectSubPos").value = p.subtitle_style.position || "center";
  $("inputFontDeva").value = p.subtitle_style.font_size_devanagari ?? 50;
  $("inputFontUrdu").value = p.subtitle_style.font_size_urdu ?? 54;
  $("inputFontRoman").value = p.subtitle_style.font_size_roman ?? 44;
  $("chkSubScrim").checked = Boolean(p.subtitle_style.show_backdrop_scrim);
  $("chkSubRule").checked = Boolean(p.subtitle_style.show_crimson_rule);

  $("selectWhisperLang").value = p.script === "urdu" ? "ur" : "hi";
  $("linkExportSrt").href = mediaUrl(`/api/projects/${p.id}/subtitles/export.srt`);
  $("linkExportVtt").href = mediaUrl(`/api/projects/${p.id}/subtitles/export.vtt`);

  $("rangeVoiceVol").value = Math.round((p.audio.voice_volume ?? 1) * 100);
  $("valVoiceVol").textContent = `${$("rangeVoiceVol").value}%`;
  $("rangeMusicVol").value = Math.round((p.audio.music_volume ?? 0.22) * 100);
  $("valMusicVol").textContent = `${$("rangeMusicVol").value}%`;
  $("inputFadeIn").value = p.audio.fade_in_sec ?? 1.2;
  $("inputFadeOut").value = p.audio.fade_out_sec ?? 2.2;
  $("inputMusicOffset").value = p.audio.music_start_offset_sec ?? 0;
  $("chkDuckMusic").checked = Boolean(p.audio.duck_music);
  $("chkMusicLoop").checked = Boolean(p.audio.music_loop);
  $("chkLoudnorm").checked = Boolean(p.audio.normalize_loudness);

  $("selectResolution").value = `${p.render.width}x${p.render.height}`;
  $("selectFps").value = String(p.render.fps || 30);
  $("selectQuality").value = p.render.quality || "looks";
  document.querySelectorAll(".preset-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.preset === p.render.duration_preset);
  });

  // Audio players
  const activeVoicePath = p.voice.source === "imported" ? p.voice.imported_path : p.voice.generated_path;
  if (activeVoicePath) {
    $("voicePlayerCard").style.display = "block";
    $("voiceAudioPlayer").src = mediaUrl(`/api/projects/${p.id}/files/${activeVoicePath}`, true);
    $("voiceDurationLabel").textContent = p.voice.duration_sec ? `${p.voice.duration_sec.toFixed(2)}s` : "";
  } else {
    $("voicePlayerCard").style.display = "none";
    $("voiceDurationLabel").textContent = "";
  }

  if (p.audio.music_path) {
    $("musicNameBadge").textContent = (p.audio.music_name || "IMPORTED").slice(0, 28);
    $("musicNameBadge").className = "badge badge-ok";
    $("musicDurationLabel").textContent = p.audio.music_duration_sec ? `${p.audio.music_duration_sec.toFixed(1)}s` : "";
  } else {
    $("musicNameBadge").textContent = "NONE";
    $("musicNameBadge").className = "badge";
    $("musicDurationLabel").textContent = "";
  }

  if (p.audio.mixed_path) {
    $("mixedPlayerCard").style.display = "block";
    $("mixedAudioPlayer").src = mediaUrl(`/api/projects/${p.id}/files/${p.audio.mixed_path}`, true);
  } else {
    $("mixedPlayerCard").style.display = "none";
  }

  if (p.render.last_render_path) {
    $("renderOutputCard").style.display = "block";
    const url = mediaUrl(`/api/projects/${p.id}/files/${p.render.last_render_path}`, true);
    $("renderVideoPlayer").src = url;
    $("linkDownloadMp4").href = url;
    const info = p.render.last_render_info || {};
    $("renderInfoLine").textContent = `${info.filename || p.render.last_render_path} · ${info.width || 1080}×${info.height || 1920} · ${info.duration_sec || "?"}s · ${info.video_codec || "h264"} / ${info.audio_codec || "aac"}`;
  } else {
    $("renderOutputCard").style.display = "none";
  }
}

function updatePoetryScriptUi() {
  const txt = $("inputPoetry").value;
  const sc = detectScriptLocal(txt);
  $("detectedScriptBadge").textContent = sc.toUpperCase();
  $("inputPoetry").classList.toggle("rtl", sc === "urdu");
}

function renderAll() {
  renderProviders();
  renderScenesList();
  renderVisualScenes();
  renderSubtitleCues();
  renderSceneScrubber();
  updateLivePreview();
  loadProjectJobs();
}

function renderProviders() {
  const box = $("providerList");
  if (!box) return;
  box.innerHTML = state.providers
    .map(
      (pr) =>
        `<span class="provider-chip ${pr.configured ? "ready" : ""}" title="${esc(pr.note)}">${pr.configured ? "●" : "○"} ${esc(pr.name)} (${pr.configured ? "configured" : "not configured"})</span>`
    )
    .join("");
}

function renderScenesList() {
  const p = state.current;
  const box = $("scenesList");
  if (!p || !p.scenes.length) {
    box.innerHTML = `<div class="note-card">No scenes yet. Add poetry in <strong>01 Poetry</strong> and click <strong>Build Cinematic Scenes</strong>.</div>`;
    return;
  }
  const providerOpts = state.providers
    .map((pr) => `<option value="${esc(pr.id)}">${esc(pr.name)}${pr.configured ? "" : " (not configured)"}</option>`)
    .join("");

  box.innerHTML = p.scenes
    .map(
      (sc, idx) => `
    <div class="scene-card" data-scene-id="${esc(sc.id)}">
      <div class="scene-card-head">
        <div>
          <span class="label-caps">Scene ${idx + 1}</span>
          <strong style="margin-left:8px;">${esc(sc.label)}</strong>
        </div>
        <div class="header-actions">
          <span class="badge ${assetBadgeClass(sc.asset_status)}">${assetBadgeLabel(sc.asset_status)}</span>
          <span class="mono muted">${Number(sc.duration_sec).toFixed(1)}s</span>
          <button class="btn btn-ghost btn-sm btn-split-scene" data-id="${esc(sc.id)}">Split</button>
        </div>
      </div>
      <div class="scene-poetry ${sc.script === "urdu" ? "rtl" : ""}">${esc(sc.poetry_text)}</div>
      <div class="scene-meta">
        <span>Mood: <strong>${esc(sc.mood)}</strong></span>
        <span>Shot: <strong>${esc(sc.shot_type)}</strong></span>
        <span>Lighting: <strong>${esc(sc.lighting)}</strong></span>
      </div>
      <label class="field">
        <span>Photographic Visual Prompt (B&amp;W Royal Realism)</span>
        <textarea class="scene-prompt-box" data-idx="${idx}">${esc(sc.visual_prompt)}</textarea>
      </label>
      <div class="action-row">
        <button class="btn btn-ghost btn-sm btn-regen-prompt" data-id="${esc(sc.id)}">Refresh Prompt</button>
        <select class="provider-sel" data-id="${esc(sc.id)}" style="max-width:240px;">${providerOpts}</select>
        <button class="btn btn-ghost btn-sm btn-gen-provider" data-id="${esc(sc.id)}">Generate via Provider</button>
        <button class="btn btn-ghost btn-sm btn-copy-prompt" data-idx="${idx}">Copy Prompt</button>
      </div>
      <p class="hint" style="margin-top:8px;">${esc(sc.asset_note || "")}</p>
    </div>`
    )
    .join("");

  box.querySelectorAll(".scene-prompt-box").forEach((ta) => {
    ta.addEventListener("change", () => {
      p.scenes[Number(ta.dataset.idx)].visual_prompt = ta.value;
    });
  });
  box.querySelectorAll(".btn-copy-prompt").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await navigator.clipboard.writeText(p.scenes[Number(btn.dataset.idx)].visual_prompt);
      showToast("Visual prompt copied.", "ok");
    });
  });
  box.querySelectorAll(".btn-regen-prompt").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const direction = window.prompt("Optional art direction note (leave blank for default royal B&W):", "") || "";
      try {
        const updated = await api(`/api/projects/${p.id}/scenes/${btn.dataset.id}/regenerate-prompt`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ direction }),
        });
        state.current = updated;
        renderAll();
        showToast("Prompt refreshed (still prompt_only until media is imported).", "ok");
      } catch (e) {
        showToast(e.message, "err");
      }
    });
  });
  box.querySelectorAll(".btn-split-scene").forEach((btn) => {
    btn.addEventListener("click", async () => {
      try {
        const updated = await api(`/api/projects/${p.id}/scenes/${btn.dataset.id}/split`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ split_after_line: 1 }),
        });
        state.current = updated;
        renderAll();
        showToast("Scene split into two.", "ok");
      } catch (e) {
        showToast(e.message, "err");
      }
    });
  });
  box.querySelectorAll(".btn-gen-provider").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const sid = btn.dataset.id;
      const sel = box.querySelector(`.provider-sel[data-id="${sid}"]`);
      try {
        btn.disabled = true;
        const updated = await api(`/api/projects/${p.id}/scenes/${sid}/generate-media`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ provider_id: sel.value, media_type: "image" }),
        });
        state.current = updated;
        renderAll();
        showToast("External provider returned generated media.", "ok");
      } catch (e) {
        showToast(e.message, "err");
        await openProject(p.id);
      } finally {
        btn.disabled = false;
      }
    });
  });
}

function renderVisualScenes() {
  const p = state.current;
  const box = $("visualScenesList");
  if (!p || !p.scenes.length) {
    box.innerHTML = `<p class="hint">No scenes yet. Build scenes in Poetry Editor first.</p>`;
    return;
  }
  box.innerHTML = p.scenes
    .map((sc, idx) => {
      let thumb = `<span>PROMPT<br/>ONLY</span>`;
      if (sc.asset_path && sc.asset_type === "video") {
        thumb = `<video src="${esc(mediaUrl(`/api/projects/${p.id}/files/${sc.asset_path}`))}" muted></video>`;
      } else if (sc.asset_path) {
        thumb = `<img src="${esc(mediaUrl(`/api/projects/${p.id}/files/${sc.asset_path}`))}" alt="" />`;
      }
      return `
      <div class="visual-scene-row">
        <div class="vs-thumb">${thumb}</div>
        <div>
          <div class="card-title-row" style="margin-bottom:8px;">
            <strong>Scene ${idx + 1}: ${esc(sc.label)}</strong>
            <span class="badge ${assetBadgeClass(sc.asset_status)}">${assetBadgeLabel(sc.asset_status)}</span>
          </div>
          <div class="field-row three-col" style="margin-bottom:8px;">
            <label class="field">
              <span>Camera Move</span>
              <select class="vs-cam" data-idx="${idx}">
                ${["slow_zoom_in", "slow_zoom_out", "pan_up", "pan_down", "pan_left", "pan_right", "static"]
                  .map((m) => `<option value="${m}" ${sc.camera_movement === m ? "selected" : ""}>${m.replace(/_/g, " ")}</option>`)
                  .join("")}
              </select>
            </label>
            <label class="field">
              <span>Transition</span>
              <select class="vs-trans" data-idx="${idx}">
                ${["crossfade", "fade_black", "dissolve", "none"]
                  .map((t) => `<option value="${t}" ${sc.transition === t ? "selected" : ""}>${t.replace(/_/g, " ")}</option>`)
                  .join("")}
              </select>
            </label>
            <label class="field">
              <span>Duration (s)</span>
              <input class="vs-dur" data-idx="${idx}" type="number" min="1.5" max="60" step="0.5" value="${sc.duration_sec}" />
            </label>
          </div>
          <div class="action-row">
            <label class="btn btn-ghost btn-sm file-btn">
              Import Image / Video
              <input class="vs-upload" data-id="${esc(sc.id)}" type="file" accept=".jpg,.jpeg,.png,.webp,.mp4,.mov,.webm,.m4v" hidden />
            </label>
            ${sc.asset_path ? `<button class="btn btn-ghost btn-sm vs-clear" data-id="${esc(sc.id)}">Clear Media</button>` : ""}
            <span class="hint">${esc(sc.asset_note || "")}</span>
          </div>
        </div>
      </div>`;
    })
    .join("");

  box.querySelectorAll(".vs-cam").forEach((el) =>
    el.addEventListener("change", () => (p.scenes[Number(el.dataset.idx)].camera_movement = el.value))
  );
  box.querySelectorAll(".vs-trans").forEach((el) =>
    el.addEventListener("change", () => (p.scenes[Number(el.dataset.idx)].transition = el.value))
  );
  box.querySelectorAll(".vs-dur").forEach((el) =>
    el.addEventListener("change", () => (p.scenes[Number(el.dataset.idx)].duration_sec = Number(el.value || 5)))
  );
  box.querySelectorAll(".vs-clear").forEach((btn) =>
    btn.addEventListener("click", async () => {
      const updated = await api(`/api/projects/${p.id}/scenes/${btn.dataset.id}/media`, { method: "DELETE" });
      state.current = updated;
      renderAll();
      showToast("Scene reset to prompt_only.", "info");
    })
  );
  box.querySelectorAll(".vs-upload").forEach((inp) =>
    inp.addEventListener("change", async () => {
      const file = inp.files?.[0];
      if (!file) return;
      const fd = new FormData();
      fd.append("file", file);
      try {
        const res = await api(`/api/projects/${p.id}/scenes/${inp.dataset.id}/upload-media`, {
          method: "POST",
          body: fd,
        });
        state.current = res.project;
        renderAll();
        showToast(`Imported ${file.name}.`, "ok");
      } catch (e) {
        showToast(e.message, "err");
      }
    })
  );
}

function renderSubtitleCues() {
  const p = state.current;
  const box = $("subtitleCuesList");
  if (!p || !p.subtitles.length) {
    box.innerHTML = `<p class="hint">No subtitle cues yet. Run Whisper transcription or click <strong>Sync Original Lines</strong>.</p>`;
    return;
  }
  box.innerHTML = p.subtitles
    .map(
      (c, idx) => `
    <div class="cue-row" data-idx="${idx}">
      <input type="number" step="0.1" class="cue-start mono" value="${c.start_sec}" title="Start (s)" />
      <input type="number" step="0.1" class="cue-end mono" value="${c.end_sec}" title="End (s)" />
      <input type="text" class="cue-text ${c.script === "urdu" ? "rtl" : ""}" value="${esc(c.text)}" />
      <button class="btn btn-ghost btn-sm btn-del-cue" data-idx="${idx}">×</button>
    </div>`
    )
    .join("");

  box.querySelectorAll(".cue-row").forEach((row) => {
    const idx = Number(row.dataset.idx);
    row.querySelector(".cue-start").addEventListener("change", (e) => (p.subtitles[idx].start_sec = Number(e.target.value)));
    row.querySelector(".cue-end").addEventListener("change", (e) => (p.subtitles[idx].end_sec = Number(e.target.value)));
    row.querySelector(".cue-text").addEventListener("change", (e) => {
      p.subtitles[idx].text = e.target.value;
      p.subtitles[idx].script = detectScriptLocal(e.target.value);
      updateLivePreview();
    });
  });
  box.querySelectorAll(".btn-del-cue").forEach((btn) =>
    btn.addEventListener("click", () => {
      p.subtitles.splice(Number(btn.dataset.idx), 1);
      renderSubtitleCues();
    })
  );
}

function renderSceneScrubber() {
  const p = state.current;
  const box = $("sceneScrubber");
  if (!p || !p.scenes.length) {
    box.innerHTML = `<span class="hint">No scenes</span>`;
    return;
  }
  box.innerHTML = p.scenes
    .map(
      (_, i) => `<button class="scrub-chip ${i === state.activeSceneIdx ? "active" : ""}" data-idx="${i}">Scene ${i + 1}</button>`
    )
    .join("");
  box.querySelectorAll(".scrub-chip").forEach((btn) =>
    btn.addEventListener("click", () => {
      state.activeSceneIdx = Number(btn.dataset.idx);
      renderSceneScrubber();
      updateLivePreview();
    })
  );
}

function updateLivePreview() {
  const p = state.current;
  if (!p) return;
  const aes = p.aesthetic;
  const st = p.subtitle_style;
  const sc = p.scenes[state.activeSceneIdx] || null;

  const grayPct = Math.round((aes.grayscale ? aes.grayscale_amount : 0) * 100);
  const filterStr = `grayscale(${grayPct}%) contrast(${aes.contrast}) brightness(${aes.brightness})`;

  const pvImg = $("pvImg");
  const pvVideo = $("pvVideo");
  const pvPlate = $("pvPromptPlate");
  if (sc && sc.asset_path) {
    pvPlate.style.display = "none";
    const url = mediaUrl(`/api/projects/${p.id}/files/${sc.asset_path}`);
    if (sc.asset_type === "video") {
      pvImg.style.display = "none";
      pvVideo.style.display = "block";
      if (pvVideo.getAttribute("src") !== url) pvVideo.src = url;
      pvVideo.style.filter = filterStr;
    } else {
      pvVideo.style.display = "none";
      pvImg.style.display = "block";
      pvImg.src = url;
      pvImg.style.filter = filterStr;
    }
  } else {
    pvImg.style.display = "none";
    pvVideo.style.display = "none";
    pvPlate.style.display = "flex";
  }

  $("pvAssetBadge").textContent = sc ? assetBadgeLabel(sc.asset_status) : "PROMPT ONLY";
  $("pvAssetBadge").className = `badge ${sc ? assetBadgeClass(sc.asset_status) : "badge-crimson"}`;

  $("pvVignette").style.background = `radial-gradient(ellipse at center, rgba(0,0,0,0.08) 32%, rgba(0,0,0,${aes.vignette_strength}) 100%)`;
  $("pvGrain").style.opacity = String(aes.grain_opacity);
  $("pvLineTop").style.display = aes.show_letterbox_hairlines ? "block" : "none";
  $("pvLineBottom").style.display = aes.show_letterbox_hairlines ? "block" : "none";

  const handle = $("pvHandle");
  handle.style.display = aes.show_handle ? "flex" : "none";
  handle.className = `pv-handle ${aes.handle_position}`;
  $("pvHandleText").textContent = p.poet_credit || "@anant_sayar.07";

  document.documentElement.style.setProperty("--crimson", aes.crimson_accent || "#9E1B32");

  const subWrap = $("pvSubWrap");
  subWrap.style.display = st.enabled ? "flex" : "none";
  subWrap.className = `pv-sub-wrap ${st.position === "lower_third" ? "lower" : st.position === "upper_lower" ? "upper-lower" : ""}`;
  $("pvSubBox").className = `pv-sub-box ${st.show_backdrop_scrim ? "with-scrim" : ""}`;
  $("pvSubRule").style.display = st.show_crimson_rule ? "block" : "none";

  const text = sc?.poetry_text || p.raw_poetry.split(/\n/)[0] || "Write poetry to preview...";
  const script = detectScriptLocal(text);
  const subText = $("pvSubText");
  subText.textContent = text;
  subText.className = `pv-sub-text script-${script}`;
}

/* ─── Events ─── */
function bindTabs() {
  document.querySelectorAll(".rail-tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      document.querySelectorAll(".rail-tab").forEach((t) => t.classList.remove("active"));
      document.querySelectorAll(".studio-panel").forEach((p) => p.classList.remove("active"));
      tab.classList.add("active");
      $(`tab-${tab.dataset.tab}`).classList.add("active");
    });
  });
}

function bindEvents() {
  $("projectSelect").addEventListener("change", (e) => openProject(e.target.value));
  $("btnSave").addEventListener("click", () => saveProject(false));
  $("btnQuickRender").addEventListener("click", () => {
    document.querySelector('.rail-tab[data-tab="render"]').click();
    startRender();
  });

  $("btnNewProject").addEventListener("click", async () => {
    const title = window.prompt("New poetry reel title:", "Nayi Nazm");
    if (!title) return;
    const created = await api("/api/projects", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title, raw_poetry: "", poet_credit: "@anant_sayar.07" }),
    });
    await loadProjects(created.id);
    showToast(`Created "${created.title}".`, "ok");
  });

  $("btnDeleteProject").addEventListener("click", async () => {
    if (!state.current) return;
    if (!window.confirm(`Delete project "${state.current.title}"? This removes its files.`)) return;
    await api(`/api/projects/${state.current.id}`, { method: "DELETE" });
    await loadProjects();
    showToast("Project deleted.", "info");
  });

  // Samples
  for (const [id, key] of [
    ["btnLoadSampleHindi", "hindi"],
    ["btnLoadSampleUrdu", "urdu"],
    ["btnLoadSampleRoman", "roman"],
  ]) {
    $(id).addEventListener("click", () => {
      $("inputTitle").value = SAMPLE_POETRY[key].title;
      $("inputPoetry").value = SAMPLE_POETRY[key].poetry;
      $("selectSplitMode").value = "delimiter";
      updatePoetryScriptUi();
      showToast(`Loaded ${key} sample poetry.`, "info");
    });
  }

  $("inputPoetry").addEventListener("input", () => {
    updatePoetryScriptUi();
    updateLivePreview();
  });

  const generateScenesAction = async () => {
    try {
      await saveProject(true);
      const updated = await api(`/api/projects/${state.current.id}/scenes/generate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ split_mode: $("selectSplitMode").value, preserve_existing_media: true }),
      });
      state.current = updated;
      state.activeSceneIdx = 0;
      syncFormFromProject();
      renderAll();
      document.querySelector('.rail-tab[data-tab="scenes"]').click();
      showToast(`Generated ${updated.scenes.length} cinematic scene(s) (prompt_only).`, "ok");
    } catch (e) {
      showToast(e.message, "err");
    }
  };
  $("btnGenerateScenes").addEventListener("click", generateScenesAction);
  $("btnRebuildScenes").addEventListener("click", generateScenesAction);

  // Voice
  $("btnRefreshVoices").addEventListener("click", () => loadVoices(true));
  $("rangeVoiceRate").addEventListener("input", (e) => {
    const v = Number(e.target.value);
    $("valVoiceRate").textContent = `${v >= 0 ? "+" : ""}${v}%`;
  });
  $("rangeVoicePitch").addEventListener("input", (e) => {
    const v = Number(e.target.value);
    $("valVoicePitch").textContent = `${v >= 0 ? "+" : ""}${v} Hz`;
  });
  $("btnSynthesizeVoice").addEventListener("click", async () => {
    const btn = $("btnSynthesizeVoice");
    try {
      await saveProject(true);
      btn.disabled = true;
      $("voiceStatusText").textContent = "Synthesizing with Edge TTS…";
      const updated = await api(`/api/projects/${state.current.id}/voice/synthesize`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          voice_id: $("selectVoice").value,
          rate_percent: Number($("rangeVoiceRate").value),
          pitch_hz: Number($("rangeVoicePitch").value),
        }),
      });
      state.current = updated;
      syncFormFromProject();
      $("voiceStatusText").textContent = `Ready (${updated.voice.duration_sec.toFixed(2)}s)`;
      showToast("Voiceover generated with Edge TTS.", "ok");
    } catch (e) {
      $("voiceStatusText").textContent = "Error";
      showToast(e.message, "err");
    } finally {
      btn.disabled = false;
    }
  });
  $("inputUploadVoice").addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file);
    try {
      const updated = await api(`/api/projects/${state.current.id}/voice/upload`, { method: "POST", body: fd });
      state.current = updated;
      syncFormFromProject();
      showToast(`Imported voiceover: ${file.name}`, "ok");
    } catch (err) {
      showToast(err.message, "err");
    }
  });

  // Visual live sliders
  for (const id of [
    "rangeGray", "rangeContrast", "rangeBrightness", "rangeVignette", "rangeGrain",
    "inputCrimson", "chkTitleCard", "chkHairlines", "chkHandle", "selectHandlePos",
    "chkSubEnabled", "selectSubPos", "chkSubScrim", "chkSubRule", "inputCredit",
  ]) {
    $(id).addEventListener("input", () => {
      $("valGray").textContent = `${$("rangeGray").value}%`;
      $("valContrast").textContent = Number($("rangeContrast").value).toFixed(2);
      $("valBrightness").textContent = Number($("rangeBrightness").value).toFixed(2);
      $("valVignette").textContent = `${$("rangeVignette").value}%`;
      $("valGrain").textContent = `${$("rangeGrain").value}%`;
      collectFormIntoProject();
      updateLivePreview();
    });
  }

  $("btnAttachSamplePlates").addEventListener("click", async () => {
    try {
      await saveProject(true);
      const updated = await api(`/api/projects/${state.current.id}/scenes/generate-sample-plates`, { method: "POST" });
      state.current = updated;
      renderAll();
      showToast("Attached labeled monochrome sample test plates.", "ok");
    } catch (e) {
      showToast(e.message, "err");
    }
  });

  // Subtitles
  $("btnRunWhisper").addEventListener("click", async () => {
    const btn = $("btnRunWhisper");
    try {
      await saveProject(true);
      btn.disabled = true;
      $("whisperStatusText").textContent = "Running Whisper on CPU… this can take 15–90s.";
      const res = await api(`/api/projects/${state.current.id}/subtitles/transcribe`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          model: $("selectWhisperModel").value,
          language: $("selectWhisperLang").value,
          preserve_original_poetry: $("chkPreservePoetry").checked,
        }),
      });
      state.current = res.project;
      renderSubtitleCues();
      $("whisperStatusText").textContent = `Done (${res.raw_whisper_count} Whisper segments)`;
      showToast("Subtitles generated with OpenAI Whisper.", "ok");
    } catch (e) {
      $("whisperStatusText").textContent = "Failed";
      showToast(e.message, "err");
    } finally {
      btn.disabled = false;
    }
  });

  $("btnSyncPoetryTiming").addEventListener("click", async () => {
    try {
      await saveProject(true);
      const updated = await api(`/api/projects/${state.current.id}/subtitles/sync-poetry`, { method: "POST" });
      state.current = updated;
      renderSubtitleCues();
      showToast("Original poetry lines synced to timeline.", "ok");
    } catch (e) {
      showToast(e.message, "err");
    }
  });

  $("btnAddCue").addEventListener("click", () => {
    const p = state.current;
    const lastEnd = p.subtitles.length ? p.subtitles[p.subtitles.length - 1].end_sec : 2.0;
    p.subtitles.push({
      id: `cue-${Date.now()}`,
      start_sec: Number(lastEnd.toFixed(1)),
      end_sec: Number((lastEnd + 3.0).toFixed(1)),
      text: "",
      script: p.script || "roman",
      source: "manual",
    });
    renderSubtitleCues();
  });

  $("btnSaveCues").addEventListener("click", async () => {
    try {
      const updated = await api(`/api/projects/${state.current.id}/subtitles`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ subtitles: state.current.subtitles }),
      });
      state.current = updated;
      showToast("Subtitle cues saved & SRT/VTT updated.", "ok");
    } catch (e) {
      showToast(e.message, "err");
    }
  });

  // Audio
  $("rangeVoiceVol").addEventListener("input", (e) => ($("valVoiceVol").textContent = `${e.target.value}%`));
  $("rangeMusicVol").addEventListener("input", (e) => ($("valMusicVol").textContent = `${e.target.value}%`));
  $("inputUploadMusic").addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file);
    try {
      const updated = await api(`/api/projects/${state.current.id}/audio/upload-music`, { method: "POST", body: fd });
      state.current = updated;
      syncFormFromProject();
      showToast(`Imported background music: ${file.name}`, "ok");
    } catch (err) {
      showToast(err.message, "err");
    }
  });
  $("btnRemoveMusic").addEventListener("click", async () => {
    const updated = await api(`/api/projects/${state.current.id}/audio/music`, { method: "DELETE" });
    state.current = updated;
    syncFormFromProject();
  });
  $("btnCreateAmbient").addEventListener("click", async () => {
    try {
      await saveProject(true);
      const updated = await api(`/api/projects/${state.current.id}/audio/create-ambient-bed`, { method: "POST" });
      state.current = updated;
      syncFormFromProject();
      showToast("Generated nocturnal ambient test bed via FFmpeg.", "ok");
    } catch (e) {
      showToast(e.message, "err");
    }
  });
  $("btnMixAudio").addEventListener("click", async () => {
    const btn = $("btnMixAudio");
    try {
      await saveProject(true);
      btn.disabled = true;
      $("mixStatusText").textContent = "Mixing with FFmpeg…";
      const updated = await api(`/api/projects/${state.current.id}/audio/mix`, { method: "POST" });
      state.current = updated;
      syncFormFromProject();
      $("mixStatusText").textContent = `Mastered (${updated.audio.mixed_duration_sec.toFixed(2)}s)`;
      showToast("Master audio mixed with FFmpeg.", "ok");
    } catch (e) {
      $("mixStatusText").textContent = "Failed";
      showToast(e.message, "err");
    } finally {
      btn.disabled = false;
    }
  });

  // Render presets
  document.querySelectorAll(".preset-btn").forEach((b) => {
    b.addEventListener("click", () => {
      document.querySelectorAll(".preset-btn").forEach((x) => x.classList.remove("active"));
      b.classList.add("active");
      $("selectPoetryPreset").value = b.dataset.preset;
      collectFormIntoProject();
    });
  });

  $("btnPreviewComp").addEventListener("click", async () => {
    try {
      await saveProject(true);
      const res = await api(`/api/projects/${state.current.id}/composition/build`, { method: "POST" });
      window.open(mediaUrl(res.preview_url), "_blank");
      showToast(`Built HyperFrames composition (${res.total_duration_sec}s).`, "ok");
    } catch (e) {
      showToast(e.message, "err");
    }
  });

  $("btnStartRender").addEventListener("click", startRender);
  $("btnCancelRender").addEventListener("click", cancelActiveRender);
  $("btnRefreshJobs").addEventListener("click", loadProjectJobs);
}

async function loadProjectJobs() {
  if (!state.current) return;
  const box = $("renderJobsList");
  if (!box) return;
  try {
    const data = await api(`/api/projects/${state.current.id}/jobs`);
    const jobs = data.jobs || [];
    if (!jobs.length) {
      box.innerHTML = `<span class="hint">No render jobs yet.</span>`;
      return;
    }
    box.innerHTML = jobs
      .map((j) => {
        const cls =
          j.status === "completed" ? "badge-ok" :
          j.status === "failed" ? "badge-err" :
          j.status === "cancelled" ? "badge-warn" : "badge-crimson";
        return `<div class="job-row">
          <div>
            <span class="mono">${esc(j.id)}</span>
            <span class="hint" style="margin-left:8px;">${esc(j.progress_stage || j.status)}</span>
          </div>
          <span class="badge ${cls}">${esc(j.status)}</span>
        </div>`;
      })
      .join("");
  } catch (e) {
    box.innerHTML = `<span class="hint">Unable to load job history.</span>`;
  }
}

async function startRender() {
  if (!state.current) return;
  try {
    await saveProject(true);
    $("btnStartRender").disabled = true;
    $("btnCancelRender").style.display = "inline-flex";
    $("renderJobBadge").textContent = "QUEUED";
    $("renderJobBadge").className = "badge badge-warn";
    $("renderLog").textContent = "Queueing HyperFrames + FFmpeg render job…\n";
    const job = await api(`/api/projects/${state.current.id}/render`, { method: "POST" });
    state.activeJobId = job.job_id;
    pollRenderJob(job.job_id);
    loadProjectJobs();
  } catch (e) {
    $("btnStartRender").disabled = false;
    $("btnCancelRender").style.display = "none";
    $("renderJobBadge").textContent = "FAILED";
    $("renderJobBadge").className = "badge badge-err";
    showToast(e.message, "err");
  }
}

async function cancelActiveRender() {
  if (!state.activeJobId) return;
  try {
    $("btnCancelRender").disabled = true;
    await api(`/api/jobs/${state.activeJobId}/cancel`, { method: "POST" });
    showToast("Cancellation requested…", "info");
  } catch (e) {
    showToast(e.message, "err");
  } finally {
    $("btnCancelRender").disabled = false;
  }
}

function pollRenderJob(jobId) {
  clearInterval(state.renderPollTimer);
  state.renderPollTimer = setInterval(async () => {
    try {
      const job = await api(`/api/jobs/${jobId}?project_id=${encodeURIComponent(state.current.id)}`);
      $("renderLog").textContent = (job.logs || []).join("\n") || job.progress_stage;
      $("renderLog").scrollTop = $("renderLog").scrollHeight;
      $("renderJobBadge").textContent = (job.status || "running").toUpperCase();

      if (job.status === "completed") {
        clearInterval(state.renderPollTimer);
        state.activeJobId = null;
        $("btnStartRender").disabled = false;
        $("btnCancelRender").style.display = "none";
        $("renderJobBadge").className = "badge badge-ok";
        await openProject(state.current.id);
        showToast("Instagram-ready MP4 render complete!", "ok");
      } else if (job.status === "cancelled") {
        clearInterval(state.renderPollTimer);
        state.activeJobId = null;
        $("btnStartRender").disabled = false;
        $("btnCancelRender").style.display = "none";
        $("renderJobBadge").className = "badge badge-warn";
        loadProjectJobs();
        showToast("Render job cancelled.", "info");
      } else if (job.status === "failed") {
        clearInterval(state.renderPollTimer);
        state.activeJobId = null;
        $("btnStartRender").disabled = false;
        $("btnCancelRender").style.display = "none";
        $("renderJobBadge").className = "badge badge-err";
        loadProjectJobs();
        showToast(`Render failed: ${job.error}`, "err");
      }
    } catch (e) {
      clearInterval(state.renderPollTimer);
      state.activeJobId = null;
      $("btnStartRender").disabled = false;
      $("btnCancelRender").style.display = "none";
      showToast(e.message, "err");
    }
  }, 1800);
}

init();
