#!/usr/bin/env python3
"""
RTSP Endless Live Stream Server

Uses FFmpeg directly as RTSP server for maximum reliability.
Streams all video files in a loop, supporting multiple clients.

Features:
- Endless looping (never stops)
- Multiple simultaneous clients  
- Dynamic video discovery
- Auto re-scans for new videos on loop

Usage:
    python3 rtsp_video_server.py [OPTIONS]
"""

import os
import sys
import argparse
import subprocess
import signal
from pathlib import Path
from typing import List
import threading
import time
import random
import atexit


class VideoDiscovery:
    """Discovers video files from directories."""
    
    SUPPORTED_EXTENSIONS = {'.mp4', '.MP4', '.avi', '.AVI', '.mkv', '.MKV', '.mov', '.MOV', '.ts', '.TS'}
    
    def __init__(self, root_dir: str, shuffle: bool = False):
        self.root_dir = Path(root_dir).resolve()
        self.shuffle = shuffle
        self.video_files: List[str] = []
        
    def discover(self) -> List[str]:
        """Recursively discover all video files."""
        self.video_files = []
        
        if not self.root_dir.exists():
            raise FileNotFoundError(f"Directory not found: {self.root_dir}")
        
        for ext in self.SUPPORTED_EXTENSIONS:
            self.video_files.extend([str(p.resolve()) for p in self.root_dir.rglob(f"*{ext}")])
        
        self.video_files = sorted(list(set(self.video_files)))
        
        if self.shuffle:
            random.shuffle(self.video_files)
        
        return self.video_files
    
    def get_video_list(self) -> List[str]:
        return self.video_files
    
    def print_playlist(self):
        print(f"\n{'='*60}")
        print(f"Video Playlist ({len(self.video_files)} files):")
        print(f"{'='*60}")
        for i, video in enumerate(self.video_files, 1):
            try:
                rel_path = Path(video).relative_to(self.root_dir)
            except ValueError:
                rel_path = video
            print(f"  {i:3d}. {rel_path}")
        print(f"{'='*60}\n")


