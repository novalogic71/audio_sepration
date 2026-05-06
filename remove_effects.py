#!/usr/bin/env python3
"""
Wrapper script to remove audio effects using RemFx.
Usage: python remove_effects.py <audio_file> [-o output.wav]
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
        description="Remove audio effects using RemFx"
    )
    parser.add_argument(
        "audio_file",
        type=str,
        help="Path to the audio file with effects to remove"
    )
    parser.add_argument(
        "-o", "--output",
        type=str,
        default=None,
        help="Output file path (default: dry_<input_filename>.wav)"
    )
    parser.add_argument(
        "--chunk-duration",
        type=float,
        default=0.0,
        help="Process audio in chunks of this many seconds (0 = entire file)"
    )
    parser.add_argument(
        "--use-classifier",
        action="store_true",
        help="Use the RemFx classifier instead of forcing all configured effects"
    )
    
    args = parser.parse_args()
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
        output_path = audio_path.parent / f"dry_{audio_path.stem}.wav"
    else:
        output_path = Path(args.output)
    
    # Determine original channel count to preserve stereo output
    target_channels = probe_channel_count(audio_path)
    
    # Get RemFx directory
    remfx_dir = Path(__file__).parent / "RemFx"
    if not remfx_dir.exists():
        print(f"Error: RemFx directory not found at {remfx_dir}", file=sys.stderr)
        print("Please ensure RemFx is cloned in the project directory.", file=sys.stderr)
        sys.exit(1)
    
    # Check if checkpoints exist
    ckpts_dir = remfx_dir / "ckpts"
    if not ckpts_dir.exists() or not list(ckpts_dir.glob("*.ckpt")):
        print("Warning: Checkpoints not found. Downloading...", file=sys.stderr)
        try:
            subprocess.run(
                ["bash", str(remfx_dir / "scripts" / "download_ckpts.sh")],
                cwd=str(remfx_dir),
                check=True
            )
        except subprocess.CalledProcessError:
            print("Error: Failed to download checkpoints.", file=sys.stderr)
            print("Please run: cd RemFx && bash scripts/download_ckpts.sh", file=sys.stderr)
            sys.exit(1)
    
    script_path = remfx_dir / "scripts" / "remfx_detect.py"
    if not script_path.exists():
        print(f"Error: RemFx script not found at {script_path}", file=sys.stderr)
        sys.exit(1)
    
    cache_root = Path(__file__).parent / ".cache"
    numba_cache_dir = cache_root / "numba"
    mpl_config_dir = cache_root / "matplotlib"
    xdg_cache_dir = cache_root / "xdg_cache"
    fontconfig_cache_dir = xdg_cache_dir / "fontconfig"
    for path in (numba_cache_dir, mpl_config_dir, xdg_cache_dir, fontconfig_cache_dir):
        path.mkdir(parents=True, exist_ok=True)
    remfx_abs_path = str(remfx_dir.absolute())
    
    def build_env():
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
    skip_classifier = not args.use_classifier
    
    def run_remfx(input_file, output_file):
        env = build_env()
        cmd = python_cmd + [
            str(script_path),
            f"+exp=remfx_detect",
            f"+audio_input={input_file}",
            f"+output_path={output_file}"
        ]
        if skip_classifier:
            cmd += ["classifier=null", "classifier_ckpt=null"]
        subprocess.run(cmd, cwd=str(remfx_dir), env=env, check=True)
    
    mode_desc = "with classifier" if args.use_classifier else "without classifier"
    try:
        if chunk_duration <= 0:
            print(f"Removing effects from: {audio_path} ({mode_desc})")
            print(f"Output will be saved to: {output_path}")
            print("This may take a while...\n")
            run_remfx(str(audio_path.absolute()), str(output_path.absolute()))
            ensure_channel_count(output_path, target_channels)
            print(f"\n✓ Effects removed! Output saved to: {output_path}")
        else:
            process_in_chunks(
                audio_path,
                output_path,
                chunk_duration,
                run_remfx,
                target_channels,
                mode_desc,
            )
    except subprocess.CalledProcessError as e:
        print(f"Error during effect removal: {e}", file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


def process_in_chunks(audio_path, output_path, chunk_duration, runner, target_channels, mode_desc):
    """Split audio into chunks, process each chunk, and concatenate the results."""
    print(f"Splitting audio into {chunk_duration:.2f}s segments ({mode_desc})...")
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
        ensure_channel_count(output_path, target_channels)
        print(f"\n✓ Chunked processing complete! Output saved to: {output_path}")
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def probe_channel_count(audio_path):
    """Return the number of audio channels in the input file."""
    try:
        result = subprocess.run(
            [
                "ffprobe",
                "-v", "error",
                "-select_streams", "a:0",
                "-show_entries", "stream=channels",
                "-of", "csv=p=0",
                str(audio_path),
            ],
            text=True,
            capture_output=True,
            check=True,
        )
        count = int(result.stdout.strip())
        return max(count, 1)
    except Exception:
        return 1


def ensure_channel_count(audio_path, target_channels):
    """Ensure the output matches the original channel count."""
    if target_channels <= 1:
        return
    current = probe_channel_count(audio_path)
    if current == target_channels:
        return
    tmp_output = audio_path.with_suffix(".tmp.wav")
    try:
        subprocess.run(
            [
                "ffmpeg",
                "-hide_banner",
                "-loglevel", "error",
                "-i", str(audio_path),
                "-ac", str(target_channels),
                str(tmp_output),
            ],
            check=True,
        )
        os.replace(tmp_output, audio_path)
    except Exception:
        if tmp_output.exists():
            tmp_output.unlink(missing_ok=True)
        raise


if __name__ == "__main__":
    main()
