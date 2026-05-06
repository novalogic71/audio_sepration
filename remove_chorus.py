#!/usr/bin/env python3
"""
Remove Chorus effect from audio using RemFx.
Usage: python remove_chorus.py <audio_file> [-o output.wav]
"""

import argparse
import sys
import os
import subprocess
import tempfile
import shutil
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(
        description="Remove Chorus effect from audio using RemFx"
    )
    parser.add_argument(
        "audio_file",
        type=str,
        help="Path to the audio file with chorus to remove"
    )
    parser.add_argument(
        "-o", "--output",
        type=str,
        default=None,
        help="Output file path (default: <input>_no_chorus.wav)"
    )
    parser.add_argument(
        "--detect",
        action="store_true",
        help="Use detection mode (detects if chorus is present, otherwise uses direct removal)"
    )
    parser.add_argument(
        "--chunk-duration",
        type=float,
        default=0.0,
        help="Process audio in chunks of this many seconds (0 = entire file)"
    )
    
    args = parser.parse_args()
    skip_classifier = not args.detect
    chunk_duration = args.chunk_duration
    if chunk_duration < 0:
        print("Error: chunk duration must be non-negative.", file=sys.stderr)
        sys.exit(1)

    # Check if file exists
    audio_path = Path(args.audio_file)
    if not audio_path.exists():
        print(f"Error: File '{args.audio_file}' not found.", file=sys.stderr)
        sys.exit(1)
    
    # Set default output path
    if args.output is None:
        output_path = audio_path.parent / f"{audio_path.stem}_no_chorus.wav"
    else:
        output_path = Path(args.output)
    
    # Get RemFx directory
    remfx_dir = Path(__file__).parent / "RemFx"
    if not remfx_dir.exists():
        print(f"Error: RemFx directory not found at {remfx_dir}", file=sys.stderr)
        print("Please ensure RemFx is cloned in the project directory.", file=sys.stderr)
        sys.exit(1)
    
    # Check if checkpoints exist
    ckpts_dir = remfx_dir / "ckpts"
    chorus_ckpt = ckpts_dir / "dcunet_chorus_aug.ckpt"
    if not chorus_ckpt.exists():
        print("Error: Chorus removal checkpoint not found.", file=sys.stderr)
        print("Please ensure checkpoints are downloaded.", file=sys.stderr)
        sys.exit(1)

    # Local cache directories (Numba, Matplotlib, fontconfig) to avoid write issues
    cache_root = Path(__file__).parent / ".cache"
    numba_cache_dir = cache_root / "numba"
    mpl_config_dir = cache_root / "matplotlib"
    xdg_cache_dir = cache_root / "xdg_cache"
    fontconfig_cache_dir = xdg_cache_dir / "fontconfig"
    for path in (numba_cache_dir, mpl_config_dir, xdg_cache_dir, fontconfig_cache_dir):
        path.mkdir(parents=True, exist_ok=True)
    remfx_abs_path = str(remfx_dir.absolute())

    def build_env():
        """Prepare environment variables for subprocess execution."""
        env = os.environ.copy()
        env.setdefault("NUMBA_CACHE_DIR", str(numba_cache_dir))
        env.setdefault("MPLCONFIGDIR", str(mpl_config_dir))
        env.setdefault("XDG_CACHE_HOME", str(xdg_cache_dir))

        pythonpath = env.get('PYTHONPATH', '')
        if pythonpath:
            env['PYTHONPATH'] = f"{remfx_abs_path}:{pythonpath}"
        else:
            env['PYTHONPATH'] = remfx_abs_path
        return env
    
    python_cmd = ["conda", "run", "-n", "audio_separator", "python"]
    script_path = remfx_dir / "scripts" / "remfx_detect.py"

    def run_remfx(in_path, out_path):
        """Run RemFx inference on a single file."""
        env = build_env()
        hydra_exp = "remfx_detect" if args.detect else "remfx_chorus_only"
        hydra_args = [
            f"+exp={hydra_exp}",
            f"+audio_input={in_path}",
            f"+output_path={out_path}",
        ]
        if skip_classifier:
            hydra_args += ["classifier=null", "classifier_ckpt=null"]
        cmd = python_cmd + [str(script_path)] + hydra_args
        subprocess.run(cmd, cwd=str(remfx_dir), env=env, check=True)

    try:
        if chunk_duration <= 0:
            if args.detect:
                print("Using detection mode - will detect if Chorus is present...")
            else:
                print("Removing Chorus effect directly (no detection)...")
            print(f"Input: {audio_path}")
            print(f"Output: {output_path}")
            print("Processing...\n")
            run_remfx(str(audio_path.absolute()), str(output_path.absolute()))
            print(f"\n✓ Chorus removed! Output saved to: {output_path}")
        else:
            process_in_chunks(
                audio_path,
                output_path,
                chunk_duration,
                run_remfx,
                args.detect,
            )
    except subprocess.CalledProcessError as e:
        print(f"Error during chorus removal: {e}", file=sys.stderr)
        if chunk_duration > 0 or skip_classifier:
            sys.exit(1)
        print("\nTrying alternative method...", file=sys.stderr)
        try:
            env = build_env()
            cmd = python_cmd + [
                str(script_path),
                f"+exp=remfx_detect",
                f"+audio_input={audio_path.absolute()}",
                f"+output_path={output_path.absolute()}"
            ]
            subprocess.run(cmd, cwd=str(remfx_dir), env=env, check=True)
            print(f"\n✓ Processing complete! Output saved to: {output_path}")
        except Exception as e2:
            print(f"Error: {e2}", file=sys.stderr)
            sys.exit(1)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


def process_in_chunks(audio_path, output_path, chunk_duration, runner, detect_mode):
    """Split audio into chunks, process each chunk, and concatenate the results."""
    print(f"Splitting audio into {chunk_duration:.2f}s segments...")
    temp_dir = Path(tempfile.mkdtemp(prefix="remfx_chunks_"))
    try:
        chunk_pattern = temp_dir / "chunk_%04d.wav"
        split_cmd = [
            "ffmpeg",
            "-hide_banner",
            "-loglevel", "error",
            "-i", str(audio_path),
            "-f", "segment",
            "-segment_time", str(chunk_duration),
            "-c:a", "pcm_s16le",
            str(chunk_pattern),
        ]
        subprocess.run(split_cmd, check=True)
        chunk_files = sorted(temp_dir.glob("chunk_*.wav"))
        if not chunk_files:
            raise RuntimeError("No chunks were created; ensure ffmpeg supports this file format.")
        print(f"Created {len(chunk_files)} chunk(s). Processing each chunk...")
        processed_files = []
        for idx, chunk in enumerate(chunk_files):
            processed = temp_dir / f"{chunk.stem}_processed.wav"
            print(f"  [{idx + 1}/{len(chunk_files)}] Processing {chunk.name}...")
            runner(str(chunk), str(processed))
            processed_files.append(processed)
        concat_list = temp_dir / "concat.txt"
        with concat_list.open("w") as f:
            for processed in processed_files:
                f.write(f"file '{processed}'\n")
        concat_cmd = [
            "ffmpeg",
            "-hide_banner",
            "-loglevel", "error",
            "-f", "concat",
            "-safe", "0",
            "-i", str(concat_list),
            "-c", "copy",
            str(output_path),
        ]
        subprocess.run(concat_cmd, check=True)
        mode_desc = "detection" if detect_mode else "direct removal"
        print(f"\n✓ Chunked {mode_desc} complete! Output saved to: {output_path}")
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
