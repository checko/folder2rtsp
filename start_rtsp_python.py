#!/usr/bin/env python3
"""
Robust RTSP Endless Loop Server
Architecture: [Video File] -> [Decoder (scale to 1080p)] -> [Pipe] -> [Encoder] -> [RTSP]
This handles videos of mixed formats/resolutions by normalizing everything to raw 1080p before encoding.
"""

import os
import sys
import time
import signal
import subprocess
import glob
from pathlib import Path

# Configuration
RTSP_PORT = 8554
MOUNT_PATH = "stream"
MEDIAMTX_DIR = os.path.expanduser("~/.local/mediamtx")
MEDIAMTX_BIN = os.path.join(MEDIAMTX_DIR, "mediamtx")

# FFmpeg Encoder Command (Persistent)
# Reads raw video from stdin, encodes H.264, pushes to RTSP
ENCODER_CMD = [
    "ffmpeg",
    "-hide_banner", "-loglevel", "warning",
    "-f", "rawvideo",
    "-pixel_format", "yuv420p",
    "-video_size", "1920x1080",
    "-framerate", "30",
    "-i", "-",                  # Read from Stdin
    "-c:v", "libx264",
    "-preset", "veryfast",      # Better quality than ultrafast, still low latency
    "-tune", "zerolatency",
    "-b:v", "6000k",            # Increased from 2000k to 6000k for 1080p
    "-maxrate", "8000k",
    "-bufsize", "12000k",
    "-g", "60",                 # Keyframe every 2 seconds
    "-f", "rtsp",
    "-rtsp_transport", "tcp",
    f"rtsp://localhost:{RTSP_PORT}/{MOUNT_PATH}"
]

def get_video_files(directory):
    extensions = {'.mp4', '.avi', '.mkv', '.mov', '.ts', '.m4v'}
    files = []
    for ext in extensions:
        files.extend(glob.glob(os.path.join(directory, "**", f"*{ext}"), recursive=True))
        files.extend(glob.glob(os.path.join(directory, "**", f"*{ext.upper()}"), recursive=True))
    return sorted(list(set(files)))

def decode_video_to_pipe(video_path, pipe_handle):
    """
    Decodes a single video file to raw 1080p/30fps and writes to the pipe.
    """
    cmd = [
        "ffmpeg",
        "-hide_banner", "-loglevel", "error",
        "-re",                  # Read at native speed (crucial!)
        "-i", video_path,
        "-vf", "scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2,fps=30,format=yuv420p",
        "-f", "rawvideo",
        "-"
    ]
    
    # We write directly to the encoder's stdin
    process = subprocess.Popen(cmd, stdout=pipe_handle, stderr=subprocess.PIPE)
    return process

def main():
    if len(sys.argv) < 2:
        video_dir = "."
    else:
        video_dir = sys.argv[1]
        
    print(f"[INFO] Scanning {video_dir}...")
    videos = get_video_files(video_dir)
    if not videos:
        print("[ERROR] No videos found")
        sys.exit(1)
        
    print(f"[INFO] Found {len(videos)} videos")

    # Start MediaMTX
    print("[INFO] Starting MediaMTX...")
    mediamtx_cfg = f"/tmp/mediamtx_{os.getpid()}.yml"
    # Bind to all interfaces using simple syntax
    with open(mediamtx_cfg, "w") as f:
        f.write(f"logLevel: info\nrtspAddress: :{RTSP_PORT}\nprotocols: [tcp, udp]\npaths:\n  all:\n    source: publisher\n")
    
    mediamtx = subprocess.Popen([MEDIAMTX_BIN, mediamtx_cfg], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    
    # Wait for MediaMTX to actually start listening
    print("[INFO] Waiting for MediaMTX to start...")
    import socket
    retries = 0
    while retries < 20:
        if mediamtx.poll() is not None:
            print(f"[ERROR] MediaMTX process exited early with code {mediamtx.returncode}")
            print("--- MediaMTX Output ---")
            print(mediamtx.stdout.read())
            print("-----------------------")
            sys.exit(1)
            
        try:
            # Check connection
            with socket.create_connection(("127.0.0.1", RTSP_PORT), timeout=1):
                break
        except (ConnectionRefusedError, OSError):
            time.sleep(0.5)
            retries += 1
    else:
        print("[ERROR] MediaMTX failed to start listening (timeout)!")
        mediamtx.terminate()
        print("--- MediaMTX Output ---")
        print(mediamtx.stdout.read())
        print("-----------------------")
        sys.exit(1)
            
    print("[INFO] MediaMTX is ready.")
    
    # Start Encoder (Persistent)
    print("[INFO] Starting Persistent Encoder...")
    # Encoder also needs to connect to 127.0.0.1
    cmd = list(ENCODER_CMD)
    cmd[-1] = f"rtsp://127.0.0.1:{RTSP_PORT}/{MOUNT_PATH}"
    encoder = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    
    loop_count = 1
    idx = 0
    
    try:
        while True:
            # Check if encoder is alive
            if encoder.poll() is not None:
                print("[ERROR] Encoder died! Restarting...")
                encoder = subprocess.Popen(ENCODER_CMD, stdin=subprocess.PIPE)
                
            video = videos[idx]
            print(f"[PLAYING] (Loop {loop_count}) {os.path.basename(video)}")
            
            decoder = decode_video_to_pipe(video, encoder.stdin)
            
            # Wait for decoder to finish
            decoder.wait()
            
            if decoder.returncode != 0:
                print(f"[WARN] Decoder failed for {video}")
                
            idx = (idx + 1) % len(videos)
            if idx == 0:
                loop_count += 1
                
    except KeyboardInterrupt:
        print("\n[INFO] Stopping...")
    finally:
        if encoder: encoder.kill()
        if mediamtx: mediamtx.kill()
        if os.path.exists(mediamtx_cfg): os.remove(mediamtx_cfg)

if __name__ == "__main__":
    main()
