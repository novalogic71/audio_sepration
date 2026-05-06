# Audio Separation & Effect Removal Setup

This project uses **Demucs**, **pyannote.audio**, and **RemFx** for high-quality audio source separation and effect removal.

## Conda Environment

A conda environment named `audio_separator` has been created with Python 3.10.

### Activating the Environment

```bash
conda activate audio_separator
```

### Deactivating the Environment

```bash
conda deactivate
```

## Installation

The following packages have been installed:
- **demucs** (v4.0.1) - State-of-the-art music source separation
- **pyannote.audio** (v4.0.3) - Neural building blocks for speaker diarization and speech processing
- **WhisperX** (v3.8.5) - ASR + word-level forced alignment + pyannote diarization
- **RemFx** - General purpose audio effect removal (removes reverb, chorus, delay, distortion, compression)

## Usage

### Demucs - Music Source Separation

Demucs separates music into 4 stems: `drums`, `bass`, `vocals`, and `other`.

#### Command Line Interface

```bash
# Basic usage
conda run -n audio_separator python -m demucs.separate /path/to/audio.wav

# Or activate environment first
conda activate audio_separator
python -m demucs.separate /path/to/audio.wav
```

#### Common Options

- `-n NAME, --name NAME`: Model name (default: `htdemucs`)
  - Available models: `htdemucs`, `htdemucs_ft`, `mdx`, `mdx_extra`, `mdx_extra_q`
- `-o OUT, --out OUT`: Output folder (default: `separated`)
- `--two-stems STEM`: Extract only one stem (`vocals` or `drums`)
- `-d DEVICE, --device DEVICE`: Device (`cpu`, `cuda`, `mps` for Apple Silicon)
- `--shifts SHIFTS`: Number of random shifts for equivariant stabilization (default: 1)
- `--segment SEGMENT`: Segment length in seconds (default: 10)

#### Examples

```bash
# Separate with default model (htdemucs)
python -m demucs.separate song.mp3

# Use a different model
python -m demucs.separate -n mdx_extra song.mp3

# Extract only vocals
python -m demucs.separate --two-stems vocals song.mp3

# Use Apple Silicon GPU (MPS)
python -m demucs.separate -d mps song.mp3

# Custom output directory
python -m demucs.separate -o ./output song.mp3
```

#### Python API

```python
import torch
from demucs.pretrained import get_model
from demucs.apply import apply_model
from demucs.audio import AudioFile

# Load model
model = get_model('htdemucs')
model.eval()

# Load audio
wav, sr = AudioFile("song.mp3").read()

# Separate sources
sources = apply_model(model, wav[None], device="cpu")[0]

# sources shape: (4, channels, samples)
# sources[0] = drums
# sources[1] = bass  
# sources[2] = vocals
# sources[3] = other
```

### pyannote.audio - Speaker Diarization

pyannote.audio provides neural building blocks for speaker diarization ("who spoke when") and other speech processing tasks.

#### Authentication (required, one-time)

The pyannote pipelines are gated on Hugging Face. Before first use:

1. Create an account at https://huggingface.co
2. Accept the user conditions at **all three** pages (pyannote.audio 4.x
   pulls weights from three separate gated repos):
   - https://hf.co/pyannote/speaker-diarization-3.1
   - https://hf.co/pyannote/segmentation-3.0
   - https://hf.co/pyannote/speaker-diarization-community-1
3. Create an access token at https://hf.co/settings/tokens
4. Provide it one of these ways:
   ```bash
   export HF_TOKEN=hf_xxx            # recommended
   # or
   huggingface-cli login
   # or pass --hf-token hf_xxx to the script
   ```

#### Supported Input Formats

- **WAV** — read natively (fast path, no transcoding).
- **FLAC, MP3, OGG** — read natively via libsndfile.
- **WMA, M4A, AAC, MP4, OPUS, WEBM, AMR, AC3** — auto-transcoded to a
  temporary 16 kHz mono WAV via `ffmpeg` (must be on `PATH`). The temp file
  is deleted after diarization; output timestamps refer to the original audio.

On macOS: `brew install ffmpeg` if it's not already installed.

#### Command Line Interface

Use the helper script `diarize_speakers.py`:

