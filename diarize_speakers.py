#!/usr/bin/env python3
"""
Speaker diarization using pyannote.audio.

Identifies "who spoke when" in an audio file and writes the result as an
RTTM file (and optionally a human-readable text file).

Usage:
    python diarize_speakers.py <audio_file> [options]

Authentication:
    The pyannote pipelines are gated on Hugging Face. Before first use:
      1. Create an account at https://huggingface.co
      2. Accept the user conditions at ALL THREE pages:
           - https://hf.co/pyannote/speaker-diarization-3.1
           - https://hf.co/pyannote/segmentation-3.0
           - https://hf.co/pyannote/speaker-diarization-community-1
      3. Create an access token at https://hf.co/settings/tokens
      4. Provide it via --hf-token, the HF_TOKEN env var, or `huggingface-cli login`.
"""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import warnings
from pathlib import Path

# Silence noisy third-party deprecation/runtime warnings that don't affect
# correctness (librosa's pkg_resources deprecation, pyannote's torchcodec
# advisory when it's absent, numeric edge cases in pooling, etc).
warnings.filterwarnings("ignore", category=UserWarning)
warnings.filterwarnings("ignore", category=DeprecationWarning)
warnings.filterwarnings("ignore", category=FutureWarning)

# Formats that pyannote/soundfile cannot read natively and must be transcoded
# to WAV via ffmpeg first.
NEEDS_TRANSCODE = {".wma", ".m4a", ".aac", ".mp4", ".opus", ".webm", ".amr", ".ac3"}


def format_timestamp(seconds: float) -> str:
    """Format seconds as HH:MM:SS.mmm."""
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = seconds % 60
    return f"{hours:02d}:{minutes:02d}:{secs:06.3f}"


def _require_ffmpeg() -> None:
    if shutil.which("ffmpeg") is None:
        raise RuntimeError(
            "ffmpeg not found on PATH. Install it (e.g. `brew install ffmpeg`) "
            "to use non-WAV inputs such as .wma."
        )


