#!/usr/bin/env python3
"""
Multicast video streaming server

- Recursively discovers every supported video file under a directory.
- Builds an FFmpeg concat playlist (text file) on‑the‑fly.
- Launches a single FFmpeg process that:
    * Reads the concat playlist.
    * Loops forever (‑stream_loop -1).
    * Sends an RTP stream to a multicast address (239.255.0.42:5004).
- Optionally rescans the directory every N seconds to pick up new files
  and restarts FFmpeg when the playlist changes.

Usage:
    python3 multicast_server.py --dir /path/to/videos \
        --maddr 239.255.0.42 --port 5004 --ttl 5 --interval 30
"""

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import List, Set

SUPPORTED_EXT = {
    ".mp4", ".avi", ".mkv", ".mov", ".ts",
    ".MP4", ".AVI", ".MKV", ".MOV", ".TS",
}

PLAYLIST_PATH = "/tmp/mcast_playlist.txt"


def discover_videos(root: Path) -> List[str]:
    """Return a sorted list of absolute video file paths under *root*.
    """
    if not root.is_dir():
        raise FileNotFoundError(f"Directory not found: {root}")

    videos: Set[str] = set()
    for ext in SUPPORTED_EXT:
        for p in root.rglob(f"*{ext}"):
            videos.add(str(p.resolve()))
    return sorted(videos)


def write_playlist(videos: List[str]) -> None:
    """Write FFmpeg concat‑playlist file."""
    with open(PLAYLIST_PATH, "w") as f:
        for v in videos:
            f.write(f"file '{v}'\n")


def launch_ffmpeg(maddr: str, port: int, ttl: int) -> subprocess.Popen:
    """Start FFmpeg that reads the concat playlist, loops forever and multicasts.
    Returns the Popen object.
    """
    ffmpeg_cmd = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel", "error",
        "-re",
        "-stream_loop", "-1",
        "-f", "concat",
        "-safe", "0",
        "-i", PLAYLIST_PATH,
        "-c:v", "libx264",
        "-preset", "ultrafast",
        "-tune", "zerolatency",
        "-b:v", "2000k",
        "-maxrate", "2500k",
        "-bufsize", "5000k",
        "-r", "30",
        "-g", "60",
        "-an",
        "-f", "rtp",
        "-ttl", str(ttl),
        f"rtp://{maddr}:{port}"
    ]

    return subprocess.Popen(
        ffmpeg_cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )


def monitor_and_restart(
    root_dir: Path,
    maddr: str,
    port: int,
    ttl: int,
    rescan_interval: int,
) -> None:
    """Main loop that builds playlist, starts FFmpeg and optionally rescans.
    """
    current_videos = discover_videos(root_dir)
    if not current_videos:
        print("[ERROR] No video files found – exiting.", file=sys.stderr)
        sys.exit(1)

    write_playlist(current_videos)
    ffmpeg = launch_ffmpeg(maddr, port, ttl)
    print(f"[SERVER] Multicast RTP stream started at rtp://{maddr}:{port}")
    print("[SERVER] Press Ctrl+C to stop.")

    try:
        while True:
            if rescan_interval > 0:
                time.sleep(rescan_interval)
                new_videos = discover_videos(root_dir)
                if new_videos != current_videos:
                    print("[INFO] Playlist changed – restarting FFmpeg...")
                    ffmpeg.terminate()
                    try:
                        ffmpeg.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        ffmpeg.kill()
                    write_playlist(new_videos)
                    ffmpeg = launch_ffmpeg(maddr, port, ttl)
                    current_videos = new_videos
                    print("[INFO] Restart complete.")
                else:
                    # also check if ffmpeg died unexpectedly
                    if ffmpeg.poll() is not None:
                        err = ffmpeg.stderr.read()
                        print("[WARN] FFmpeg terminated unexpectedly:")
                        print(err, file=sys.stderr)
                        ffmpeg = launch_ffmpeg(maddr, port, ttl)
                        print("[INFO] FFmpeg relaunched.")
            else:
                # No rescanning – just monitor for crashes
                time.sleep(5)
                if ffmpeg.poll() is not None:
                    err = ffmpeg.stderr.read()
                    print("[WARN] FFmpeg terminated unexpectedly:")
                    print(err, file=sys.stderr)
                    ffmpeg = launch_ffmpeg(maddr, port, ttl)
                    print("[INFO] FFmpeg relaunched.")
    except KeyboardInterrupt:
        print("\n[SERVER] Shutting down…")
    finally:
        ffmpeg.terminate()
        try:
            ffmpeg.wait(timeout=5)
        except subprocess.TimeoutExpired:
            ffmpeg.kill()
        print("[SERVER] Clean exit.")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="UDP multicast video streamer")
    parser.add_argument("--dir", "-d", default=".", help="Root directory to scan for video files")
    parser.add_argument("--maddr", default="239.255.0.42", help="Multicast IPv4 address")
    parser.add_argument("--port", "-p", type=int, default=5004, help="UDP port for RTP stream")
    parser.add_argument("--ttl", type=int, default=5, help="TTL for multicast packets")
    parser.add_argument(
        "--interval", "-i",
        type=int,
        default=30,
        help="Rescan interval in seconds (0 disables rescanning)",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    root = Path(args.dir).resolve()
    monitor_and_restart(
        root_dir=root,
        maddr=args.maddr,
        port=args.port,
        ttl=args.ttl,
        rescan_interval=max(0, args.interval),
    )

if __name__ == "__main__":
    main()
