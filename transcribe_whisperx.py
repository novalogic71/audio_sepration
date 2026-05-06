#!/usr/bin/env python3
"""
WhisperX transcription with word-level alignment and speaker diarization.

Runs three phases in a single process:
  1. Faster-Whisper ASR (segment-level transcript).
  2. wav2vec2 forced alignment (word-level timestamps).
  3. pyannote speaker diarization + per-word speaker assignment.

Emits a canonical `transcript.json` (consumed by visualize.py), plus SRT,
RTTM, and a flat TXT for convenience.

Usage:
    python transcribe_whisperx.py <audio_file> [options]

Authentication (only needed for the diarization phase):
    Same gated pyannote models as diarize_speakers.py. Provide a token via
    --hf-token, the HF_TOKEN env var, or `huggingface-cli login`.
"""

import argparse
import json
import os
import sys
import warnings
from pathlib import Path


warnings.filterwarnings("ignore", category=UserWarning)
warnings.filterwarnings("ignore", category=DeprecationWarning)
warnings.filterwarnings("ignore", category=FutureWarning)


def _format_srt_timestamp(seconds: float) -> str:
    if seconds < 0:
        seconds = 0.0
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    millis = int(round((seconds - int(seconds)) * 1000))
    if millis == 1000:
        millis = 0
        secs += 1
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def _format_hhmmss(seconds: float) -> str:
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = seconds % 60
    return f"{hours:02d}:{minutes:02d}:{secs:06.3f}"


def _normalise_segments(result: dict) -> list[dict]:
    """Reduce whisperx output to a minimal, stable JSON schema.

    Shape per segment:
        {"start": float, "end": float, "speaker": str|None,
         "text": str,
         "words": [{"start": float|None, "end": float|None,
                    "word": str, "speaker": str|None}, ...]}
    """
    segments = []
    for seg in result.get("segments", []):
        text = (seg.get("text") or "").strip()
        words_out: list[dict] = []
        for w in seg.get("words", []) or []:
            words_out.append({
                "start": w.get("start"),
                "end": w.get("end"),
                "word": w.get("word", ""),
                "speaker": w.get("speaker"),
            })
        # Segment-level speaker: explicit if provided, else majority vote over words.
        speaker = seg.get("speaker")
        if speaker is None and words_out:
            counts: dict[str, float] = {}
            for w in words_out:
                spk = w.get("speaker")
                if spk is None:
                    continue
                dur = (w.get("end") or 0.0) - (w.get("start") or 0.0)
                counts[spk] = counts.get(spk, 0.0) + max(dur, 0.0)
            if counts:
                speaker = max(counts.items(), key=lambda kv: kv[1])[0]
        segments.append({
            "start": float(seg.get("start", 0.0)),
            "end": float(seg.get("end", 0.0)),
            "speaker": speaker,
            "text": text,
            "words": words_out,
        })
    return segments


def _write_json(segments: list[dict], language: str | None, audio_name: str, path: Path) -> None:
    payload = {
        "audio": audio_name,
        "language": language,
        "segments": segments,
    }
    with open(path, "w") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)


def _write_srt(segments: list[dict], path: Path) -> None:
    with open(path, "w") as f:
        for i, seg in enumerate(segments, 1):
            start = _format_srt_timestamp(seg["start"])
            end = _format_srt_timestamp(seg["end"])
            prefix = f"[{seg['speaker']}] " if seg.get("speaker") else ""
            text = (prefix + seg["text"]).strip()
            f.write(f"{i}\n{start} --> {end}\n{text}\n\n")


def _write_rttm(segments: list[dict], path: Path, file_id: str) -> None:
    # RTTM: one line per speaker turn. We merge consecutive same-speaker segments.
    with open(path, "w") as f:
        cur_spk: str | None = None
        cur_start: float = 0.0
        cur_end: float = 0.0
        for seg in segments:
            spk = seg.get("speaker") or "UNK"
            if spk == cur_spk:
                cur_end = seg["end"]
                continue
            if cur_spk is not None:
                dur = max(cur_end - cur_start, 0.0)
                f.write(
                    f"SPEAKER {file_id} 1 {cur_start:.3f} {dur:.3f} "
                    f"<NA> <NA> {cur_spk} <NA> <NA>\n"
                )
            cur_spk = spk
            cur_start = seg["start"]
            cur_end = seg["end"]
        if cur_spk is not None:
            dur = max(cur_end - cur_start, 0.0)
            f.write(
                f"SPEAKER {file_id} 1 {cur_start:.3f} {dur:.3f} "
                f"<NA> <NA> {cur_spk} <NA> <NA>\n"
            )


