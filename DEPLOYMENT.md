# ANANTVERSE STUDIO — Production Deployment Guide

Architecture:
- **Frontend (`frontend/`)** → **Vercel** (static built site in `frontend/dist`, responsive SPA, public API origin injected at build time via `frontend/build.mjs`)
- **Backend (`backend/`)** → **Railway** (Docker container: Python 3.12, FastAPI, FFmpeg/FFprobe, Node.js 22, HyperFrames `0.10.63`, `chrome-headless-shell`, OpenAI Whisper CPU, Edge TTS)
- **Permanent Assets** → **S3-compatible Object Storage** (Cloudflare R2, AWS S3, Backblaze B2, MinIO, or Railway Buckets)
- **Temporary Render Workspace** → Ephemeral container path `/tmp/anantverse_work` (automatically cleaned after each render job)

> **Important:** API keys (`ANANTVERSE_API_KEY`, S3 keys, OpenAI/Stability/Replicate/Fal keys) are read **only** by the Railway backend and are **never** bundled into the Vercel frontend.

---

## 1. Prerequisites
1. Push this repository to **GitHub** (ensure `.env`, `data/`, `.venv/`, and rendered `.mp4` files are ignored — add a `.gitignore` before pushing if not already present).
2. Create an **S3-compatible bucket** (recommended: **Cloudflare R2**, **AWS S3**, or **Railway Bucket**) and note:
   - `S3_BUCKET`
   - `S3_REGION` (`auto` for R2, e.g. `ap-south-1` for AWS S3)
   - `S3_ENDPOINT_URL` (e.g. `https://<ACCOUNT_ID>.r2.cloudflarestorage.com` for R2; leave blank for AWS S3)
   - `S3_ACCESS_KEY_ID`
   - `S3_SECRET_ACCESS_KEY`
3. Generate a strong Studio Access Key for authentication:
   ```bash
   python -c "import secrets; print(secrets.token_urlsafe(32))"
   ```

---

## 2. Deploy Backend to Railway