```bash
# Basic usage (writes diarized/<name>.rttm)
python diarize_speakers.py meeting.wav

# .wma input is auto-converted via ffmpeg
python diarize_speakers.py interview.wma --txt

# Also write a human-readable transcript
python diarize_speakers.py meeting.wav --txt

# Use Apple Silicon GPU
python diarize_speakers.py meeting.wav -d mps

# Known number of speakers (much more accurate when you know it)
python diarize_speakers.py meeting.wav --num-speakers 3

# Bounded guess
python diarize_speakers.py meeting.wav --min-speakers 2 --max-speakers 5

# Custom output directory and explicit token
python diarize_speakers.py meeting.wav -o ./diarized --hf-token hf_xxx
```

#### Common Options

- `-m, --model`: Pretrained pipeline (default: `pyannote/speaker-diarization-3.1`)
- `-o, --out`: Output directory (default: `diarized`)
- `-d, --device`: `cpu`, `cuda`, or `mps` (Apple Silicon)
- `--num-speakers`: Exact number of speakers, if known
- `--min-speakers` / `--max-speakers`: Bounds on speaker count
- `--hf-token`: Hugging Face token (falls back to `HF_TOKEN` env var)
- `--txt`: Also emit a `.txt` transcript with `HH:MM:SS.mmm` timestamps

#### Output Format

The RTTM file follows the NIST Rich Transcription Time Marked format:

```
SPEAKER meeting 1 3.12 2.45 <NA> <NA> SPEAKER_00 <NA> <NA>
SPEAKER meeting 1 5.60 1.80 <NA> <NA> SPEAKER_01 <NA> <NA>
```

With `--txt`, a readable file is also produced:

```
00:00:03.120 --> 00:00:05.570  SPEAKER_00
00:00:05.600 --> 00:00:07.400  SPEAKER_01
```

#### Python API

```python
import torch
from pyannote.audio import Pipeline

pipeline = Pipeline.from_pretrained(
    "pyannote/speaker-diarization-3.1",
    use_auth_token="hf_xxx",  # or set HF_TOKEN env var
)
pipeline.to(torch.device("mps"))  # or "cuda" / "cpu"

diarization = pipeline("meeting.wav", num_speakers=3)

for turn, _, speaker in diarization.itertracks(yield_label=True):
    print(f"{turn.start:.2f}s - {turn.end:.2f}s  {speaker}")
```

#### Combining with Demucs

For noisy recordings, running Demucs' vocals stem through diarization often improves results:

```bash
python separate_audio.py meeting.wav --two-stems vocals -d mps
python diarize_speakers.py separated/htdemucs/meeting/vocals.wav --txt -d mps
```

#### Note on torchcodec

You may see warnings about torchcodec/FFmpeg. This is normal — pyannote.audio can still work by using audio preloaded in memory as a dictionary with `{'waveform': tensor, 'sample_rate': int}` format.

### WhisperX - Transcription + word-level alignment + diarization

WhisperX runs three models back-to-back in a single script:

1. **Faster-Whisper** ASR (CTranslate2 backend) for the base transcript.
2. **wav2vec2 forced alignment** for word-level timestamps.
3. **pyannote** speaker diarization (the same models you already accepted for
   `diarize_speakers.py`), followed by a per-word speaker assignment.

The output is a canonical `transcript.json` (consumed by `visualize.py`) plus
an SRT, an RTTM, and a flat TXT.

> **macOS note:** CTranslate2 (the Whisper backend) does **not** support MPS —
> it is CPU-only on Apple Silicon. The alignment step *does* support MPS and
> will use it if you pass `--align-device mps`. `int8` compute keeps RAM
> modest; bump to `int8_float32` or `float32` for marginally higher accuracy.

#### Command Line

```bash
# Basic: transcribe vocals.wav with the default small.en model
python transcribe_whisperx.py separated/htdemucs_ft/song/vocals.wav

# Higher accuracy, slower
python transcribe_whisperx.py song_vocals.wav --model medium.en

# Multilingual input, auto-detect language
python transcribe_whisperx.py interview.wav --model large-v3

# Known speaker count + custom output dir
python transcribe_whisperx.py vocals.wav --num-speakers 2 -o diarized

# Skip diarization (fastest, no speaker labels)
python transcribe_whisperx.py vocals.wav --no-diarize
```

#### Output (under `diarized/<name>/`)

- `<name>.transcript.json` — word-level, canonical schema used by the viewer.
- `<name>.transcript.srt` — subtitle file with `[SPEAKER_xx]` prefixes.
- `<name>.transcript.rttm` — speaker turns merged from consecutive same-speaker segments.
- `<name>.transcript.txt` — human-readable flat transcript.

### visualize.py - Interactive HTML waveform viewer

Builds a single-file HTML page with a **wavesurfer.js** waveform, colored
speaker regions, and a click-to-seek transcript.

