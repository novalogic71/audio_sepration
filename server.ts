import { serveStatic } from "hono/bun";
import type { ViteDevServer } from "vite";
import { createServer as createViteServer } from "vite";
import config from "./zosite.json";
import { Hono } from "hono";
import { spawn } from "node:child_process";
import { closeSync, existsSync, mkdirSync, openSync, readFileSync, readdirSync, readSync, statSync, writeFileSync } from "node:fs";
import { join, extname, resolve } from "node:path";

// AI agents: read README.md for navigation and contribution guidance.
type Mode = "development" | "production";
const app = new Hono();

const mode: Mode =
  process.env.NODE_ENV === "production" ? "production" : "development";

const SESSIONS_DIR = resolve(process.env.SESSIONS_DIR || "../Logic_Sessions");
const SEPARATED_DIR = resolve(process.env.SESSIONS_DIR || "../Logic_Sessions");
const DIARIZED_DIR = resolve(process.env.SESSIONS_DIR || "../Logic_Sessions");

const STEM_CONFIG: Record<string, { src: string; name: string }> = {
  combined:     { src: "combined.wav",  name: "Combined" },
  vocals:       { src: "vocals.wav",    name: "Vocals" },
  instrumental: { src: "no_vocals.wav", name: "Instrumental" },
  drums:        { src: "drums.wav",     name: "Drums" },
  bass:         { src: "bass.wav",      name: "Bass" },
  other:        { src: "other.wav",     name: "Other" },
};

// In-memory job tracking
const jobs: Record<string, { status: "processing" | "done" | "error"; step: string; error?: string }> = {};

function getSongs() {
  const songs: any[] = [];
  if (!existsSync(SESSIONS_DIR)) return songs;

  for (const folder of readdirSync(SESSIONS_DIR)) {
    const folderPath = join(SESSIONS_DIR, folder);
    if (!statSync(folderPath).isDirectory()) continue;

    const stems: string[] = [];
    for (const [key, cfg] of Object.entries(STEM_CONFIG)) {
      if (existsSync(join(folderPath, cfg.src))) {
        stems.push(key);
      }
    }

    let duration = "0:00";
    const vocalsPath = join(folderPath, "vocals.wav");
    if (existsSync(vocalsPath)) {
      try {
        const buf = Buffer.alloc(44);
        const fd = openSync(vocalsPath, "r");
        readSync(fd, buf, 0, 44, 0);
        closeSync(fd);
        const byteRate = buf.readUInt32LE(28);
        const dataSize = buf.readUInt32LE(40);
        if (byteRate > 0) {
          const secs = dataSize / byteRate;
          const m = Math.floor(secs / 60);
          const s = Math.floor(secs % 60).toString().padStart(2, "0");
          duration = `${m}:${s}`;
        }
      } catch {}
    }

    const transcriptPath = existsSync(join(folderPath, "transcript.json"))
      ? `/sessions/${folder}/transcript.json`
      : undefined;

    songs.push({
      id: folder,
      title: folder.replace(/_/g, " "),
      folder,
      duration,
      stems,
      transcriptPath,
    });
  }
  return songs;
}

/**
 * Add any API routes here.
 */
app.get("/api/hello-zo", (c) => c.json({ msg: "Hello from Zo" }));

app.get("/api/songs", (c) => {
  c.header("Cache-Control", "no-store");
  return c.json(getSongs());
});

app.get("/api/process/status", (c) => {
  c.header("Cache-Control", "no-store");
  return c.json(jobs);
});

app.post("/api/upload", async (c) => {
  const fileName = c.req.header("X-File-Name") || "upload";
  const safeName = fileName.replace(/[^a-zA-Z0-9_\-. ]/g, "").replace(/ /g, "_");
  const folderName = safeName.replace(/\.[^.]+$/, "");
  const folderPath = join(SESSIONS_DIR, folderName);

  if (!existsSync(folderPath)) mkdirSync(folderPath, { recursive: true });

  const ext = extname(fileName).toLowerCase();
  const outPath = join(folderPath, `source${ext}`);

  // Stream directly to disk — avoids buffering the entire file in RAM
  await Bun.write(outPath, c.req.raw.body!);

  return c.json({ folder: folderName, path: outPath });
});

