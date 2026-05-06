#!/usr/bin/env python3
"""
End-to-end pipeline: stem separation (Demucs) + speaker diarization (pyannote)
+ optional transcription (WhisperX) + optional interactive HTML viewer.

1. (Optional) Transcode non-WAV inputs (e.g. .wma) to WAV via ffmpeg.
2. Run Demucs to isolate the vocals stem.
3. Run pyannote speaker diarization on the vocals stem (unless --skip-pyannote
   or --transcribe, which already diarizes internally).
4. Run WhisperX on the vocals stem (ASR + word-level alignment + pyannote
   diarization) when --transcribe is set.
5. Build a self-contained HTML viewer (waveform + click-to-seek transcript)
   when --visualize is set (implied by --transcribe).

Usage:
    python pipeline.py <audio_file> [options]

Examples:
    python pipeline.py song.wma --num-speakers 2 --txt
    python pipeline.py song.wma --transcribe --asr-model small.en
"""

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

NEEDS_TRANSCODE = {".wma", ".m4a", ".aac", ".mp4", ".opus", ".webm", ".amr", ".ac3"}
SCRIPT_DIR = Path(__file__).resolve().parent


def transcode_to_wav(src: Path, dst: Path) -> None:
    """Transcode any audio to 44.1 kHz stereo PCM WAV via ffmpeg.

    Keep full bandwidth / stereo here so Demucs has the best possible input;
    the diarization step will internally downmix/resample as needed.
    """
    if shutil.which("ffmpeg") is None:
        raise RuntimeError(
            "ffmpeg not found on PATH. Install it (e.g. `brew install ffmpeg`)."
        )
    cmd = [
        "ffmpeg", "-y",
        "-i", str(src),
        "-vn",
        "-ac", "2",
        "-ar", "44100",
        "-acodec", "pcm_s16le",
        str(dst),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Separate vocals with Demucs, then diarize the vocals stem with "
            "pyannote.audio. Single command, two scripts chained."
        )
    )
    parser.add_argument("audio_file", type=str, help="Input audio file")
    parser.add_argument(
        "-d", "--device",
        default="cpu",
        choices=["cpu", "cuda", "mps"],
        help="Device for both Demucs and pyannote (default: cpu)",
    )
    parser.add_argument(
        "--demucs-model",
        default="htdemucs_ft",
        choices=["htdemucs", "htdemucs_ft", "mdx", "mdx_extra", "mdx_extra_q"],
        help="Demucs model (default: htdemucs_ft, fine-tuned for cleaner vocals)",
    )
    parser.add_argument(
        "--separated-dir", default="separated",
        help="Where Demucs writes stems (default: separated)",
    )
    parser.add_argument(
        "--diarized-dir", default="diarized",
        help="Where diarization writes RTTM/TXT (default: diarized)",
    )
    parser.add_argument(
        "--shifts", type=int, default=5,
        help="Demucs shifts: higher = cleaner stems, slower (default: 5; 1 = fastest, 10 = max)",
    )
    parser.add_argument(
        "--overlap", type=float, default=0.5,
        help="Demucs segment overlap: higher = smoother stems, slower (default: 0.5)",
    )
    parser.add_argument(
        "--keep-all-stems",
        action="store_true",
        help="Keep all 4 stems (drums/bass/other/vocals) instead of just vocals/no_vocals",
    )
    parser.add_argument("--num-speakers", type=int, default=None)
    parser.add_argument("--min-speakers", type=int, default=None)
    parser.add_argument("--max-speakers", type=int, default=None)
    parser.add_argument(
        "--hf-token", default=None,
        help="Hugging Face token for pyannote (falls back to HF_TOKEN env var)",
    )
    parser.add_argument(
        "--txt", action="store_true",
        help="Also write a human-readable diarization transcript",
    )
    parser.add_argument(
        "--skip-separation", action="store_true",
        help="Skip Demucs; assume the vocals stem already exists from a previous run",
    )
    parser.add_argument(
        "--keep-transcoded", action="store_true",
        help="Keep the intermediate transcoded WAV (useful for debugging)",
    )
    parser.add_argument(
        "--tmp-dir",
        type=str,
        default=None,
        help="Directory for intermediate transcoded audio (default: system temp). "
             "Point this at a drive with plenty of space for long recordings.",
    )
    parser.add_argument(
        "--mmap",
        action="store_true",
        help="Have the diarization step memory-map the audio instead of loading "
             "it into RAM. Useful for multi-hour recordings.",
    )
    parser.add_argument(
        "--transcribe", action="store_true",
        help="Run WhisperX on the vocals stem: ASR + word-level alignment + "
             "pyannote diarization. Produces transcript.{json,srt,rttm,txt}.",
    )
    parser.add_argument(
        "--asr-model", default="small.en",
        help="Whisper model for --transcribe (default: small.en). "
             "Try 'medium.en' or 'large-v3' for higher accuracy at the cost of speed.",
    )
    parser.add_argument(
        "--asr-language", default=None,
        help="Force the ASR language code (e.g. 'en'). Default: auto-detect.",
    )
    parser.add_argument(
        "--asr-compute-type", default="int8",
        choices=["int8", "int8_float16", "int8_float32", "float16", "float32"],
        help="CTranslate2 compute type for Whisper (default: int8).",
    )
    parser.add_argument(
        "--skip-pyannote", action="store_true",
        help="Skip the standalone pyannote diarization step. Useful with "
             "--transcribe, since WhisperX does diarization internally.",
    )
    parser.add_argument(
        "--visualize", dest="visualize", action="store_true", default=None,
        help="Build viz/<name>/viewer.html (interactive waveform + transcript). "
             "Implied by --transcribe unless --no-visualize is also passed.",
    )
    parser.add_argument(
        "--no-visualize", dest="visualize", action="store_false",
        help="Disable the HTML viewer even when --transcribe is set.",
    )
    parser.add_argument(
        "--viz-dir", default="viz",
        help="Root directory for the HTML viewer output (default: viz).",
    )

    args = parser.parse_args()

    # Resolve the tri-state visualize flag: default True when transcribing.
    if args.visualize is None:
        args.visualize = bool(args.transcribe)

    audio_path = Path(args.audio_file)
    if not audio_path.exists():
        print(f"Error: File '{audio_path}' not found.", file=sys.stderr)
        sys.exit(1)

    tmp_dir = None
    demucs_input = audio_path

    parent_tmp = Path(args.tmp_dir).expanduser() if args.tmp_dir else None
    if parent_tmp is not None:
        parent_tmp.mkdir(parents=True, exist_ok=True)

    if audio_path.suffix.lower() in NEEDS_TRANSCODE:
        tmp_dir = tempfile.mkdtemp(
            prefix="pipeline_", dir=str(parent_tmp) if parent_tmp else None
        )
        wav = Path(tmp_dir) / f"{audio_path.stem}.wav"
        print(f"Input is {audio_path.suffix}; transcoding to WAV via ffmpeg...")
        try:
            transcode_to_wav(audio_path, wav)
        except subprocess.CalledProcessError as e:
            stderr = e.stderr.decode(errors="replace") if e.stderr else ""
            print(f"ffmpeg failed:\n{stderr}", file=sys.stderr)
            shutil.rmtree(tmp_dir, ignore_errors=True)
            sys.exit(1)
        except RuntimeError as e:
            print(f"Error: {e}", file=sys.stderr)
            shutil.rmtree(tmp_dir, ignore_errors=True)
            sys.exit(1)
        demucs_input = wav

    stem_name = demucs_input.stem
    vocals_path = (
        Path(args.separated_dir) / args.demucs_model / stem_name / "vocals.wav"
    )

    # Figure out step count for nicer progress banners.
    run_pyannote = not args.skip_pyannote
    run_whisperx = args.transcribe
    run_visualize = args.visualize
    total_steps = (
        (0 if args.skip_separation else 1)
        + (1 if run_pyannote else 0)
        + (1 if run_whisperx else 0)
        + (1 if run_visualize else 0)
    )
    step_i = [0]  # mutable counter usable inside banner()

    def banner(title: str) -> None:
        step_i[0] += 1
        print(f"\n=== Step {step_i[0]}/{total_steps}: {title} ===")

    try:
        if args.skip_separation:
            if not vocals_path.exists():
                print(
                    f"Error: --skip-separation set but no vocals stem at "
                    f"{vocals_path}",
                    file=sys.stderr,
                )
                sys.exit(1)
            print(f"Skipping separation, using existing: {vocals_path}")
        else:
            mode = "all 4 stems" if args.keep_all_stems else "vocals only"
            banner(
                f"Separating with Demucs ({args.demucs_model}, {mode}, "
                f"shifts={args.shifts}, overlap={args.overlap})"
            )
            demucs_cmd = [
                sys.executable, str(SCRIPT_DIR / "separate_audio.py"),
                str(demucs_input),
                "-n", args.demucs_model,
                "-o", args.separated_dir,
                "-d", args.device,
                "--shifts", str(args.shifts),
                "--overlap", str(args.overlap),
            ]
            if not args.keep_all_stems:
                demucs_cmd += ["--two-stems", "vocals"]

            try:
                subprocess.run(demucs_cmd, check=True)
            except subprocess.CalledProcessError as e:
                print(
                    f"Demucs separation failed (exit code {e.returncode})",
                    file=sys.stderr,
                )
                sys.exit(1)

            if not vocals_path.exists():
                print(
                    f"Error: Demucs finished but no vocals stem found at "
                    f"{vocals_path}",
                    file=sys.stderr,
                )
                sys.exit(1)

        print(f"\nVocals stem: {vocals_path}")

        # Name diarization outputs after the original track so they don't
        # collide across runs (every Demucs run produces a file literally named
        # "vocals.wav", which would otherwise overwrite the prior RTTM/TXT).
        output_name = audio_path.stem

        rttm_out = Path(args.diarized_dir) / f"{output_name}.rttm"
        txt_out = Path(args.diarized_dir) / f"{output_name}.txt"

        if run_pyannote:
            banner("Diarizing vocals with pyannote.audio")
            diarize_cmd = [
                sys.executable, str(SCRIPT_DIR / "diarize_speakers.py"),
                str(vocals_path),
                "-d", args.device,
                "-o", args.diarized_dir,
                "--output-name", output_name,
            ]
            if args.num_speakers is not None:
                diarize_cmd += ["--num-speakers", str(args.num_speakers)]
            if args.min_speakers is not None:
                diarize_cmd += ["--min-speakers", str(args.min_speakers)]
            if args.max_speakers is not None:
                diarize_cmd += ["--max-speakers", str(args.max_speakers)]
            if args.hf_token:
                diarize_cmd += ["--hf-token", args.hf_token]
            if args.txt:
                diarize_cmd += ["--txt"]
            if args.tmp_dir:
                diarize_cmd += ["--tmp-dir", args.tmp_dir]
            if args.mmap:
                diarize_cmd += ["--mmap"]

            try:
                subprocess.run(diarize_cmd, check=True)
            except subprocess.CalledProcessError as e:
                print(
                    f"Diarization failed (exit code {e.returncode})",
                    file=sys.stderr,
                )
                sys.exit(1)

        transcript_json: Path | None = None
        transcript_srt: Path | None = None
        if run_whisperx:
            banner(f"Transcribing with WhisperX ({args.asr_model})")
            # WhisperX runs ASR on CPU via CTranslate2 (MPS not supported).
            whisper_device = "cpu" if args.device == "mps" else args.device
            asr_cmd = [
                sys.executable, str(SCRIPT_DIR / "transcribe_whisperx.py"),
                str(vocals_path),
                "--model", args.asr_model,
                "--device", whisper_device,
                "--compute-type", args.asr_compute_type,
                "-o", args.diarized_dir,
                "--output-name", output_name,
            ]
            if args.asr_language:
                asr_cmd += ["--language", args.asr_language]
            # The alignment step can use MPS on macOS for a speedup.
            if args.device == "mps":
                asr_cmd += ["--align-device", "mps"]
            if args.num_speakers is not None:
                asr_cmd += ["--num-speakers", str(args.num_speakers)]
            if args.min_speakers is not None:
                asr_cmd += ["--min-speakers", str(args.min_speakers)]
            if args.max_speakers is not None:
                asr_cmd += ["--max-speakers", str(args.max_speakers)]
            if args.hf_token:
                asr_cmd += ["--hf-token", args.hf_token]

            try:
                subprocess.run(asr_cmd, check=True)
            except subprocess.CalledProcessError as e:
                print(
                    f"WhisperX transcription failed (exit code {e.returncode})",
                    file=sys.stderr,
                )
                sys.exit(1)

            transcript_json = (
                Path(args.diarized_dir) / output_name / f"{output_name}.transcript.json"
            )
            transcript_srt = (
                Path(args.diarized_dir) / output_name / f"{output_name}.transcript.srt"
            )

        viewer_html: Path | None = None
        if run_visualize:
            banner("Building HTML waveform viewer")
            if transcript_json is None:
                print(
                    "Warning: --visualize requested but no transcript was "
                    "produced (did you forget --transcribe?). Skipping viewer.",
                    file=sys.stderr,
                )
            else:
                viz_cmd = [
                    sys.executable, str(SCRIPT_DIR / "visualize.py"),
                    "--audio-file", str(vocals_path),
                    "--transcript-json", str(transcript_json),
                    "--output-dir", str(Path(args.viz_dir) / output_name),
                    "--title", output_name,
                ]
                try:
                    subprocess.run(viz_cmd, check=True)
                except subprocess.CalledProcessError as e:
                    print(
                        f"Visualizer failed (exit code {e.returncode})",
                        file=sys.stderr,
                    )
                    sys.exit(1)
                viewer_html = Path(args.viz_dir) / output_name / "viewer.html"

        stems_dir = vocals_path.parent

        print("\n✓ Pipeline complete!")
        print(f"  Stems dir:  {stems_dir}")
        if args.keep_all_stems:
            for stem_name in ("drums", "bass", "other", "vocals"):
                p = stems_dir / f"{stem_name}.wav"
                if p.exists():
                    print(f"    {stem_name:<6}  {p}")
        else:
            for stem_name in ("vocals", "no_vocals"):
                p = stems_dir / f"{stem_name}.wav"
                if p.exists():
                    print(f"    {stem_name:<9}  {p}")
        if run_pyannote:
            print(f"  RTTM:       {rttm_out}")
            if args.txt:
                print(f"  Transcript: {txt_out}")
        if transcript_json is not None:
            print(f"  Transcript JSON: {transcript_json}")
            print(f"  Transcript SRT:  {transcript_srt}")
        if viewer_html is not None:
            print(f"  Viewer:     {viewer_html}")
            print(f"              open {viewer_html}")

    finally:
        if tmp_dir is not None and not args.keep_transcoded:
            shutil.rmtree(tmp_dir, ignore_errors=True)
        elif tmp_dir is not None:
            print(f"\nKept transcoded input at: {tmp_dir}")


if __name__ == "__main__":
    main()
