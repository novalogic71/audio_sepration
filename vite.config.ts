import path from "path";
import os from "node:os";
import { spawn } from "node:child_process";
import {
  closeSync,
  copyFileSync,
  createReadStream,
  createWriteStream,
  existsSync,
  mkdirSync,
  openSync,
  readdirSync,
  readSync,
  statSync,
  writeFileSync,
} from "node:fs";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react-swc";
import { defineConfig, type Plugin } from "vite";

// ---------------------------------------------------------------------------
// Job tracking (module-level, survives across requests)
// ---------------------------------------------------------------------------
type JobStatus = {
  status: "processing" | "done" | "error";
  step: string;
  error?: string;
};
const jobs = new Map<string, JobStatus>();
const jobLogs = new Map<string, string[]>();

const PIPELINE_PY =
  "/Users/novalogic/Downloads/selected-items/audio_sepration/pipeline.py";
const CONDA_BIN =
  "/opt/homebrew/Caskroom/miniconda/base/bin/conda";

// ---------------------------------------------------------------------------
// Vite config
// ---------------------------------------------------------------------------
export default defineConfig({
  plugins: [sessionAudioPlugin(), react(), tailwindcss()],
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "./src"),
    },
  },
  server: {
    port: process.env.PORT ? parseInt(process.env.PORT, 10) : 5173,
    strictPort: true,
    hmr: false,
  },
  build: {
    outDir: "dist",
    emptyOutDir: true,
  },
});

