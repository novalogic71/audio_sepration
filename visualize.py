#!/usr/bin/env python3
"""
Build a self-contained HTML viewer: waveform + speaker-colored regions + a
click-to-seek transcript.

Inputs:
    - vocals.wav (or any audio the browser can decode)
    - transcript.json from transcribe_whisperx.py

Output:
    - <output_dir>/viewer.html       (single-file viewer, no build step)
    - <output_dir>/<audio basename>  (copy of the audio, so the viewer is portable)

Open with:
    open <output_dir>/viewer.html
"""

import argparse
import json
import shutil
import sys
from pathlib import Path


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>%%TITLE%% – waveform + transcript</title>
<style>
  :root {
    --bg: #0f1115;
    --panel: #171a21;
    --panel-2: #1f232d;
    --fg: #e6e6e6;
    --fg-dim: #9aa3af;
    --accent: #60a5fa;
    --active: #facc15;
  }
  * { box-sizing: border-box; }
  html, body { margin: 0; padding: 0; background: var(--bg); color: var(--fg);
    font: 14px/1.45 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
  header { padding: 12px 16px; border-bottom: 1px solid #222; display: flex;
    align-items: center; gap: 12px; flex-wrap: wrap; }
  header h1 { font-size: 15px; margin: 0; font-weight: 600; }
  header .meta { color: var(--fg-dim); font-size: 12px; }
  .controls { display: flex; gap: 8px; align-items: center; margin-left: auto; }
  button { background: var(--panel-2); color: var(--fg); border: 1px solid #333;
    padding: 6px 12px; border-radius: 6px; cursor: pointer; font: inherit; }
  button:hover { background: #2a2f3a; }
  button.primary { background: var(--accent); border-color: var(--accent); color: #0b1020; }
  #legend { display: flex; flex-wrap: wrap; gap: 8px; padding: 8px 16px;
    border-bottom: 1px solid #222; }
  #legend .pill { display: inline-flex; align-items: center; gap: 6px; padding: 2px 10px;
    background: var(--panel); border-radius: 999px; font-size: 12px; color: var(--fg-dim); }
  #legend .pill .swatch { width: 10px; height: 10px; border-radius: 50%; }
  #wave-container { padding: 16px; background: var(--panel); }
  #waveform { background: var(--panel); border-radius: 6px; overflow: hidden; }
  #timeline { margin-top: 4px; color: var(--fg-dim); }
  #current-time { font-variant-numeric: tabular-nums; color: var(--fg-dim);
    margin-left: 8px; font-size: 12px; }
  #transcript { padding: 12px 16px 40px 16px; max-width: 920px; margin: 0 auto; }
  .segment { margin: 0 0 10px 0; padding: 8px 10px; border-left: 3px solid transparent;
    border-radius: 4px; background: var(--panel); }
  .segment.active { background: #1f2a1b; border-left-color: var(--active); }
  .segment .head { display: flex; gap: 8px; align-items: baseline;
    font-size: 12px; color: var(--fg-dim); margin-bottom: 2px; }
  .segment .head .speaker { color: var(--fg); font-weight: 600; }
  .segment .head .time { font-variant-numeric: tabular-nums; }
  .segment .body { font-size: 15px; line-height: 1.55; }
  .word { cursor: pointer; padding: 0 1px; border-radius: 2px; }
  .word:hover { background: #2a2f3a; }
  .word.active { background: var(--active); color: #0b1020; }
  .word.no-ts { cursor: default; color: var(--fg-dim); }
  .hint { color: var(--fg-dim); font-size: 12px; padding: 0 16px 12px 16px; }
</style>
</head>
<body>
<header>
  <h1>%%TITLE%%</h1>
  <span class="meta" id="meta"></span>
  <div class="controls">
    <button id="play" class="primary">Play</button>
    <button id="rew">-5s</button>
    <button id="ff">+5s</button>
  </div>
</header>
<div id="legend"></div>
<div id="wave-container">
  <div id="waveform"></div>
  <div id="timeline"></div>
  <div class="hint">Click anywhere on the waveform or any word to seek. Colored
    bands mark speaker turns.<span id="current-time">00:00.000</span></div>
</div>
<div id="transcript"></div>

<script id="transcript-data" type="application/json">%%TRANSCRIPT_JSON%%</script>
<script>
  window.__AUDIO_SRC__ = "%%AUDIO_SRC%%";
  window.__WS_URL__ = "%%WAVESURFER_URL%%";
  window.__WS_REGIONS_URL__ = "%%WAVESURFER_REGIONS_URL%%";
  window.__WS_TIMELINE_URL__ = "%%WAVESURFER_TIMELINE_URL%%";
</script>
<script type="module">
  // Dynamic imports so we can fall back between CDNs if the first is blocked.
  async function tryImport(urls) {
    let lastErr;
    for (const u of urls) {
      try { return await import(u); }
      catch (e) { lastErr = e; }
    }
    throw lastErr;
  }

  const [wsMod, regionsMod, timelineMod] = await Promise.all([
    tryImport([window.__WS_URL__,
               "https://cdn.jsdelivr.net/npm/wavesurfer.js@7/dist/wavesurfer.esm.js",
               "https://unpkg.com/wavesurfer.js@7/dist/wavesurfer.esm.js"]),
    tryImport([window.__WS_REGIONS_URL__,
               "https://cdn.jsdelivr.net/npm/wavesurfer.js@7/dist/plugins/regions.esm.js",
               "https://unpkg.com/wavesurfer.js@7/dist/plugins/regions.esm.js"]),
    tryImport([window.__WS_TIMELINE_URL__,
               "https://cdn.jsdelivr.net/npm/wavesurfer.js@7/dist/plugins/timeline.esm.js",
               "https://unpkg.com/wavesurfer.js@7/dist/plugins/timeline.esm.js"]),
  ]);
  const WaveSurfer = wsMod.default;
  const RegionsPlugin = regionsMod.default;
  const TimelinePlugin = timelineMod.default;

  const data = JSON.parse(document.getElementById("transcript-data").textContent);
  const segments = data.segments || [];

  // Stable color per speaker id. We map via a small hand-picked palette of
  // high-contrast hues so SPEAKER_00/01/02 don't all land on similar colors.
  const PALETTE = [
    210, // blue
    20,  // orange
    140, // green
    300, // magenta
    50,  // yellow
    180, // cyan
    0,   // red
    270, // violet
    110, // lime
    30,  // amber
  ];
  const speakerHueCache = {};
  let speakerHueSlot = 0;
  function speakerHue(id) {
    if (speakerHueCache[id] != null) return speakerHueCache[id];
    // If the id ends in digits, use them directly so SPEAKER_00 -> slot 0,
    // SPEAKER_01 -> slot 1, etc. Otherwise fall back to insertion order.
    const m = /(\d+)\s*$/.exec(id || "");
    let slot;
    if (m) slot = parseInt(m[1], 10) % PALETTE.length;
    else slot = (speakerHueSlot++) % PALETTE.length;
    const hue = PALETTE[slot];
    speakerHueCache[id] = hue;
    return hue;
  }
  function speakerColor(id, alpha) {
    if (!id) return `rgba(150,150,150,${alpha})`;
    return `hsla(${speakerHue(id)}, 70%, 55%, ${alpha})`;
  }

  // Collect unique speakers preserving encounter order.
  const speakers = [];
  for (const s of segments) {
    if (s.speaker && !speakers.includes(s.speaker)) speakers.push(s.speaker);
  }

  // Legend.
  const legend = document.getElementById("legend");
  if (speakers.length === 0) {
    legend.innerHTML = "<span class=\"pill\">No speaker labels</span>";
  } else {
    for (const spk of speakers) {
      const pill = document.createElement("span");
      pill.className = "pill";
      pill.innerHTML = `<span class="swatch" style="background:${speakerColor(spk, 1)}"></span>${spk}`;
      legend.appendChild(pill);
    }
  }

  // Meta info.
  const meta = document.getElementById("meta");
  meta.textContent = `${segments.length} segments · ${speakers.length} speakers` +
    (data.language ? ` · ${data.language}` : "");

  // WaveSurfer instance.
  const regions = RegionsPlugin.create();
  const timeline = TimelinePlugin.create();
  const ws = WaveSurfer.create({
    container: "#waveform",
    waveColor: "#3b4252",
    progressColor: "#60a5fa",
    cursorColor: "#facc15",
    cursorWidth: 2,
    height: 128,
    barWidth: 2,
    barGap: 1,
    barRadius: 1,
    url: window.__AUDIO_SRC__,
    plugins: [regions, timeline],
  });

  ws.on("ready", () => {
    for (const s of segments) {
      regions.addRegion({
        start: s.start,
        end: s.end,
        color: speakerColor(s.speaker, 0.18),
        drag: false,
        resize: false,
        content: s.speaker || "",
      });
    }
  });

  // Build transcript DOM.
  const transcriptEl = document.getElementById("transcript");
  const segEls = [];

  function fmt(t) {
    if (t == null) return "—";
    const h = Math.floor(t / 3600);
    const m = Math.floor((t % 3600) / 60);
    const s = (t % 60);
    const mm = String(m).padStart(2, "0");
    const ss = s.toFixed(3).padStart(6, "0");
    return (h > 0 ? String(h).padStart(2, "0") + ":" : "") + mm + ":" + ss;
  }

  for (let i = 0; i < segments.length; i++) {
    const s = segments[i];
    const segDiv = document.createElement("div");
    segDiv.className = "segment";
    segDiv.dataset.start = s.start;
    segDiv.dataset.end = s.end;
    segDiv.style.borderLeftColor = speakerColor(s.speaker, 0.9);

    const head = document.createElement("div");
    head.className = "head";
    head.innerHTML = `<span class="speaker" style="color:${speakerColor(s.speaker, 1)}">${s.speaker || "UNK"}</span>` +
      `<span class="time">${fmt(s.start)} – ${fmt(s.end)}</span>`;

    const body = document.createElement("div");
    body.className = "body";
    const words = (s.words && s.words.length > 0) ? s.words : null;
    if (words) {
      for (const w of words) {
        const span = document.createElement("span");
        const hasTs = (w.start != null && w.end != null);
        span.className = "word" + (hasTs ? "" : " no-ts");
        span.textContent = (w.word || "").trim() + " ";
        if (hasTs) {
          span.dataset.start = w.start;
          span.dataset.end = w.end;
          span.addEventListener("click", () => ws.setTime(w.start));
        }
        body.appendChild(span);
      }
    } else {
      const span = document.createElement("span");
      span.className = "word";
      span.textContent = s.text;
      span.dataset.start = s.start;
      span.dataset.end = s.end;
      span.addEventListener("click", () => ws.setTime(s.start));
      body.appendChild(span);
    }
    segDiv.appendChild(head);
    segDiv.appendChild(body);
    segDiv.addEventListener("click", (ev) => {
      if (ev.target === segDiv || ev.target === head) ws.setTime(s.start);
    });
    transcriptEl.appendChild(segDiv);
    segEls.push(segDiv);
  }

  // Highlight current segment/word + autoscroll.
  let activeSeg = -1;
  let activeWord = null;
  ws.on("timeupdate", (t) => {
    document.getElementById("current-time").textContent = " · " + fmt(t);

    // Binary search for the active segment.
    let lo = 0, hi = segments.length - 1, found = -1;
    while (lo <= hi) {
      const mid = (lo + hi) >> 1;
      const s = segments[mid];
      if (t < s.start) hi = mid - 1;
      else if (t > s.end) lo = mid + 1;
      else { found = mid; break; }
    }
    if (found !== activeSeg) {
      if (activeSeg >= 0) segEls[activeSeg].classList.remove("active");
      if (found >= 0) {
        segEls[found].classList.add("active");
        const rect = segEls[found].getBoundingClientRect();
        const visible = rect.top > 60 && rect.bottom < window.innerHeight - 40;
        if (!visible) segEls[found].scrollIntoView({ block: "center", behavior: "smooth" });
      }
      activeSeg = found;
    }

    // Highlight current word within the active segment.
    if (activeWord) { activeWord.classList.remove("active"); activeWord = null; }
    if (found >= 0) {
      const wordSpans = segEls[found].querySelectorAll(".word");
      for (const sp of wordSpans) {
        const st = parseFloat(sp.dataset.start);
        const en = parseFloat(sp.dataset.end);
        if (!isNaN(st) && !isNaN(en) && t >= st && t <= en) {
          sp.classList.add("active");
          activeWord = sp;
          break;
        }
      }
    }
  });

  // Transport buttons.
  const playBtn = document.getElementById("play");
  playBtn.addEventListener("click", () => ws.playPause());
  ws.on("play", () => (playBtn.textContent = "Pause"));
  ws.on("pause", () => (playBtn.textContent = "Play"));
  document.getElementById("rew").addEventListener("click",
    () => ws.setTime(Math.max(0, ws.getCurrentTime() - 5)));
  document.getElementById("ff").addEventListener("click",
    () => ws.setTime(Math.min(ws.getDuration(), ws.getCurrentTime() + 5)));

  // Keyboard: space toggles play, arrows seek.
  document.addEventListener("keydown", (e) => {
    if (e.target.tagName === "INPUT" || e.target.tagName === "TEXTAREA") return;
    if (e.code === "Space") { e.preventDefault(); ws.playPause(); }
    else if (e.code === "ArrowLeft") { ws.setTime(Math.max(0, ws.getCurrentTime() - 5)); }
    else if (e.code === "ArrowRight") { ws.setTime(Math.min(ws.getDuration(), ws.getCurrentTime() + 5)); }
  });
</script>
</body>
</html>
"""

# CDN URLs for wavesurfer.js v7 (ESM). The template already has a multi-CDN
# fallback; keeping one set here means the first attempt is fast and cached.
WS_URL = "https://cdn.jsdelivr.net/npm/wavesurfer.js@7/dist/wavesurfer.esm.js"
WS_REGIONS_URL = "https://cdn.jsdelivr.net/npm/wavesurfer.js@7/dist/plugins/regions.esm.js"
WS_TIMELINE_URL = "https://cdn.jsdelivr.net/npm/wavesurfer.js@7/dist/plugins/timeline.esm.js"


def build_html(transcript: dict, audio_src: str, title: str) -> str:
    """Fill the HTML template with the given transcript JSON + audio src."""
    # Embed the transcript JSON; escape </script> to avoid breaking out of
    # the <script> element, per HTML spec.
    transcript_json = json.dumps(transcript, ensure_ascii=False).replace(
        "</script>", "<\\/script>"
    )
    return (
        HTML_TEMPLATE
        .replace("%%TITLE%%", title)
        .replace("%%AUDIO_SRC%%", audio_src)
        .replace("%%WAVESURFER_URL%%", WS_URL)
        .replace("%%WAVESURFER_REGIONS_URL%%", WS_REGIONS_URL)
        .replace("%%WAVESURFER_TIMELINE_URL%%", WS_TIMELINE_URL)
        .replace("%%TRANSCRIPT_JSON%%", transcript_json)
    )


def main():
    parser = argparse.ArgumentParser(
        description="Build a self-contained HTML viewer with waveform + transcript."
    )
    parser.add_argument("--audio-file", required=True, help="Audio file to visualize (e.g. vocals.wav).")
    parser.add_argument("--transcript-json", required=True,
                        help="Path to transcript.json produced by transcribe_whisperx.py.")
    parser.add_argument("--output-dir", required=True,
                        help="Directory to place viewer.html (and a copy of the audio).")
    parser.add_argument("--title", default=None,
                        help="Title shown at the top of the viewer (default: audio basename).")
    parser.add_argument("--symlink-audio", action="store_true",
                        help="Symlink the audio file into the viewer dir instead of copying.")
    args = parser.parse_args()

    audio_path = Path(args.audio_file).resolve()
    transcript_path = Path(args.transcript_json).resolve()
    out_dir = Path(args.output_dir)
    if not audio_path.exists():
        print(f"Error: audio file not found: {audio_path}", file=sys.stderr)
        sys.exit(1)
    if not transcript_path.exists():
        print(f"Error: transcript JSON not found: {transcript_path}", file=sys.stderr)
        sys.exit(1)

    out_dir.mkdir(parents=True, exist_ok=True)
    # Use the original audio filename as the relative src so the viewer stays
    # portable — the viewer only references a file next to viewer.html.
    audio_dst = out_dir / audio_path.name
    if audio_dst.resolve() != audio_path:
        if audio_dst.exists() or audio_dst.is_symlink():
            audio_dst.unlink()
        if args.symlink_audio:
            audio_dst.symlink_to(audio_path)
        else:
            print(f"Copying audio to {audio_dst}")
            shutil.copy2(audio_path, audio_dst)

    with open(transcript_path) as f:
        transcript = json.load(f)

    title = args.title or audio_path.stem
    html = build_html(transcript, audio_src=audio_path.name, title=title)
    viewer_path = out_dir / "viewer.html"
    with open(viewer_path, "w") as f:
        f.write(html)

    print(f"Viewer: {viewer_path}")
    print(f"  open {viewer_path}")


if __name__ == "__main__":
    main()
