# ANANTVERSE STUDIO — Production Backend Image (Railway)
# Includes: Python 3.12, FFmpeg/FFprobe, Node.js 22, HyperFrames + Chrome headless, Whisper (CPU), Edge TTS

FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    ENVIRONMENT=production \
    SERVE_FRONTEND=false \
    DATA_DIR=/data/anantverse \
    TEMP_DIR=/tmp/anantverse_work \
    HYPERFRAMES_SKIP_SKILLS=1 \
    HYPERFRAMES_FFMPEG_PATH=/usr/bin/ffmpeg \
    HYPERFRAMES_FFPROBE_PATH=/usr/bin/ffprobe \
    PORT=8000

# 1. System tools: FFmpeg/FFprobe, Chromium runtime libs, fonts, curl
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    curl \
    ca-certificates \
    gnupg \
    libnss3 \
    libnspr4 \
    libatk1.0-0 \
    libatk-bridge2.0-0 \
    libcups2 \
    libdrm2 \
    libxkbcommon0 \
    libxcomposite1 \
    libxdamage1 \
    libxfixes3 \
    libxrandr2 \
    libgbm1 \
    libasound2 \
    libpango-1.0-0 \
    libcairo2 \
    libxshmfence1 \
    libglib2.0-0 \
    libexpat1 \
    libfontconfig1 \
    fonts-liberation \
    && rm -rf /var/lib/apt/lists/*

# 2. Node.js 22 LTS + HyperFrames CLI + Chrome Headless Shell
RUN curl -fsSL https://deb.nodesource.com/setup_22.x | bash - \
    && apt-get install -y --no-install-recommends nodejs \
    && npm install -g hyperframes@0.10.63 \
    && hyperframes browser ensure \
    && rm -rf /var/lib/apt/lists/* /root/.npm

WORKDIR /app

# 3. Python backend dependencies + CPU-only PyTorch + OpenAI Whisper + Edge TTS
COPY requirements.txt ./
RUN pip install --upgrade pip \
    && pip install -r requirements.txt \
    && pip install torch --index-url https://download.pytorch.org/whl/cpu \
    && pip install openai-whisper==20250625 edge-tts==7.4.2

# 4. Copy backend code, local fonts, and offline GSAP vendor script
COPY backend ./backend
COPY fonts ./fonts
COPY frontend/vendor ./frontend/vendor

RUN mkdir -p /data/anantverse/projects /tmp/anantverse_work

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=10s --start-period=25s --retries=3 \
    CMD curl -fsS http://127.0.0.1:${PORT:-8000}/health || exit 1

CMD ["sh", "-c", "uvicorn backend.app:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1 --proxy-headers --forwarded-allow-ips='*'"]