1. Go to [Railway](https://railway.app) → **New Project** → **Deploy from GitHub repo**.
2. Select this repository. Railway automatically detects `railway.json` and builds the root `Dockerfile` (`python:3.12-slim-bookworm` + FFmpeg + Node 22 + HyperFrames + Chrome headless + Whisper CPU + Edge TTS).
3. Recommended service resources:
   - **Memory:** at least **4 GB** (8 GB recommended if running Whisper `small`/`medium` + HyperFrames Chromium concurrently).
   - **CPU:** at least **2 vCPU**.
4. In Railway → **Variables**, configure:
   ```env
   ENVIRONMENT=production
   SERVE_FRONTEND=false
   DATA_DIR=/data/anantverse
   TEMP_DIR=/tmp/anantverse_work

   # Auth (REQUIRED — fail-closed in production)
   ANANTVERSE_API_KEY=<your-generated-secret>
   MEDIA_TOKEN_TTL_SEC=3600

   # Exact Vercel frontend domain (no trailing slash; update after Step 3)
   ALLOWED_ORIGINS=https://your-anantverse-frontend.vercel.app

   # S3-compatible permanent storage
   STORAGE_MODE=s3
   S3_BUCKET=<your-bucket-name>
   S3_REGION=auto
   S3_ENDPOINT_URL=<your-r2-or-s3-endpoint-or-blank>
   S3_ACCESS_KEY_ID=<your-access-key>
   S3_SECRET_ACCESS_KEY=<your-secret-key>
   S3_PREFIX=anantverse

   # Limits & concurrency
   MAX_UPLOAD_IMAGE_MB=20
   MAX_UPLOAD_VIDEO_MB=150
   MAX_UPLOAD_AUDIO_MB=50
   MAX_REQUEST_BODY_MB=160
   RATE_LIMIT_PER_MIN=120
   RATE_LIMIT_HEAVY_PER_MIN=12
   MAX_CONCURRENT_RENDERS=1
   HYPERFRAMES_WORKERS=2
   RENDER_TIMEOUT_SEC=900
   WHISPER_DEFAULT_MODEL=small
   ```
   *(Optional: add `OPENAI_API_KEY`, `STABILITY_API_KEY`, `REPLICATE_API_TOKEN`, `FAL_KEY`, or `CUSTOM_*` only if you want external AI image/video providers enabled.)*
5. Railway uses `/health` as the deploy healthcheck (defined in `railway.json`).
6. Under **Settings → Networking**, generate a public domain, e.g. `https://anantverse-backend.up.railway.app`.
7. Verify backend health:
   ```bash
   curl https://anantverse-backend.up.railway.app/health
   curl https://anantverse-backend.up.railway.app/health/ready
   ```
   Confirm `ready: true`, all 5 tools `true`, and `storage.ok: true`.

---

## 3. Deploy Frontend to Vercel

1. Go to [Vercel](https://vercel.com) → **Add New → Project** → import the same GitHub repository.
2. Keep the **Root Directory** as `./` (Vercel reads root `vercel.json`, which runs `node frontend/build.mjs` and publishes `frontend/dist`).
3. In Vercel → **Environment Variables**, add:
   ```env
   ANANTVERSE_API_BASE_URL=https://anantverse-backend.up.railway.app
   ```
   *(No trailing slash. Do **NOT** add `ANANTVERSE_API_KEY`, S3 keys, or AI provider keys to Vercel!)*
4. Click **Deploy**.
5. Once Vercel gives you the live URL (e.g. `https://anantverse-studio.vercel.app`):
   - Copy that exact origin (no trailing slash).
   - Return to **Railway → Variables** and update `ALLOWED_ORIGINS` to that exact URL (or comma-separate multiple domains if using a custom domain).
   - Redeploy or let Railway apply the variable change.

### CLI Deployment Alternative
```bash
# Railway
railway login
railway init
railway up

# Vercel
npx vercel login
npx vercel --prod -e ANANTVERSE_API_BASE_URL=https://anantverse-backend.up.railway.app
```

---

## 4. Post-Deployment Verification Checklist
1. Open the Vercel URL — verify the minimal obsidian/crimson **Studio Access** login screen appears.
2. Confirm unauthenticated requests are rejected:
   ```bash
   curl -i https://anantverse-backend.up.railway.app/api/projects
   # Expected: HTTP 401
   ```
3. Sign in with your `ANANTVERSE_API_KEY` in the Vercel UI.
4. Create a Hindi poetry project (`ख़ामोश रातें`), click **Build Cinematic Scenes** (verify `PROMPT ONLY` honest status badges).
5. Generate Hindi speech via **Voice Studio** (`hi-IN-MadhurNeural`).
6. Run **Subtitle Studio** (`Sync Original Lines` or Whisper `small`).
7. Upload music or click **Create Ambient Test Bed**, then **Mix Master Audio**.
8. Attach realistic monochrome photos (or **Attach Sample Test Plates** for testing), select `15s Reel`, and click **Render MP4**.
9. Confirm job status transitions `QUEUED → RUNNING → COMPLETED`, test **Cancel Render** on a second test run if desired, then play and download the `1080×1920` H.264/AAC MP4.
10. Verify objects persist inside your S3/R2 bucket under `anantverse/projects/<project-id>/`.

---

## 5. Security Notes
- **Authentication:** Every `/api/*` endpoint (except `/health`, `/health/ready`, `/api/auth/status`, `/api/auth/verify`) requires either `Authorization: Bearer <ANANTVERSE_API_KEY>`, `X-API-Key: <ANANTVERSE_API_KEY>`, or a short-lived HMAC-signed `?token=` (used strictly by browser `<img/video/audio>` tags and downloads).
- **Fail-Closed in Production:** If `ANANTVERSE_API_KEY` is missing on Railway, protected endpoints return `503` and `/health/ready` reports `ready: false`.
- **Upload Validation:** Enforces extension allowlist, streaming max file size, magic-byte signature verification, and `ffprobe` decoding for videos/audio.
- **Rate Limiting:** Sliding-window per-IP rate limits (`RATE_LIMIT_PER_MIN` general, `RATE_LIMIT_HEAVY_PER_MIN` for render/TTS/Whisper/AI-provider endpoints).
- **CORS:** Restricted to exact origins in `ALLOWED_ORIGINS` (never `*` in production).
