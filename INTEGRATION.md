# Integration Guide

How to consume the artifacts produced by this pipeline from another
application. The processing (Demucs separation, pyannote diarization,
WhisperX transcription, viewer build) runs locally; your application only
needs to read the resulting files.

> If you are running the pipeline yourself see [README.md](README.md). This
> document only covers what comes out the other end.

---

## TL;DR

For every input track named `<NAME>.<ext>` (e.g. `interview.wma`), one
pipeline run produces a deterministic set of files keyed off that base name:

```
separated/<demucs_model>/<NAME>/        # audio stems
  vocals.wav
  no_vocals.wav                         # always, unless --keep-all-stems
  drums.wav  bass.wav  other.wav        # only with --keep-all-stems

diarized/<NAME>.rttm                    # standalone pyannote (optional)
diarized/<NAME>.txt                     # only when --txt was passed

diarized/<NAME>/                        # WhisperX outputs (only with --transcribe)
  <NAME>.transcript.json                # canonical, word-level
  <NAME>.transcript.srt                 # standard subtitle file
  <NAME>.transcript.rttm                # speaker-turns RTTM
  <NAME>.transcript.txt                 # flat "SPEAKER_xx: text" lines

viz/<NAME>/                             # interactive viewer (only with --visualize)
  viewer.html                           # self-contained HTML, no build step
  vocals.wav                            # copy or symlink of the audio
```

`<NAME>` is the input file's stem with extension stripped. It is the only
unique key; identical inputs across runs overwrite previous outputs.

The **single source of truth your app should consume is
`<NAME>.transcript.json`.** Everything else is derived from it.

---

## File formats

### `<NAME>.transcript.json` — canonical word-level transcript

This is the file you most likely want. It contains the audio's full
transcription with word-level timestamps and per-word speaker labels.

#### Schema

```jsonc
{
  "audio": "vocals.wav",        // basename of the audio that was transcribed
  "language": "en",             // ISO-639-1 code, auto-detected unless forced
  "segments": [                 // ordered, non-overlapping speech segments
    {
      "start": 7.051,           // seconds, float
      "end":   11.414,          // seconds, float (always > start)
      "speaker": "SPEAKER_02",  // string id, or null if diarization was skipped
      "text":  "thoughts of philosopher's philosopher ...",
      "words": [                // may be empty if alignment failed
        {
          "start": 7.051,
          "end":   7.351,
          "word":  "thoughts",  // raw token, may contain trailing punctuation
          "speaker": "SPEAKER_02"
        },
        // ...
      ]
    },
    // ...
  ]
}
```

#### Guarantees

- `segments` are sorted by `start` ascending.
- Each segment's `start <= end`. Adjacent segments may have a small gap
  (silence) but never overlap.
- `speaker` ids look like `SPEAKER_00`, `SPEAKER_01`, … assigned in the
  order pyannote first hears each speaker. They are **not** stable across
  different audio files.
- `text` is the segment's full transcription as a single string (already
  trimmed of leading/trailing whitespace).
- `words` contains every token output by Whisper, including punctuation
  attached to the previous word (e.g. `"poem."`). Concatenating
  `words[i].word + " "` reproduces (close to) `text`.
- A word's `start`/`end` may be `null` if forced alignment couldn't place
  it. Your UI should handle that gracefully (treat as un-clickable).
- `speaker` on a word may differ from the parent segment's `speaker` —
  pyannote reassigns per word when it disagrees with Whisper's segmentation.

#### Minimal TypeScript types

```ts
export type Word = {
  start: number | null;
  end: number | null;
  word: string;
  speaker: string | null;
};

export type Segment = {
  start: number;
  end: number;
  speaker: string | null;
  text: string;
  words: Word[];
};

export type Transcript = {
  audio: string;
  language: string | null;
  segments: Segment[];
};
```

---

### `<NAME>.transcript.srt` — SubRip subtitles

Standard SRT, one cue per segment, with a `[SPEAKER_xx]` prefix on the
text line:

```
1
00:00:07,051 --> 00:00:11,414
[SPEAKER_02] thoughts of philosopher's philosopher once been some verbal kind of trying to pronounce my son.

2
00:00:11,554 --> 00:00:14,095
[SPEAKER_02] Going to spontaneous verbal spirit without a hesitate.
```

