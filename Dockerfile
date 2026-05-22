# ── Stage 1: build the Vite frontend ─────────────────────────────────────────
FROM oven/bun:1 AS frontend-builder

WORKDIR /app

COPY package.json bun.lock ./
RUN bun install --frozen-lockfile

COPY . .
RUN NODE_ENV=production bun run build


# ── Stage 2: runtime (Bun + Python ML stack) ─────────────────────────────────
FROM python:3.10-slim

# System packages: ffmpeg (audio transcoding) + curl (Bun installer)
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    curl \
    unzip \
    git \
    && rm -rf /var/lib/apt/lists/*

# Install Bun
RUN curl -fsSL https://bun.sh/install | bash
ENV PATH="/root/.bun/bin:$PATH"

# Python ML dependencies (CPU-only torch keeps image ~1 GB instead of ~5 GB)
RUN pip install --no-cache-dir \
    torch==2.1.2+cpu \
    torchaudio==2.1.2+cpu \
    --index-url https://download.pytorch.org/whl/cpu

RUN pip install --no-cache-dir \
    demucs==4.0.1 \
    "pyannote.audio==4.0.3" \
    whisperx \
    soundfile \
    numpy

# Pre-download the default Demucs model so the first job starts faster
RUN python3 -c "from demucs.pretrained import get_model; get_model('htdemucs_ft')" \
    || echo "Warning: Demucs model pre-download failed — it will download on first use."

WORKDIR /app

# Copy Node/Bun deps from builder (avoids re-installing in this stage)
COPY package.json bun.lock ./
RUN bun install --frozen-lockfile --production

# Copy pre-built frontend assets from Stage 1
COPY --from=frontend-builder /app/dist ./dist

# Copy server and config files
COPY server.ts zosite.json tsconfig.json ./
COPY backend-lib ./backend-lib

# Copy Python pipeline (the git submodule is cloned into this directory)
COPY audio_sepration ./audio_sepration

# Cloud Run injects PORT=8080; the server reads it from process.env.PORT
ENV NODE_ENV=production
ENV PORT=8080
# Path to the Python ML pipeline scripts (submodule)
ENV AUDIO_SEP_DIR=/app/audio_sepration
# Audio sessions data lives in the GCS bucket mounted by Cloud Run
ENV SESSIONS_DIR=/gcs-bucket-vol

EXPOSE 8080

CMD ["bun", "run", "server.ts"]