app.post("/api/process/:folder", async (c) => {
  const folder = c.req.param("folder");
  const body = await c.req.json().catch(() => ({}));
  const folderPath = join(SESSIONS_DIR, folder);

  if (!existsSync(folderPath)) {
    return c.json({ error: "Folder not found" }, 404);
  }

  if (jobs[folder]?.status === "processing") {
    return c.json({ error: "Already processing" }, 409);
  }

  jobs[folder] = { status: "processing", step: "Starting pipeline..." };

  const audioExts = new Set([".wav", ".wave", ".aiff", ".aif", ".mp3", ".mpeg", ".wma", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".webm", ".ac3", ".amr"]);
  const stemFileNames = new Set(["vocals.wav", "no_vocals.wav", "drums.wav", "bass.wav", "other.wav", "combined.wav"]);

  const sourceFiles = readdirSync(folderPath)
    .filter(f => audioExts.has(extname(f).toLowerCase()) && !stemFileNames.has(f))
    .map(f => join(folderPath, f))
    .sort();

  const inputPath = sourceFiles[0];
  if (!inputPath) {
    jobs[folder] = { status: "error", step: "No source audio found" };
    return c.json({ error: "No source audio file found" }, 400);
  }
  const audioSepDir = process.env.AUDIO_SEP_DIR || "/app/audio_sepration";

  const args = [
    join(audioSepDir, "pipeline.py"),
    inputPath,
    "--separated-dir", SEPARATED_DIR,
    "--diarized-dir", DIARIZED_DIR,
    "--transcribe",
    "--no-visualize",
  ];

  if (body.keepAllStems) args.push("--keep-all-stems");

  const proc = spawn(process.env.PYTHON_BIN || "python3", args, {
    cwd: audioSepDir,
    env: { ...process.env, PYTHONUNBUFFERED: "1" },
  });

  let stderr = "";
  proc.stderr.on("data", (d) => { stderr += d.toString(); jobs[folder].step = d.toString().slice(-80); });
  proc.stdout.on("data", (d) => { jobs[folder].step = d.toString().split("\n").filter(Boolean).pop()?.slice(-80) || jobs[folder].step; });

  proc.on("close", (code) => {
    if (code === 0) {
      jobs[folder] = { status: "done", step: "Complete" };
      // Copy transcript.json to the folder for the frontend
      const stemName = inputPath.split("/").pop()?.replace(/\.[^.]+$/, "") || folder;
      const transcriptSrc = join(SEPARATED_DIR, "diarized", stemName, `${stemName}.transcript.json`);
      if (existsSync(transcriptSrc)) {
        const dest = join(folderPath, "transcript.json");
        writeFileSync(dest, readFileSync(transcriptSrc));
      }
    } else {
      jobs[folder] = { status: "error", step: "Failed", error: stderr.slice(-200) };
    }
  });

  return c.json({ status: "started", job: jobs[folder] });
});

