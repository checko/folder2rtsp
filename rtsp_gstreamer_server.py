#!/usr/bin/env python3
"""
RTSP Video Loop Server using GStreamer

Features:
- Endless looping through all videos
- Multiple clients share the same stream
- Seamless video transitions using playbin
"""

import os
import sys
import signal
import glob
from pathlib import Path

import gi
gi.require_version('Gst', '1.0')
gi.require_version('GstRtspServer', '1.0')
from gi.repository import Gst, GstRtspServer, GLib

# Initialize GStreamer
Gst.init(None)


class VideoLoopFactory(GstRtspServer.RTSPMediaFactory):
    """
    Custom RTSP media factory that plays videos in a loop.
    Uses a single shared pipeline for all clients.
    """
    
    def __init__(self, video_files):
        super().__init__()
        self.video_files = video_files
        self.current_index = 0
        self.loop_count = 1
        
        # Make this a shared media - all clients see the same stream
        self.set_shared(True)
        
        print(f"[FACTORY] Initialized with {len(video_files)} videos")
    
    def do_create_element(self, url):
        """Create the streaming pipeline."""
        video_uri = Path(self.video_files[self.current_index]).as_uri()
        print(f"[PLAYING] (Loop {self.loop_count}, Video {self.current_index + 1}/{len(self.video_files)}) {Path(self.video_files[self.current_index]).name}")
        
        # Video-only pipeline: uridecodebin -> videoconvert -> x264enc -> rtph264pay
        # Audio is discarded to avoid encoder compatibility issues
        pipeline_str = f'''
            uridecodebin uri="{video_uri}" name=decoder
            decoder. ! queue ! videoconvert ! videoscale ! videorate 
            ! video/x-raw,width=1920,height=1080,framerate=30/1
            ! x264enc tune=zerolatency speed-preset=ultrafast bitrate=2000 key-int-max=60
            ! rtph264pay name=pay0 pt=96
            decoder. ! queue ! fakesink
        '''
        
        pipeline = Gst.parse_launch(pipeline_str)
        
        # Set up EOS handler to switch to next video
        bus = pipeline.get_bus()
        bus.add_signal_watch()
        bus.connect("message::eos", self._on_eos, pipeline)
        bus.connect("message::error", self._on_error)
        
        return pipeline
    
    def _on_eos(self, bus, message, pipeline):
        """Handle end of stream - switch to next video."""
        self.current_index = (self.current_index + 1) % len(self.video_files)
        
        if self.current_index == 0:
            self.loop_count += 1
            print(f"[INFO] Starting loop {self.loop_count}...")
        
        video_uri = Path(self.video_files[self.current_index]).as_uri()
        print(f"[PLAYING] (Loop {self.loop_count}, Video {self.current_index + 1}/{len(self.video_files)}) {Path(self.video_files[self.current_index]).name}")
        
        # Get the uridecodebin and update its URI
        decoder = pipeline.get_by_name("decoder")
        if decoder:
            pipeline.set_state(Gst.State.READY)
            decoder.set_property("uri", video_uri)
            pipeline.set_state(Gst.State.PLAYING)
    
    def _on_error(self, bus, message):
        """Handle errors."""
        err, debug = message.parse_error()
        print(f"[ERROR] {err}: {debug}")


class RTSPLoopServer:
    """RTSP server that streams videos in a loop."""
    
    def __init__(self, video_dir, host="0.0.0.0", port=8554, path="/stream"):
        self.video_dir = Path(video_dir).resolve()
        self.host = host
        self.port = port
        self.path = path
        self.video_files = []
        self.loop = None
        
    def discover_videos(self):
        """Find all video files."""
        extensions = ['*.mp4', '*.MP4', '*.avi', '*.AVI', '*.mkv', '*.MKV', 
                      '*.mov', '*.MOV', '*.ts', '*.TS', '*.m4v', '*.M4V']
        
        print(f"[INFO] Scanning for videos in: {self.video_dir}")
        
        for ext in extensions:
            self.video_files.extend(self.video_dir.rglob(ext))
        
        # Remove duplicates and sort
        self.video_files = sorted(set(str(f) for f in self.video_files))
        
        if not self.video_files:
            print("[ERROR] No video files found!")
            return False
        
        for i, video in enumerate(self.video_files, 1):
            print(f"  Found: {Path(video).name}")
        
        print(f"[INFO] Found {len(self.video_files)} video file(s)")
        return True
    
    def run(self):
        """Start the RTSP server."""
        if not self.discover_videos():
            sys.exit(1)
        
        # Create server
        server = GstRtspServer.RTSPServer()
        server.set_address(self.host)
        server.set_service(str(self.port))
        
        # Create and attach factory
        factory = VideoLoopFactory(self.video_files)
        
        mounts = server.get_mount_points()
        mounts.add_factory(self.path, factory)
        
        # Attach to main context
        server.attach(None)
        
        # Get actual bound address
        try:
            import socket
            ip = socket.gethostbyname(socket.gethostname())
        except:
            ip = self.host
        
        print()
        print("=" * 50)
        print("  RTSP Endless Video Loop Server (GStreamer)")
        print("=" * 50)
        print()
        print(f"  Stream URL: rtsp://{ip}:{self.port}{self.path}")
        print()
        print("  To connect:")
        print(f"    vlc rtsp://{ip}:{self.port}{self.path}")
        print(f"    ffplay -rtsp_transport tcp rtsp://{ip}:{self.port}{self.path}")
        print()
        print("  Press Ctrl+C to stop.")
        print()
        print("=" * 50)
        print()
        
        # Run main loop
        self.loop = GLib.MainLoop()
        
        def signal_handler(sig, frame):
            print("\n[INFO] Shutting down...")
            self.loop.quit()
        
        signal.signal(signal.SIGINT, signal_handler)
        signal.signal(signal.SIGTERM, signal_handler)
        
        try:
            self.loop.run()
        except:
            pass
        
        print("[INFO] Clean exit.")


if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(description="RTSP Video Loop Server")
    parser.add_argument("--dir", "-d", default=".", help="Video directory")
    parser.add_argument("--port", "-p", type=int, default=8554, help="RTSP port")
    parser.add_argument("--path", default="/stream", help="RTSP path")
    args = parser.parse_args()
    
    server = RTSPLoopServer(args.dir, port=args.port, path=args.path)
    server.run()