def _write_txt(segments: list[dict], path: Path) -> None:
    with open(path, "w") as f:
        for seg in segments:
            start = _format_hhmmss(seg["start"])
            end = _format_hhmmss(seg["end"])
            spk = seg.get("speaker") or "UNK"
            text = seg.get("text", "").strip()
            f.write(f"{start} --> {end}  {spk}: {text}\n")


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Transcribe an audio file with WhisperX: ASR, word-level forced "
            "alignment, and pyannote speaker diarization in a single pass."
        )
    )
    parser.add_argument("audio_file", type=str, help="Path to the audio file to transcribe")
    parser.add_argument(
        "--model", default="small.en",
        help="Whisper model name or HF repo (default: small.en). "
             "Try 'medium.en' or 'large-v3' for higher accuracy.",
    )
    parser.add_argument(
        "--language", default=None,
        help="Force a language code (e.g. 'en'). Default: auto-detect.",
    )
    parser.add_argument(
        "--device", default="cpu", choices=["cpu", "cuda"],
        help="Device for Whisper/CTranslate2 (default: cpu; note: CTranslate2 "
             "does not support MPS on macOS, so 'cpu' is the right choice there).",
    )
    parser.add_argument(
        "--compute-type", default="int8",
        choices=["int8", "int8_float16", "int8_float32", "float16", "float32"],
        help="CTranslate2 compute type (default: int8 — best CPU perf/RAM).",
    )
    parser.add_argument(
        "--batch-size", type=int, default=16,
        help="Whisper VAD batch size (default: 16; lower this if you hit OOM).",
    )
    parser.add_argument(
        "--align-device", default=None, choices=["cpu", "cuda", "mps"],
        help="Device for the wav2vec2 alignment step. Default: same as --device; "
             "on macOS you can try 'mps' for a speedup.",
    )
    parser.add_argument(
        "--no-diarize", action="store_true",
        help="Skip the diarization phase (speakers will be None).",
    )
    parser.add_argument(
        "--num-speakers", type=int, default=None, help="Exact number of speakers."
    )
    parser.add_argument("--min-speakers", type=int, default=None)
    parser.add_argument("--max-speakers", type=int, default=None)
    parser.add_argument(
        "--diarize-model", default="pyannote/speaker-diarization-3.1",
        help="Pyannote diarization pipeline (default: pyannote/speaker-diarization-3.1)",
    )
    parser.add_argument(
        "--hf-token", default=None,
        help="Hugging Face token for pyannote (falls back to HF_TOKEN env var).",
    )
    parser.add_argument(
        "-o", "--out", default="diarized",
        help="Base output directory (default: diarized).",
    )
    parser.add_argument(
        "--output-name", default=None,
        help="Base name for outputs (default: input filename without extension).",
    )
    parser.add_argument(
        "--no-sub-dir", action="store_true",
        help="Write artifacts directly into --out instead of --out/<name>/.",
    )

    args = parser.parse_args()

    audio_path = Path(args.audio_file)
    if not audio_path.exists():
        print(f"Error: File '{audio_path}' not found.", file=sys.stderr)
        sys.exit(1)

    hf_token = (
        args.hf_token
        or os.environ.get("HF_TOKEN")
        or os.environ.get("HUGGINGFACE_TOKEN")
        or os.environ.get("HUGGING_FACE_HUB_TOKEN")
    )
    if not args.no_diarize and not hf_token:
        print(
            "Warning: no Hugging Face token found. Diarization will likely fail "
            "on gated models. Provide --hf-token, HF_TOKEN, or run "
            "`huggingface-cli login`. Use --no-diarize to skip.",
            file=sys.stderr,
        )

    try:
        import whisperx
    except ModuleNotFoundError as e:
        missing = e.name or ""
        if missing in {"whisperx", "faster_whisper", "ctranslate2"}:
            print(
                f"Error: '{missing}' is not installed. Activate the "
                "'audio_separator' conda env and run "
                "`pip install whisperx`.",
                file=sys.stderr,
            )
        else:
            print(
                f"Error: whisperx failed to import because transitive "
                f"dependency '{missing}' is missing. Try:\n"
                f"    conda run -n audio_separator pip install {missing}",
                file=sys.stderr,
            )
        sys.exit(1)

    stem = args.output_name if args.output_name else audio_path.stem
    out_root = Path(args.out)
    out_dir = out_root if args.no_sub_dir else out_root / stem
    out_dir.mkdir(parents=True, exist_ok=True)

    # Step 1: ASR
    print(f"Loading Whisper model: {args.model} ({args.device}/{args.compute_type})")
    asr_model = whisperx.load_model(
        args.model,
        device=args.device,
        compute_type=args.compute_type,
        language=args.language,
    )

    print(f"Loading audio: {audio_path}")
    audio = whisperx.load_audio(str(audio_path))
    duration = len(audio) / 16000.0
    print(f"Audio ready: {duration:.1f}s @ 16 kHz mono")

    print("Running ASR...")
    asr_result = asr_model.transcribe(audio, batch_size=args.batch_size)
    detected_language = asr_result.get("language", args.language)
    print(f"ASR language: {detected_language}")

    # Free ASR model before loading alignment model (macOS RAM courtesy).
    del asr_model
    try:
        import gc
        gc.collect()
    except Exception:
        pass

    # Step 2: Word-level alignment
    align_device = args.align_device or (args.device if args.device != "cuda" else "cuda")
    align_result = asr_result
    try:
        print(f"Loading alignment model for '{detected_language}' on {align_device}...")
        align_model, align_meta = whisperx.load_align_model(
            language_code=detected_language, device=align_device
        )
        print("Aligning word-level timestamps...")
        align_result = whisperx.align(
            asr_result["segments"],
            align_model,
            align_meta,
            audio,
            align_device,
            return_char_alignments=False,
        )
        del align_model
    except Exception as e:
        print(
            f"Warning: word-level alignment failed ({type(e).__name__}: {e}). "
            "Continuing with segment-level timestamps.",
            file=sys.stderr,
        )

    # Step 3: Diarization + per-word speaker assignment
    if not args.no_diarize:
        try:
            from whisperx.diarize import DiarizationPipeline, assign_word_speakers
        except ImportError as e:
            print(f"Error importing whisperx diarization: {e}", file=sys.stderr)
            sys.exit(1)
        print(f"Loading diarization pipeline: {args.diarize_model}")
        try:
            diarize_pipe = DiarizationPipeline(
                model_name=args.diarize_model,
                token=hf_token,
                device=args.device if args.device != "cuda" else "cuda",
            )
            diarize_kwargs = {}
            if args.num_speakers is not None:
                diarize_kwargs["num_speakers"] = args.num_speakers
            if args.min_speakers is not None:
                diarize_kwargs["min_speakers"] = args.min_speakers
            if args.max_speakers is not None:
                diarize_kwargs["max_speakers"] = args.max_speakers
            print("Running speaker diarization...")
            diarize_df = diarize_pipe(audio, **diarize_kwargs)
            align_result = assign_word_speakers(diarize_df, align_result)
        except Exception as e:
            print(
                f"Warning: diarization failed ({type(e).__name__}: {e}). "
                "Continuing without speaker labels.",
                file=sys.stderr,
            )

    # Normalise and write outputs.
    segments = _normalise_segments(align_result)
    json_path = out_dir / f"{stem}.transcript.json"
    srt_path = out_dir / f"{stem}.transcript.srt"
    rttm_path = out_dir / f"{stem}.transcript.rttm"
    txt_path = out_dir / f"{stem}.transcript.txt"

    _write_json(segments, detected_language, audio_path.name, json_path)
    _write_srt(segments, srt_path)
    _write_rttm(segments, rttm_path, file_id=stem)
    _write_txt(segments, txt_path)

    speakers = sorted({s.get("speaker") for s in segments if s.get("speaker")})
    print(
        f"\nDone. {len(segments)} segment(s), "
        f"{len(speakers)} speaker(s){': ' + ', '.join(speakers) if speakers else ''}"
    )
    print(f"  JSON: {json_path}")
    print(f"  SRT:  {srt_path}")
    print(f"  RTTM: {rttm_path}")
    print(f"  TXT:  {txt_path}")


if __name__ == "__main__":
    main()