// Serve audio and transcript files from Logic_Sessions
app.get("/sessions/*", async (c) => {
  const relPath = c.req.path.replace(/^\/sessions\//, "");
  const absSessionsDir = resolve(SESSIONS_DIR);
  const filePath = resolve(join(SESSIONS_DIR, relPath));

  // Security: prevent path traversal
  if (!filePath.startsWith(absSessionsDir + "/")) {
    return c.text("Forbidden", 403);
  }

  const ext = extname(filePath).toLowerCase();
  const allowedExts = new Set([".wav", ".mp3", ".wma", ".json"]);
  if (!allowedExts.has(ext)) return c.text("Not found", 404);

  const file = Bun.file(filePath);
  if (!(await file.exists())) return c.text("Not found", 404);

  const contentTypes: Record<string, string> = {
    ".wav":  "audio/wav",
    ".mp3":  "audio/mpeg",
    ".wma":  "audio/x-ms-wma",
    ".json": "application/json",
  };
  const contentType = contentTypes[ext];
  const size = (await file.stat()).size;
  const rangeHeader = c.req.header("range");

  if (rangeHeader && ext !== ".json") {
    const [startStr, endStr] = rangeHeader.replace("bytes=", "").split("-");
    const start = parseInt(startStr, 10);
    const end = endStr ? parseInt(endStr, 10) : size - 1;

    if (isNaN(start) || isNaN(end) || start >= size || end >= size) {
      return new Response(null, {
        status: 416,
        headers: { "Content-Range": `bytes */${size}` },
      });
    }

    return new Response(file.slice(start, end + 1), {
      status: 206,
      headers: {
        "Content-Type": contentType,
        "Content-Range": `bytes ${start}-${end}/${size}`,
        "Content-Length": String(end - start + 1),
        "Accept-Ranges": "bytes",
      },
    });
  }

  return new Response(file, {
    headers: {
      "Content-Type": contentType,
      "Accept-Ranges": "bytes",
      "Content-Length": String(size),
    },
  });
});

if (mode === "production") {
  configureProduction(app);
} else {
  await configureDevelopment(app);
}

/**
 * Determine port based on mode. In production, use the published_port if available.
 * In development, always use the local_port.
 * Ports are managed by the system and injected via the PORT environment variable.
 */
const port = process.env.PORT
  ? parseInt(process.env.PORT, 10)
  : mode === "production"
    ? (config.publish?.published_port ?? config.local_port)
    : config.local_port;

export default { fetch: app.fetch, port, idleTimeout: 255 };

/**
 * Configure routing for production builds.
 *
 * - Streams prebuilt assets from `dist`.
 * - Static files from `public/` are copied to `dist/` by Vite and served at root paths.
 * - Falls back to `index.html` for any other GET so the SPA router can resolve the request.
 */
function configureProduction(app: Hono) {
  app.use("/assets/*", serveStatic({ root: "./dist" }));
  app.get("/favicon.ico", (c) => c.redirect("/favicon.svg", 302));
  app.use(async (c, next) => {
    if (c.req.method !== "GET") return next();

    const path = c.req.path;
    if (path.startsWith("/api/") || path.startsWith("/assets/")) return next();

    const file = Bun.file(`./dist${path}`);
    if (await file.exists()) {
      const stat = await file.stat();
      if (stat && !stat.isDirectory()) {
        return new Response(file);
      }
    }

    return serveStatic({ path: "./dist/index.html" })(c, next);
  });
}

/**
 * Configure routing for development builds.
 *
 * - Boots Vite in middleware mode for transforms.
 * - Static files from `public/` are served at root paths (matching Vite convention).
 * - Mirrors production routing semantics so SPA routes behave consistently.
 */
async function configureDevelopment(app: Hono): Promise<ViteDevServer> {
  const vite = await createViteServer({
    server: { middlewareMode: true, hmr: false, ws: false },
    appType: "custom",
  });

  app.use("*", async (c, next) => {
    if (c.req.path.startsWith("/api/")) return next();
    if (c.req.path === "/favicon.ico") return c.redirect("/favicon.svg", 302);

    const url = c.req.path;
    try {
      if (url === "/" || url === "/index.html") {
        let template = await Bun.file("./index.html").text();
        template = await vite.transformIndexHtml(url, template);
        return c.html(template, {
          headers: { "Cache-Control": "no-store, must-revalidate" },
        });
      }

      const publicFile = Bun.file(`./public${url}`);
      if (await publicFile.exists()) {
        const stat = await publicFile.stat();
        if (stat && !stat.isDirectory()) {
          return new Response(publicFile, {
            headers: { "Cache-Control": "no-store, must-revalidate" },
          });
        }
      }

      let result;
      try {
        result = await vite.transformRequest(url);
      } catch {
        result = null;
      }

      if (result) {
        return new Response(result.code, {
          headers: {
            "Content-Type": "application/javascript",
            "Cache-Control": "no-store, must-revalidate",
          },
        });
      }

      let template = await Bun.file("./index.html").text();
      template = await vite.transformIndexHtml("/", template);
      return c.html(template, {
        headers: { "Cache-Control": "no-store, must-revalidate" },
      });
    } catch (error) {
      vite.ssrFixStacktrace(error as Error);
      console.error(error);
      return c.text("Internal Server Error", 500);
    }
  });

  return vite;
}