def transcode_to_wav(src: Path, dst: Path) -> None:
    """Transcode arbitrary audio to mono 16 kHz 16-bit PCM WAV via ffmpeg."""
    _require_ffmpeg()
    cmd = [
        "ffmpeg", "-y",
        "-i", str(src),
        "-vn", "-ac", "1", "-ar", "16000",
        "-acodec", "pcm_s16le",
        str(dst),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def transcode_to_raw_f32(src: Path, dst: Path, sample_rate: int = 16000) -> int:
    """Transcode to raw little-endian float32 (no WAV header) via ffmpeg.

    Returns the number of frames written. The output file is a flat stream
    of float32 samples at ``sample_rate`` Hz, mono, which is exactly torch's
    tensor layout for a single-channel waveform.
    """
    _require_ffmpeg()
    cmd = [
        "ffmpeg", "-y",
        "-i", str(src),
        "-vn", "-ac", "1", "-ar", str(sample_rate),
        "-f", "f32le", "-acodec", "pcm_f32le",
        str(dst),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    return dst.stat().st_size // 4  # float32 = 4 bytes per sample


def main():
    parser = argparse.ArgumentParser(
        description="Perform speaker diarization on an audio file using pyannote.audio"
    )
    parser.add_argument(
        "audio_file",
        type=str,
        help="Path to the audio file to diarize"
    )
    parser.add_argument(
        "-m", "--model",
        type=str,
        default="pyannote/speaker-diarization-3.1",
        help="Pretrained pipeline name (default: pyannote/speaker-diarization-3.1)"
    )
    parser.add_argument(
        "-o", "--out",
        type=str,
        default="diarized",
        help="Output directory (default: diarized)"
    )
    parser.add_argument(
        "-d", "--device",
        type=str,
        default="cpu",
        choices=["cpu", "cuda", "mps"],
        help="Device to use (default: cpu, use 'mps' for Apple Silicon)"
    )
    parser.add_argument(
        "--num-speakers",
        type=int,
        default=None,
        help="Exact number of speakers (if known)"
    )
    parser.add_argument(
        "--min-speakers",
        type=int,
        default=None,
        help="Minimum number of speakers"
    )
    parser.add_argument(
        "--max-speakers",
        type=int,
        default=None,
        help="Maximum number of speakers"
    )
    parser.add_argument(
        "--hf-token",
        type=str,
        default=None,
        help="Hugging Face access token (falls back to HF_TOKEN env var)"
    )
    parser.add_argument(
        "--txt",
        action="store_true",
        help="Also write a human-readable .txt transcript of segments"
    )
    parser.add_argument(
        "--output-name",
        type=str,
        default=None,
        help="Base name for output files (default: input filename without extension)"
    )
    parser.add_argument(
        "--tmp-dir",
        type=str,
        default=None,
        help="Where to place the intermediate transcoded WAV (default: system temp). "
             "Useful for big files: point this at a disk with plenty of space, "
             "e.g. /Volumes/AUTOBOT/tmp"
    )
    parser.add_argument(
        "--mmap",
        action="store_true",
        help="Memory-map the audio file instead of loading it into RAM. Keeps "
             "resident memory small for very long recordings (hours+). "
             "Adds a small upfront transcode step."
    )

    args = parser.parse_args()

    audio_path = Path(args.audio_file)
    if not audio_path.exists():
        print(f"Error: File '{args.audio_file}' not found.", file=sys.stderr)
        sys.exit(1)

    hf_token = args.hf_token or os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_TOKEN")

    try:
        import torch
        from pyannote.audio import Pipeline
    except ModuleNotFoundError as e:
        missing = e.name or ""
        if missing in {"pyannote", "pyannote.audio", "torch"}:
            print(
                f"Error: '{missing}' is not installed. Activate the "
                "'audio_separator' conda environment first:\n"
                "    conda activate audio_separator",
                file=sys.stderr,
            )
        else:
            print(
                f"Error: pyannote.audio failed to import because a transitive "
                f"dependency '{missing}' is missing.\n"
                f"Install it with:\n"
                f"    conda run -n audio_separator pip install {missing}",
                file=sys.stderr,
            )
        print(f"Import error: {e}", file=sys.stderr)
        sys.exit(1)
    except ImportError as e:
        print(f"Error importing pyannote.audio: {e}", file=sys.stderr)
        sys.exit(1)

    print(f"Loading pipeline: {args.model}")

    def _load_pipeline():
        # pyannote.audio 4.x uses `token=`, 3.x uses `use_auth_token=`.
        # Try the new kwarg first and fall back for older installs.
        try:
            return Pipeline.from_pretrained(args.model, token=hf_token)
        except TypeError as te:
            if "token" in str(te):
                return Pipeline.from_pretrained(args.model, use_auth_token=hf_token)
            raise

    try:
        pipeline = _load_pipeline()
    except Exception as e:
        print(f"Error loading pipeline: {e}", file=sys.stderr)
        print(
            "\nMake sure you have:\n"
            "  1. Accepted the model conditions on Hugging Face at ALL THREE pages:\n"
            "       https://hf.co/pyannote/speaker-diarization-3.1\n"
            "       https://hf.co/pyannote/segmentation-3.0\n"
            "       https://hf.co/pyannote/speaker-diarization-community-1\n"
            "  2. Provided a valid token via --hf-token, the HF_TOKEN env var,\n"
            "     or `huggingface-cli login`.",
            file=sys.stderr,
        )
        sys.exit(1)

    if pipeline is None:
        print(
            "Error: Pipeline.from_pretrained returned None. This usually means "
            "authentication failed or the model conditions were not accepted.",
            file=sys.stderr,
        )
        sys.exit(1)

    try:
        pipeline.to(torch.device(args.device))
    except Exception as e:
        print(f"Warning: Could not move pipeline to {args.device} ({e}). Using CPU.", file=sys.stderr)

    diarize_kwargs = {}
    if args.num_speakers is not None:
        diarize_kwargs["num_speakers"] = args.num_speakers
    if args.min_speakers is not None:
        diarize_kwargs["min_speakers"] = args.min_speakers
    if args.max_speakers is not None:
        diarize_kwargs["max_speakers"] = args.max_speakers

    # Transcode unsupported formats (e.g. .wma) to a WAV that soundfile can
    # read. We then hand pyannote a {'waveform': tensor, 'sample_rate': sr}
    # dict to bypass torchcodec entirely (which is intentionally not installed
    # in this env; see README).
    #
    # Two knobs:
    #   --tmp-dir  : put the intermediate WAV on a specific disk (e.g. an
    #                external volume with lots of space).
    #   --mmap     : memory-map the WAV instead of copying it into RAM. The
    #                OS pages bytes in on demand; useful for multi-hour files.
    # Resolve the directory where intermediate artifacts will live.
    parent_tmp = Path(args.tmp_dir).expanduser() if args.tmp_dir else None
    if parent_tmp is not None:
        parent_tmp.mkdir(parents=True, exist_ok=True)

    try:
        import soundfile as sf
        import numpy as np
    except ImportError as e:
        print(f"Error: soundfile/numpy required to preload audio: {e}", file=sys.stderr)
        sys.exit(1)

    tmp_dir = None
    sample_rate = 16000  # target rate when we transcode

    try:
        if args.mmap:
            # Transcode (or re-encode) to a raw float32 stream laid out as
            # (time,) samples for mono, then memory-map it directly as a
            # (1, time) tensor. Resident RAM stays small regardless of
            # duration; the OS pages samples in on demand.
            tmp_dir = tempfile.mkdtemp(
                prefix="diarize_", dir=str(parent_tmp) if parent_tmp else None
            )
            raw_path = Path(tmp_dir) / f"{audio_path.stem}.f32"
            print(f"Transcoding to raw float32 via ffmpeg -> {raw_path}")
            try:
                frames = transcode_to_raw_f32(audio_path, raw_path, sample_rate)
            except subprocess.CalledProcessError as e:
                stderr = e.stderr.decode(errors="replace") if e.stderr else ""
                print(f"ffmpeg failed:\n{stderr}", file=sys.stderr)
                sys.exit(1)
            except RuntimeError as e:
                print(f"Error: {e}", file=sys.stderr)
                sys.exit(1)

            size_mb = raw_path.stat().st_size / 1e6
            print(
                f"Memory-mapping {size_mb:.1f} MB of audio "
                f"(bytes stay on disk, paged in on demand)"
            )
            mm = np.memmap(str(raw_path), dtype=np.float32, mode="r", shape=(frames,))
            # from_numpy shares the mmap; unsqueeze adds the channel dim
            # without any copy.
            waveform = torch.from_numpy(mm).unsqueeze(0)
        else:
            # Transcode non-WAV inputs; leave WAVs alone.
            wav_path = audio_path
            if audio_path.suffix.lower() in NEEDS_TRANSCODE:
                tmp_dir = tempfile.mkdtemp(
                    prefix="diarize_", dir=str(parent_tmp) if parent_tmp else None
                )
                converted = Path(tmp_dir) / f"{audio_path.stem}.wav"
                print(f"Transcoding to WAV via ffmpeg -> {converted}")
                try:
                    transcode_to_wav(audio_path, converted)
                except subprocess.CalledProcessError as e:
                    stderr = e.stderr.decode(errors="replace") if e.stderr else ""
                    print(f"ffmpeg failed:\n{stderr}", file=sys.stderr)
                    sys.exit(1)
                except RuntimeError as e:
                    print(f"Error: {e}", file=sys.stderr)
                    sys.exit(1)
                wav_path = converted

            print(f"Loading audio into RAM: {wav_path}")
            waveform_np, sample_rate = sf.read(
                str(wav_path), dtype="float32", always_2d=True
            )
            # soundfile returns (time, channels); pyannote expects (channels, time).
            waveform = torch.from_numpy(np.ascontiguousarray(waveform_np.T))
    except Exception as e:
        print(f"Error reading audio: {e}", file=sys.stderr)
        if tmp_dir is not None:
            shutil.rmtree(tmp_dir, ignore_errors=True)
        sys.exit(1)

    audio_input = {"waveform": waveform, "sample_rate": int(sample_rate)}

    duration = waveform.shape[-1] / float(sample_rate)
    mode = "mmap" if args.mmap else "RAM"
    print(
        f"Ready: {waveform.shape[0]} channel(s), {sample_rate} Hz, "
        f"{duration:.1f}s ({mode}). Running diarization..."
    )
    print("This may take a while...\n")

    try:
        result = pipeline(audio_input, **diarize_kwargs)
    except Exception as e:
        print(f"Error during diarization: {e}", file=sys.stderr)
        sys.exit(1)
    finally:
        if tmp_dir is not None:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    # pyannote.audio 4.x returns a DiarizeOutput wrapper; 3.x returned the
    # Annotation directly. Unwrap to the underlying pyannote.core.Annotation.
    diarization = getattr(result, "speaker_diarization", result)
    if not hasattr(diarization, "itertracks"):
        print(
            f"Error: unexpected pipeline output type: {type(result).__name__}. "
            f"Attributes: {sorted(a for a in dir(result) if not a.startswith('_'))}",
            file=sys.stderr,
        )
        sys.exit(1)

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = args.output_name if args.output_name else audio_path.stem

    rttm_path = out_dir / f"{stem}.rttm"
    with open(rttm_path, "w") as f:
        diarization.write_rttm(f)

    speakers = sorted({label for _, _, label in diarization.itertracks(yield_label=True)})
    total_segments = sum(1 for _ in diarization.itertracks(yield_label=True))

    print(f"Found {len(speakers)} speaker(s) across {total_segments} segment(s):")
    for spk in speakers:
        print(f"  - {spk}")

    if args.txt:
        txt_path = out_dir / f"{stem}.txt"
        with open(txt_path, "w") as f:
            for turn, _, speaker in diarization.itertracks(yield_label=True):
                f.write(
                    f"{format_timestamp(turn.start)} --> "
                    f"{format_timestamp(turn.end)}  {speaker}\n"
                )
        print(f"Transcript:  {txt_path}")

    print(f"\n✓ Diarization complete! RTTM saved to: {rttm_path}")


if __name__ == "__main__":
    main()
