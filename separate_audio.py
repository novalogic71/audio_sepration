#!/usr/bin/env python3
"""
Simple script to separate audio using Demucs.
Usage: python separate_audio.py <audio_file> [options]
"""

import argparse
import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore", category=UserWarning)
warnings.filterwarnings("ignore", category=DeprecationWarning)
warnings.filterwarnings("ignore", category=FutureWarning)


def main():
    parser = argparse.ArgumentParser(
        description="Separate audio file into stems using Demucs"
    )
    parser.add_argument(
        "audio_file",
        type=str,
        help="Path to the audio file to separate"
    )
    parser.add_argument(
        "-n", "--name",
        type=str,
        default="htdemucs",
        choices=["htdemucs", "htdemucs_ft", "mdx", "mdx_extra", "mdx_extra_q"],
        help="Model name (default: htdemucs)"
    )
    parser.add_argument(
        "-o", "--out",
        type=str,
        default="separated",
        help="Output directory (default: separated)"
    )
    parser.add_argument(
        "-d", "--device",
        type=str,
        default="cpu",
        choices=["cpu", "cuda", "mps"],
        help="Device to use (default: cpu, use 'mps' for Apple Silicon)"
    )
    parser.add_argument(
        "--two-stems",
        type=str,
        choices=["vocals", "drums"],
        help="Extract only one stem (vocals or drums)"
    )
    parser.add_argument(
        "--shifts",
        type=int,
        default=1,
        help="Number of shifts for better quality (default: 1, use 5-10 for best quality)"
    )
    parser.add_argument(
        "--overlap",
        type=float,
        default=0.25,
        help="Overlap between splits (default: 0.25, try 0.5 for smoother stems)"
    )

    args = parser.parse_args()
    
    # Check if file exists
    audio_path = Path(args.audio_file)
    if not audio_path.exists():
        print(f"Error: File '{args.audio_file}' not found.", file=sys.stderr)
        sys.exit(1)
    
    # Build command for demucs
    try:
        import subprocess
        
        cmd = [
            sys.executable, "-m", "demucs.separate",
            str(audio_path),
            "--name", args.name,
            "--out", args.out,
            "--device", args.device,
            "--shifts", str(args.shifts),
            "--overlap", str(args.overlap),
        ]

        if args.two_stems:
            cmd.extend(["--two-stems", args.two_stems])
        
        # Run demucs
        print(f"Separating audio using model: {args.name}")
        print(f"Output directory: {args.out}/")
        print("This may take a while...\n")
        
        result = subprocess.run(cmd, check=True)
        
        print(f"\n✓ Separation complete! Output saved to: {args.out}/")
        
    except subprocess.CalledProcessError as e:
        print(f"Error during separation: {e}", file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()