Use this for any out-of-the-box video player, browser `<track>` element,
or third-party caption editor.

---

### `<NAME>.transcript.rttm` — NIST RTTM speaker turns

Plain-text RTTM with one row per **speaker turn** (consecutive same-speaker
segments are merged):

```
SPEAKER thoughts_of_a_foliose_fer 1 7.051 51.327 <NA> <NA> SPEAKER_02 <NA> <NA>
SPEAKER thoughts_of_a_foliose_fer 1 58.658 27.346 <NA> <NA> SPEAKER_01 <NA> <NA>
SPEAKER thoughts_of_a_foliose_fer 1 90.486 36.011 <NA> <NA> SPEAKER_00 <NA> <NA>
```

Columns of interest: `<file_id> 1 <start_seconds> <duration_seconds> <NA> <NA> <speaker_id>`.
Use this when feeding existing diarization tooling (`pyannote.metrics`,
ELAN, dscore, Praat plugins, etc.).

---

### `<NAME>.transcript.txt` — flat human-readable

```
00:00:07.051 --> 00:00:11.414  SPEAKER_02: thoughts of philosopher's philosopher once been some verbal kind of trying to pronounce my son.
00:00:11.554 --> 00:00:14.095  SPEAKER_02: Going to spontaneous verbal spirit without a hesitate.
```

Plain-text dump intended for quick inspection / copy-paste. Don't parse
this for programmatic use — use the JSON.

---

### Audio files

- **`separated/<demucs_model>/<NAME>/vocals.wav`** — vocals-only stem from
  Demucs. 44.1 kHz stereo PCM. This is the file the transcript timestamps
  refer to.
- **`no_vocals.wav`** — instrumental / background.
- **`drums.wav` / `bass.wav` / `other.wav`** — only present when the
  pipeline was run with `--keep-all-stems`.

All `.wav` files are standard PCM and play back in any modern browser via
`<audio>` or via `fetch()` + Web Audio API. No transcoding needed.

---

## Consuming from your application

### JavaScript / TypeScript (browser or Node)

```ts
import type { Transcript } from "./types";

async function loadTranscript(url: string): Promise<Transcript> {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`Failed to load transcript: ${r.status}`);
  return r.json();
}

function findActiveWord(t: Transcript, currentTime: number) {
  for (const seg of t.segments) {
    if (currentTime < seg.start) break;          // segments are sorted
    if (currentTime > seg.end) continue;
    for (const w of seg.words) {
      if (w.start == null || w.end == null) continue;
      if (currentTime >= w.start && currentTime <= w.end) return { seg, word: w };
    }
    return { seg, word: null };
  }
  return null;
}

function uniqueSpeakers(t: Transcript): string[] {
  const seen = new Set<string>();
  for (const s of t.segments) if (s.speaker) seen.add(s.speaker);
  return [...seen];
}
```

### Python

```python
import json
from pathlib import Path

def load_transcript(path: str | Path) -> dict:
    with open(path) as f:
        return json.load(f)

def speakers(transcript: dict) -> list[str]:
    return sorted({s["speaker"] for s in transcript["segments"] if s.get("speaker")})

def words_for(transcript: dict, speaker: str):
    for seg in transcript["segments"]:
        for w in seg.get("words", []):
            if w.get("speaker") == speaker and w.get("start") is not None:
                yield w
```

### Bulk discovery

If your app watches a directory for new pipeline runs, glob for the
canonical JSON to discover everything else:

```python
from pathlib import Path

PIPELINE_ROOT = Path("/Volumes/AUTOBOT/audio_sepration")

for transcript_json in (PIPELINE_ROOT / "diarized").glob("*/*.transcript.json"):
    name = transcript_json.parent.name                      # "<NAME>"
    vocals = next(
        PIPELINE_ROOT.glob(f"separated/*/{name}/vocals.wav"),
        None,                                               # may not exist
    )
    srt   = transcript_json.with_suffix(".srt")             # .json -> .srt
    rttm  = transcript_json.with_suffix(".rttm")
    viewer = PIPELINE_ROOT / "viz" / name / "viewer.html"
    yield {
        "name": name,
        "transcript": transcript_json,
        "srt": srt,
        "rttm": rttm,
        "vocals": vocals,
        "viewer": viewer if viewer.exists() else None,
    }
```