function sessionAudioPlugin(): Plugin {
  return {
    name: "session-assets",
    configureServer(server) {
      server.middlewares.use(serveSessionAssets);
    },
    configurePreviewServer(server) {
      server.middlewares.use(serveSessionAssets);
    },
  };
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------
function folderToTitle(folder: string): string {
  return folder
    .replace(/[_-]+/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

function toSafeFolderName(name: string): string {
  return name
    .replace(/\.[^/.]+$/, "")
    .trim()
    .replace(/[\s-]+/g, "_")
    .replace(/[^a-zA-Z0-9_]/g, "")
    .replace(/_+/g, "_")
    .replace(/^_+|_+$/g, "") || "untitled_song";
}

function ensureUniqueFolder(baseDir: string, preferred: string): string {
  let candidate = preferred;
  let suffix = 2;
  while (existsSync(path.join(baseDir, candidate))) {
    candidate = `${preferred}_${suffix}`;
    suffix += 1;
  }
  return candidate;
}

function wavDuration(filePath: string): number {
  try {
    const buf = Buffer.alloc(44);
    const fd = openSync(filePath, "r");
    readSync(fd, buf, 0, 44, 0);
    closeSync(fd);
    const byteRate = buf.readUInt32LE(28);
    const dataSize = buf.readUInt32LE(40);
    if (byteRate === 0) return 0;
    return dataSize / byteRate;
  } catch {
    return 0;
  }
}

function formatDuration(seconds: number): string {
  if (!seconds) return "";
  const m = Math.floor(seconds / 60);
  const s = Math.floor(seconds % 60).toString().padStart(2, "0");
  return `${m}:${s}`;
}

function discoverSongs(mediaRoot: string) {
  if (!existsSync(mediaRoot)) return [];

  const stemFiles: Record<string, string> = {
    combined:     "combined.wav",
    vocals:       "vocals.wav",
    instrumental: "no_vocals.wav",
    drums:        "drums.wav",
    bass:         "bass.wav",
    other:        "other.wav",
  };
  const stemFileNames = new Set(Object.values(stemFiles));
  const allowedSourceExts = new Set([
    ".wav",
    ".mp3",
    ".flac",
    ".wma",
    ".m4a",
    ".aac",
    ".mp4",
    ".opus",
    ".webm",
    ".amr",
    ".ac3",
    ".ogg",
  ]);

  return readdirSync(mediaRoot, { withFileTypes: true })
    .filter((d) => d.isDirectory())
    .map((d) => {
      const folder = d.name;
      const dir = path.join(mediaRoot, folder);
      const files = readdirSync(dir);

      const stems = (Object.keys(stemFiles) as Array<keyof typeof stemFiles>).filter(
        (stem) => existsSync(path.join(dir, stemFiles[stem])),
      );

      const transcriptFile = files.find((f) =>
        f.endsWith(".transcript.json"),
      );
      const transcriptPath = transcriptFile
        ? `/sessions/${folder}/${transcriptFile}`
        : undefined;

      const customSource = files
        .filter((f) => {
          const ext = path.extname(f).toLowerCase();
          return allowedSourceExts.has(ext) && !stemFileNames.has(f);
        })
        .sort((a, b) => a.localeCompare(b))[0];

      const sourceFile = existsSync(path.join(dir, "combined.wav"))
        ? "combined.wav"
        : customSource;

      const durationSrc =
        existsSync(path.join(dir, "combined.wav"))
          ? path.join(dir, "combined.wav")
          : existsSync(path.join(dir, "vocals.wav"))
          ? path.join(dir, "vocals.wav")
          : sourceFile
          ? path.join(dir, sourceFile)
          : null;
      const durationSecs = durationSrc ? wavDuration(durationSrc) : 0;

      return {
        id: folder,
        title: folderToTitle(folder),
        folder,
        stems,
        sourceFile,
        transcriptPath,
        duration: formatDuration(durationSecs),
      };
    })
    .filter((s) => s.stems.length > 0 || Boolean(s.sourceFile));
}

// ---------------------------------------------------------------------------
// Processing
// ---------------------------------------------------------------------------
type ProcessOptions = {
  model?: string;       // htdemucs | htdemucs_ft | mdx | mdx_extra | mdx_extra_q
  keepAllStems?: boolean; // true = drums+bass+other+vocals, false = vocals+no_vocals
  transcribe?: boolean;
};

// Stems produced per mode (used when copying outputs back)
const TWO_STEM_FILES = ["vocals.wav", "no_vocals.wav"];
const ALL_STEM_FILES = ["drums.wav", "bass.wav", "other.wav", "vocals.wav"];

function startProcessing(
  folder: string,
  mediaRoot: string,
  opts: ProcessOptions = {},
): { ok: boolean; reason?: string } {
  if (jobs.get(folder)?.status === "processing") {
    return { ok: false, reason: "already running" };
  }

  const model        = opts.model        ?? "htdemucs_ft";
  const keepAllStems = opts.keepAllStems ?? false;
  const doTranscribe = opts.transcribe   ?? true;

  const songDir = path.join(mediaRoot, folder);
  const sourcePath = resolveSourceAudioPath(songDir);
  if (!sourcePath) return { ok: false, reason: "no source audio file found" };
  const sourceStem = path.parse(sourcePath).name;

  const expectedStemFiles = keepAllStems ? ALL_STEM_FILES : TWO_STEM_FILES;
  const hasStems = expectedStemFiles.every((f) => existsSync(path.join(songDir, f)));
  const hasTranscript = readdirSync(songDir).some((f) => f.endsWith(".transcript.json"));

  if (hasStems && (!doTranscribe || hasTranscript)) {
    return { ok: false, reason: "nothing to do" };
  }

  const tmpBase      = path.join(os.tmpdir(), `logic-sessions-${folder}`);
  const separatedDir = path.join(tmpBase, "separated");
  const diarizedDir  = path.join(tmpBase, "diarized");

  jobs.set(folder, {
    status: "processing",
    step: hasStems ? "transcribing" : "separating stems",
  });
  jobLogs.set(folder, []);

  const MAX_LOG_LINES = 400;
  const appendLog = (line: string) => {
    const clean = line.replace(/\r/g, "");
    if (!clean.trim()) return;
    const logs = jobLogs.get(folder) ?? [];
    logs.push(clean);
    if (logs.length > MAX_LOG_LINES) logs.splice(0, logs.length - MAX_LOG_LINES);
    jobLogs.set(folder, logs);
  };

  const args = [
    "run", "-n", "audio_separator",
    "python", PIPELINE_PY,
    sourcePath,
    "--separated-dir", separatedDir,
    "--diarized-dir",  diarizedDir,
    "--demucs-model",  model,
    "--no-visualize",
    "-d", "mps",
  ];

  if (doTranscribe) {
    args.push("--transcribe", "--skip-pyannote");
  } else {
    args.push("--skip-pyannote");
  }

  if (keepAllStems) args.push("--keep-all-stems");

  if (hasStems) {
    // Stage existing vocals so pipeline can skip separation
    const stemExpected = path.join(separatedDir, model, sourceStem);
    mkdirSync(stemExpected, { recursive: true });
    copyFileSync(path.join(songDir, "vocals.wav"), path.join(stemExpected, "vocals.wav"));
    args.push("--skip-separation");
  }

  const proc = spawn(CONDA_BIN, args, {
    env: { ...process.env },
    cwd: "/Users/novalogic/Downloads/selected-items/audio_sepration",
  });

  proc.stdout.on("data", (chunk: Buffer) => {
    const text = chunk.toString();
    process.stdout.write(`[${folder}] ${text}`);
    const lines = text.split("\n");
    for (const line of lines) {
      appendLog(`[stdout] ${line}`);
      const match = line.match(/=== Step \d+\/\d+:\s*(.+?)\s*===/);
      if (match) {
        const job = jobs.get(folder);
        if (job) job.step = match[1].toLowerCase();
      }
    }
  });

  proc.stderr.on("data", (chunk: Buffer) => {
    const text = chunk.toString();
    process.stderr.write(`[${folder}] ${text}`);
    text.split("\n").forEach((line) => appendLog(`[stderr] ${line}`));
  });

  proc.on("close", (code: number | null) => {
    if (code !== 0) {
      jobs.set(folder, { status: "error", step: "failed", error: `Exit code ${code}` });
      // Keep last 50 lines for post-mortem, discard the rest
      const logs = jobLogs.get(folder) ?? [];
      jobLogs.set(folder, logs.slice(-50));
      return;
    }

    try {
      // Copy transcript
      if (doTranscribe) {
        const transcriptSrc = path.join(
          diarizedDir,
          sourceStem,
          `${sourceStem}.transcript.json`,
        );
        if (existsSync(transcriptSrc)) {
          copyFileSync(transcriptSrc, path.join(songDir, `${folder}.transcript.json`));
        }
      }

      // Copy stems
      if (!hasStems) {
        const stemsOut = path.join(separatedDir, model, sourceStem);
        for (const file of expectedStemFiles) {
          const src = path.join(stemsOut, file);
          if (existsSync(src)) copyFileSync(src, path.join(songDir, file));
        }
      }

      jobs.set(folder, { status: "done", step: "complete" });
      jobLogs.delete(folder); // free log memory on success
    } catch (err) {
      jobs.set(folder, { status: "error", step: "copy failed", error: String(err) });
      const logs = jobLogs.get(folder) ?? [];
      jobLogs.set(folder, logs.slice(-50));
    }
  });

  return { ok: true };
}

function resolveSourceAudioPath(songDir: string): string | null {
  const preferred = path.join(songDir, "combined.wav");
  if (existsSync(preferred)) return preferred;

  const stemFileNames = new Set([
    "vocals.wav",
    "no_vocals.wav",
    "drums.wav",
    "bass.wav",
    "other.wav",
  ]);
  const allowedSourceExts = new Set([
    ".wav",
    ".mp3",
    ".flac",
    ".wma",
    ".m4a",
    ".aac",
    ".mp4",
    ".opus",
    ".webm",
    ".amr",
    ".ac3",
    ".ogg",
  ]);

  const sourceFile = readdirSync(songDir)
    .filter((f) => {
      const ext = path.extname(f).toLowerCase();
      return allowedSourceExts.has(ext) && !stemFileNames.has(f);
    })
    .sort((a, b) => a.localeCompare(b))[0];

  return sourceFile ? path.join(songDir, sourceFile) : null;
}

// ---------------------------------------------------------------------------
// Middleware
// ---------------------------------------------------------------------------
function respond(res: any, statusCode: number, body: unknown) {
  const json = JSON.stringify(body);
  res.statusCode = statusCode;
  res.setHeader("Content-Type", "application/json");
  res.setHeader("Content-Length", Buffer.byteLength(json));
  res.end(json);
}

async function serveSessionAssets(req: any, res: any, next: () => void) {
  const rawUrl = req.url ?? "/";
  const url = decodeURIComponent(rawUrl.split("?")[0]);
  const mediaRoot = path.resolve(__dirname, "../Logic_Sessions");

  // GET /api/songs
  if (url === "/api/songs" && req.method === "GET") {
    respond(res, 200, discoverSongs(mediaRoot));
    return;
  }

  // GET /api/process/status
  if (url === "/api/process/status" && req.method === "GET") {
    const result: Record<string, JobStatus> = {};
    for (const [folder, job] of jobs) result[folder] = job;
    respond(res, 200, result);
    return;
  }

  // GET /api/process/logs/:folder
  const logsMatch = url.match(/^\/api\/process\/logs\/([^/]+)$/);
  if (logsMatch && req.method === "GET") {
    const folder = logsMatch[1];
    respond(res, 200, {
      folder,
      status: jobs.get(folder) ?? null,
      logs: jobLogs.get(folder) ?? [],
    });
    return;
  }

  // POST /api/upload (raw body, X-File-Name header)
  if (url === "/api/upload" && req.method === "POST") {
    const rawName = String(req.headers["x-file-name"] ?? "").trim();
    const ext = path.extname(rawName).toLowerCase();
    const allowed = new Set([".wav", ".mp3", ".wma"]);

    if (!rawName || !allowed.has(ext)) {
      respond(res, 400, { ok: false, reason: "unsupported file type" });
      return;
    }

    const contentLength = parseInt(String(req.headers["content-length"] ?? "0"), 10);
    if (contentLength === 0) {
      respond(res, 400, { ok: false, reason: "empty file" });
      return;
    }

    const safeBase = toSafeFolderName(path.basename(rawName));
    const folder = ensureUniqueFolder(mediaRoot, safeBase);
    const songDir = path.join(mediaRoot, folder);
    mkdirSync(songDir, { recursive: true });

    const safeFileName = path.basename(rawName).replace(/[\\/]/g, "_");
    const outputPath = path.join(songDir, safeFileName);

    await new Promise<void>((resolve, reject) => {
      const ws = createWriteStream(outputPath);
      req.pipe(ws);
      ws.on("finish", resolve);
      ws.on("error", reject);
      req.on("error", reject);
    });

    respond(res, 201, { ok: true, folder, file: safeFileName });
    return;
  }

  // POST /api/process/:folder
  const processMatch = url.match(/^\/api\/process\/([^/]+)$/);
  if (processMatch && req.method === "POST") {
    const folder = processMatch[1];
    let body: ProcessOptions = {};
    try {
      const chunks: Buffer[] = [];
      await new Promise<void>((resolve) => {
        req.on("data", (c: Buffer) => chunks.push(c));
        req.on("end", resolve);
      });
      body = JSON.parse(Buffer.concat(chunks).toString() || "{}");
    } catch {}
    const outcome = startProcessing(folder, mediaRoot, body);
    respond(res, outcome.ok ? 202 : 400, outcome);
    return;
  }

  // Serve /sessions/* audio + transcript files
  if (!url.startsWith("/sessions/")) {
    next();
    return;
  }

  const relativePath = url.replace(/^\/sessions\//, "");
  const filePath = path.resolve(mediaRoot, relativePath);

  if (
    !filePath.startsWith(mediaRoot) ||
    ![".wav", ".json", ".mp3", ".wma"].includes(path.extname(filePath).toLowerCase())
  ) {
    res.statusCode = 404;
    res.end("Not found");
    return;
  }

  try {
    const stat = statSync(filePath);
    const range = req.headers.range;

    if (filePath.endsWith(".json")) {
      res.statusCode = 200;
      res.setHeader("Content-Type", "application/json");
      res.setHeader("Content-Length", stat.size);
      if (req.method === "HEAD") { res.end(); return; }
      createReadStream(filePath).pipe(res);
      return;
    }

    if (filePath.endsWith(".mp3")) {
      res.statusCode = 200;
      res.setHeader("Content-Type", "audio/mpeg");
      res.setHeader("Content-Length", stat.size);
      if (req.method === "HEAD") { res.end(); return; }
      createReadStream(filePath).pipe(res);
      return;
    }

    if (filePath.endsWith(".wma")) {
      res.statusCode = 200;
      res.setHeader("Content-Type", "audio/x-ms-wma");
      res.setHeader("Content-Length", stat.size);
      if (req.method === "HEAD") { res.end(); return; }
      createReadStream(filePath).pipe(res);
      return;
    }

    res.setHeader("Accept-Ranges", "bytes");
    res.setHeader("Content-Type", "audio/wav");

    if (range) {
      const [startStr, endStr] = range.replace(/bytes=/, "").split("-");
      const start = parseInt(startStr, 10);
      const end = endStr ? parseInt(endStr, 10) : stat.size - 1;

      if (isNaN(start) || isNaN(end) || start >= stat.size || end >= stat.size) {
        res.statusCode = 416;
        res.setHeader("Content-Range", `bytes */${stat.size}`);
        res.end();
        return;
      }

      res.statusCode = 206;
      res.setHeader("Content-Range", `bytes ${start}-${end}/${stat.size}`);
      res.setHeader("Content-Length", end - start + 1);
      if (req.method === "HEAD") { res.end(); return; }
      createReadStream(filePath, { start, end }).pipe(res);
      return;
    }

    res.statusCode = 200;
    res.setHeader("Content-Length", stat.size);
    if (req.method === "HEAD") { res.end(); return; }
    createReadStream(filePath).pipe(res);
  } catch {
    res.statusCode = 404;
    res.end("Not found");
  }
}