```bash
python visualize.py \
    --audio-file separated/htdemucs_ft/song/vocals.wav \
    --transcript-json diarized/song/song.transcript.json \
    --output-dir viz/song

open viz/song/viewer.html
```

The viewer copies the audio next to `viewer.html` (pass `--symlink-audio` to
symlink instead) and loads `wavesurfer.js` v7 from a CDN with a fallback. It
has no build step — it's a plain HTML file you can open with `file://` or
`open`.

**Controls:** Space toggles play/pause; left/right arrows skip 5 s; clicking
the waveform, a colored region, or any word seeks the audio.

### RemFx - Audio Effect Removal

RemFx removes audio effects from recordings. It can detect and remove: **chorus**, **delay**, **distortion**, **dynamic range compression**, and **reverb**.

#### Command Line Interface

```bash
# Using the helper script
python remove_effects.py audio_with_effects.wav -o dry_output.wav

# Or directly with RemFx
cd RemFx
python scripts/remfx_detect.py +exp=remfx_detect +audio_input=audio.wav +output_path=dry.wav
```

#### Examples

```bash
# Remove effects (auto-detects which effects are present)
python remove_effects.py song_with_reverb.wav

# Specify output file
python remove_effects.py song_with_effects.wav -o clean_song.wav
```

#### How It Works

RemFx uses a two-stage approach:
1. **Effect Detection**: Uses a classifier to detect which effects are present
2. **Effect Removal**: Applies effect-specific removal models in sequence

The models are automatically selected based on detected effects, making it a general-purpose solution that works with multiple effects simultaneously.

#### Supported Effects

- **Chorus** - Removes chorus/flanging effects
- **Delay** - Removes echo/delay effects  
- **Distortion** - Removes overdrive/distortion effects
- **Compressor** - Removes dynamic range compression
- **Reverb** - Removes reverb/room effects

#### Removing Specific Effects

To remove only Chorus (without detecting other effects):

```bash
# Direct Chorus removal (faster, assumes chorus is present)
python remove_chorus.py audio_with_chorus.wav -o clean_audio.wav

# With detection (detects if chorus is present first)
python remove_chorus.py audio_with_chorus.wav --detect -o clean_audio.wav
```

The `remove_chorus.py` script uses a Chorus-specific model for targeted removal.

## Package Information

- **Demucs**: v4.0.1 - https://github.com/facebookresearch/demucs
- **pyannote.audio**: v4.0.3 - https://github.com/pyannote/pyannote-audio
- **WhisperX**: v3.8.5 - https://github.com/m-bain/whisperX
- **wavesurfer.js**: v7 (loaded from CDN by the viewer) - https://wavesurfer.xyz/
- **RemFx**: Latest - https://github.com/mhrice/RemFx
- **Python**: 3.10
- **PyTorch**: 2.8.0

## Model Performance

Demucs models (in order of quality):
1. `mdx_extra_q` - Highest quality (slower)
2. `mdx_extra` - Very high quality
3. `htdemucs_ft` - Fine-tuned version
4. `htdemucs` - Default, good balance of speed/quality
5. `mdx` - Faster, slightly lower quality

## Complete Pipeline Example

You can combine these tools for a complete audio processing workflow:

```bash
# 1. Separate audio into stems using Demucs
python separate_audio.py song.mp3 -n mdx_extra --two-stems vocals

# 2. Remove effects from vocals using RemFx
python remove_effects.py separated/htdemucs/song/vocals.wav -o clean_vocals.wav

# 3. Run speaker diarization on the cleaned vocals
python diarize_speakers.py clean_vocals.wav --txt -d mps
```

### One-shot: Demucs → pyannote → WhisperX → HTML viewer via `pipeline.py`

`pipeline.py` chains `separate_audio.py`, `diarize_speakers.py`,
`transcribe_whisperx.py`, and `visualize.py` into a single command:

```bash
# Classic: separate vocals then diarize them
python pipeline.py song.wma -d mps --num-speakers 2 --txt

# Full transcription + interactive HTML viewer (Demucs -> WhisperX -> viewer)
python pipeline.py song.wma --transcribe --asr-model small.en --skip-pyannote
open viz/song/viewer.html

# Higher ASR accuracy (slower)
python pipeline.py song.wma --transcribe --asr-model medium.en --skip-pyannote

# Run BOTH the standalone pyannote step and WhisperX (they're independent)
python pipeline.py song.wma --transcribe --txt

# Skip the viewer even when transcribing
python pipeline.py song.wma --transcribe --no-visualize

# Keep all 4 stems (drums, bass, other, vocals) AND diarize vocals
python pipeline.py song.wma -d mps --keep-all-stems --txt

# Reuse a previously-separated vocals stem (skip Demucs)
python pipeline.py song.wma -d mps --txt --skip-separation

# Cranked-up quality (slower, cleaner vocals)
python pipeline.py song.wma -d mps --shifts 10 --overlap 0.75 --txt
```