---

## Embedding the prebuilt viewer

Each pipeline run that includes `--transcribe` (or the explicit
`--visualize` flag) produces a fully self-contained
`viz/<NAME>/viewer.html`. The directory only depends on:

- `viewer.html` — the HTML + inlined transcript + JS (~50 KB).
- `vocals.wav` (sibling) — referenced by relative path; can be a symlink.

The viewer fetches `wavesurfer.js` v7 from a public CDN at runtime
(`cdn.jsdelivr.net`, with `unpkg.com` fallback). It works from `file://`,
`http://localhost:*`, or any web server.

### Three ways to embed

1. **Open standalone**
   `open viz/<NAME>/viewer.html` (or any `file://` URL).
   No code changes required.

2. **Serve as a static asset** from your existing app:

   ```nginx
   location /transcripts/ {
     alias /Volumes/AUTOBOT/audio_sepration/viz/;
   }
   ```

   then link to `/transcripts/<NAME>/viewer.html`.

3. **`<iframe>` it inside your own UI**:

   ```html
   <iframe src="/transcripts/<NAME>/viewer.html"
           style="width:100%; height:80vh; border:0"
           allow="autoplay"></iframe>
   ```

   The viewer uses standard `<audio>` under the hood, so no special
   permissions are required beyond regular media autoplay rules.

If your application has CSP that blocks third-party CDNs, host
`wavesurfer.esm.js`, `regions.esm.js`, and `timeline.esm.js` (v7 ESM
builds) yourself and patch the three `window.__WS_*_URL__` lines near
the top of `viewer.html` to point at your copies.

---

## Building your own UI from the JSON

If you'd rather render natively in your app instead of using the prebuilt
viewer, the transcript JSON is everything you need. A typical layout:

```mermaid
flowchart LR
    subgraph App
      Audio["HTML audio element / native player"]
      Wave["Waveform widget"]
      List["Segment / word list"]
    end
    Transcript[("transcript.json")] --> Wave
    Transcript --> List
    Wave -- seek --> Audio
    Audio -- timeupdate --> Wave
    Audio -- timeupdate --> List
    List -- click word --> Audio
```

Useful patterns:

- **Active-segment lookup** is O(log N) because segments are sorted —
  use binary search keyed on `start`.
- **Per-speaker color** — derive a stable color from `speaker` (e.g. an
  HSL hue from the trailing digits of `SPEAKER_xx`). Keep an explicit
  legend so users can recognize who is who.
- **Search** — index `segment.text` for full-text search; map matches
  back to `start` for click-to-seek.
- **Editing** — if you let users correct the transcript, treat the JSON
  as the editable source. SRT/RTTM/TXT can always be regenerated from
  it (see `_write_srt`, `_write_rttm`, `_write_txt` in
  [transcribe_whisperx.py](transcribe_whisperx.py) for reference
  implementations).

---

## Naming, idempotency, and rerunning

- Outputs are named after the **input file's stem**, not after `vocals`.
  Re-running the pipeline on the same input overwrites the previous
  outputs in place.
- Different input files with colliding stems (e.g. `episode_01.wav` in
  two folders) **will** clobber each other. Disambiguate before
  ingestion if that's a risk.
- The pipeline is safe to re-run with `--skip-separation` — it reuses the
  cached Demucs stems and only redoes diarization / transcription /
  viewer build.
- Nothing in the output directory is required to be world-writable;
  your app can mount it read-only.

---

## Quick checklist for ingestion

1. Watch (or list) `diarized/*/<NAME>.transcript.json`.
2. For each new file, locate the matching `vocals.wav` under
   `separated/<demucs_model>/<NAME>/`.
3. Load the JSON into your data store using the schema above.
4. Optionally surface the prebuilt viewer at
   `viz/<NAME>/viewer.html`, or render your own UI from the JSON.
5. Use `srt` / `rttm` files for tools that want those formats; they are
   strictly derived from the JSON, so prefer the JSON when possible.