class RTSPVideoServer:
    """
    RTSP Video Server using FFmpeg.
    
    FFmpeg handles everything: decoding, encoding, and RTSP serving.
    This is the most reliable approach for endless streaming.
    """
    
    def __init__(self, host: str = "0.0.0.0", port: int = 8554, mount_path: str = "/stream"):
        self.host = host
        self.port = port
        self.mount_path = mount_path.lstrip('/')
        self.playlist_path = "/tmp/rtsp_playlist.txt"
        self.ffmpeg_process = None
        self.video_discovery = None
        self.video_files = []
        self.is_running = False
        self.current_video_index = 0
        
        atexit.register(self.cleanup)
        signal.signal(signal.SIGINT, self._signal_handler)
        signal.signal(signal.SIGTERM, self._signal_handler)
        
    def _signal_handler(self, signum, frame):
        print("\n[SHUTDOWN] Received stop signal...")
        self.stop()
        sys.exit(0)
        
    def cleanup(self):
        """Clean up resources."""
        self.is_running = False
        if self.ffmpeg_process:
            try:
                self.ffmpeg_process.terminate()
                self.ffmpeg_process.wait(timeout=3)
            except:
                try:
                    self.ffmpeg_process.kill()
                except:
                    pass
        
    def setup(self, video_discovery: 'VideoDiscovery'):
        """Set up the server."""
        self.video_discovery = video_discovery
        self.video_files = video_discovery.get_video_list()
        
        if not self.video_files:
            raise ValueError("No video files found")
        
        self._create_playlist()
        
    def _create_playlist(self):
        """Create FFmpeg concat playlist."""
        with open(self.playlist_path, 'w') as f:
            for video in self.video_files:
                f.write(f"file '{video}'\n")
        print(f"[SERVER] Created playlist: {len(self.video_files)} videos")
    
    def _rescan_videos(self):
        """Check for new videos and update playlist."""
        old_count = len(self.video_files)
        old_files = set(self.video_files)
        
        self.video_files = self.video_discovery.discover()
        new_files = set(self.video_files)
        
        added = new_files - old_files
        removed = old_files - new_files
        
        if added or removed:
            print(f"\n[RESCAN] Videos changed: +{len(added)} -{len(removed)}")
            for f in added:
                print(f"         + {Path(f).name}")
            self._create_playlist()
            return True
        return False
    
    def _stream_single_video(self, video_path: str) -> bool:
        """Stream a single video file. Returns True if completed successfully."""
        print(f"\n[PLAYING] ({self.current_video_index + 1}/{len(self.video_files)}): {Path(video_path).name}")
        
        # FFmpeg command for RTSP streaming
        # Using RTSP over TCP for reliability
        rtsp_url = f"rtsp://{self.host}:{self.port}/{self.mount_path}"
        
        cmd = [
            'ffmpeg',
            '-hide_banner',
            '-loglevel', 'error',
            '-re',  # Real-time mode
            '-i', video_path,
            '-c:v', 'libx264',
            '-preset', 'ultrafast',
            '-tune', 'zerolatency',
            '-b:v', '2000k',
            '-maxrate', '2500k',
            '-bufsize', '5000k',
            '-r', '30',
            '-g', '60',
            '-an',  # No audio
            '-f', 'rtsp',
            '-rtsp_transport', 'tcp',
            rtsp_url
        ]
        
        try:
            self.ffmpeg_process = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE
            )
            
            # Wait for process to complete
            while self.is_running:
                retcode = self.ffmpeg_process.poll()
                if retcode is not None:
                    return retcode == 0
                time.sleep(0.5)
            
            return False
            
        except Exception as e:
            print(f"[ERROR] Failed to stream: {e}")
            return False
        finally:
            if self.ffmpeg_process and self.ffmpeg_process.poll() is None:
                self.ffmpeg_process.terminate()
    
    def _stream_concat(self):
        """Stream all videos using concat demuxer with infinite loop."""
        print("[SERVER] Starting endless stream using concat...")
        
        rtsp_url = f"rtsp://{self.host}:{self.port}/{self.mount_path}"
        
        cmd = [
            'ffmpeg',
            '-hide_banner',
            '-loglevel', 'warning',
            '-re',
            '-f', 'concat',
            '-safe', '0',
            '-stream_loop', '-1',  # Infinite loop
            '-i', self.playlist_path,
            '-c:v', 'libx264',
            '-preset', 'ultrafast',
            '-tune', 'zerolatency',
            '-b:v', '2000k',
            '-maxrate', '2500k',
            '-bufsize', '5000k',
            '-r', '30',
            '-g', '60',
            '-an',
            '-f', 'rtsp',
            '-rtsp_transport', 'tcp',
            rtsp_url
        ]
        
        print(f"[FFMPEG] Starting RTSP server at {rtsp_url}")
        
        self.ffmpeg_process = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE
        )
        
        # Monitor process
        while self.is_running:
            retcode = self.ffmpeg_process.poll()
            if retcode is not None:
                if retcode != 0 and self.is_running:
                    stderr = self.ffmpeg_process.stderr.read().decode('utf-8', errors='ignore')
                    print(f"[FFMPEG] Process exited: {retcode}")
                    if stderr:
                        print(f"[FFMPEG] {stderr[-500:]}")
                break
            time.sleep(1)
    
    def stop(self):
        """Stop the server."""
        self.is_running = False
        self.cleanup()
        
    def run(self):
        """Run the RTSP server."""
        url = f"rtsp://{self.host}:{self.port}/{self.mount_path}"
        
        print(f"\n{'='*60}")
        print(f"RTSP Endless Live Stream Server (FFmpeg)")
        print(f"{'='*60}")
        print(f"Stream URL: {url}")
        print(f"{'='*60}")
        print(f"\nTo play:")
        print(f"  vlc {url}")
        print(f"  ffplay -rtsp_transport tcp {url}")
        print(f"\nPress Ctrl+C to stop.\n")
        
        self.is_running = True
        
        # Method 1: Use concat with infinite loop (simpler)
        # self._stream_concat()
        
        # Method 2: Play videos one by one with rescan support
        while self.is_running:
            if self.current_video_index >= len(self.video_files):
                self.current_video_index = 0
                # Rescan for new videos at start of each loop
                self._rescan_videos()
            
            if not self.video_files:
                print("[WARN] No videos available, waiting...")
                time.sleep(5)
                self._rescan_videos()
                continue
            
            video_path = self.video_files[self.current_video_index]
            
            if os.path.exists(video_path):
                self._stream_single_video(video_path)
            else:
                print(f"[WARN] Video not found: {video_path}")
            
            self.current_video_index += 1


def parse_arguments():
    parser = argparse.ArgumentParser(
        description="RTSP Endless Live Stream Server"
    )
    parser.add_argument("--dir", "-d", type=str, default=".",
                        help="Directory to scan for videos")
    parser.add_argument("--host", "-H", type=str, default="0.0.0.0",
                        help="IP address to bind")
    parser.add_argument("--port", "-p", type=int, default=8554,
                        help="Port number")
    parser.add_argument("--path", type=str, default="/stream",
                        help="RTSP mount path")
    parser.add_argument("--shuffle", "-s", action="store_true",
                        help="Shuffle playlist")
    return parser.parse_args()


def main():
    args = parse_arguments()
    
    print(f"\nScanning for videos in: {os.path.abspath(args.dir)}")
    
    discovery = VideoDiscovery(args.dir, shuffle=args.shuffle)
    try:
        videos = discovery.discover()
    except FileNotFoundError as e:
        print(f"Error: {e}")
        sys.exit(1)
    
    if not videos:
        print("Error: No video files found")
        sys.exit(1)
    
    discovery.print_playlist()
    
    server = RTSPVideoServer(
        host=args.host,
        port=args.port,
        mount_path=args.path
    )
    
    server.setup(discovery)
    server.run()


if __name__ == "__main__":
    main()