**Defaults are tuned for vocal quality:**

- Model: `htdemucs_ft` (fine-tuned, best vocal isolation)
- `--shifts 5` (vs. Demucs's default of 1)
- `--overlap 0.5` (vs. Demucs's default of 0.25)

Expect ~3–5× slower than the bare defaults but noticeably cleaner vocals,
which also improves downstream diarization accuracy.

What it does, in order:

1. If the input is `.wma`/`.m4a`/`.aac`/etc., transcode to 44.1 kHz stereo
   WAV via ffmpeg (Demucs needs a readable format).
2. Run Demucs → writes `separated/<model>/<name>/vocals.wav` (plus
   `no_vocals.wav` by default, or all four stems with `--keep-all-stems`).
3. (Unless `--skip-pyannote`) Run standalone pyannote diarization on the
   vocals stem → writes `diarized/<original_filename>.rttm` (and `.txt` with
   `--txt`).
4. (If `--transcribe`) Run WhisperX on the vocals stem → writes
   `diarized/<name>/<name>.transcript.{json,srt,rttm,txt}`.
5. (If `--visualize`, implied by `--transcribe`) Build
   `viz/<name>/viewer.html` — a single-file interactive waveform viewer with
   a synchronized click-to-seek transcript.

Outputs are named after the original input file, not "vocals", so repeated
runs don't overwrite each other.

Key options:

- `-d {cpu,cuda,mps}` — device for Demucs and pyannote (WhisperX's ASR step
  always runs on CPU via CTranslate2 on macOS; its alignment step can use MPS)
- `--demucs-model {htdemucs,htdemucs_ft,mdx,mdx_extra,mdx_extra_q}`
- `--shifts N` — higher = cleaner stems, slower (1–10)
- `--overlap F` — higher = smoother stems, slower (0–1)
- `--keep-all-stems` — produce drums/bass/other/vocals instead of vocals/no_vocals
- `--num-speakers N` / `--min-speakers N` / `--max-speakers N`
- `--skip-separation` — reuse an existing Demucs output
- `--skip-pyannote` — skip the standalone pyannote step (WhisperX already
  diarizes internally when `--transcribe` is set)
- `--transcribe` — run WhisperX (ASR + word-level alignment + diarization)
- `--asr-model NAME` — Whisper model (default `small.en`; try `medium.en`,
  `large-v3`)
- `--asr-language CODE` — force language, e.g. `en` (default: auto-detect)
- `--asr-compute-type {int8,int8_float16,int8_float32,float16,float32}`
- `--visualize` / `--no-visualize` — enable/disable the HTML viewer
- `--viz-dir DIR` — root dir for viewers (default: `viz`)
- `--txt` — emit a human-readable transcript next to the pyannote RTTM
- `--hf-token hf_...` — one-off auth (otherwise uses `HF_TOKEN` or cached login)
- `--keep-transcoded` — don't delete the intermediate WAV (debug aid)

See `python pipeline.py --help` for the full list.

## Tips

- For best quality, use `mdx_extra_q` or `mdx_extra` models with Demucs
- Use `--shifts 5` for better quality (slower)
- For Apple Silicon Macs, use `-d mps` to leverage GPU acceleration
- Demucs works best with high-quality input audio
- RemFx checkpoints are downloaded automatically on first use
- RemFx works best on audio that was processed with effects (not natural recordings)


```bash
# Best quality: fine-tuned model + more shifts (slower)
python pipeline.py song.wma -d mps --demucs-model htdemucs_ft --shifts 5 --txt

# You already separated it once — skip Demucs, just re-diarize
python pipeline.py song.wma -d mps --txt --skip-separation

# Two speakers, explicitly
python pipeline.py podcast.mp3 -d mps --num-speakers 2 --txt

# Loose bounds when you don't know the count
python pipeline.py meeting.m4a -d mps --min-speakers 2 --max-speakers 6 --txt

# End-to-end: stems + WhisperX transcription + interactive HTML viewer
python pipeline.py podcast.mp3 -d mps --transcribe --asr-model medium.en \
    --skip-pyannote --num-speakers 2
open viz/podcast/viewer.html
```