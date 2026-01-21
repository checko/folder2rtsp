# RTSP Endless Video Loop Server

A robust, self-contained RTSP server that streams all video files in a directory (and its subdirectories) as a single, endless, seamless loop.

## Functions

- **Endless Loop**: Continuously plays all video files in the specified folder.
- **Seamless Transitions**: No black screens, no client disconnections, and no buffering between videos.
- **Robustness**: Handles mixed video resolutions, framerates, and formats by normalizing everything to a consistent 1080p 30fps stream.
- **LAN Accessible**: Binds to `0.0.0.0` so any device on the local network can view the stream.
- **Self-Contained**: Automatically downloads and manages the **MediaMTX** RTSP server binary within the project folder (`./mediamtx/`).

## Requirements

- **Linux** (tested on Ubuntu/Debian)
- **Python 3**
- **FFmpeg** (Must be installed on the system)
  ```bash
  sudo apt update && sudo apt install ffmpeg
  ```

## Usage

1.  **Start the Server**:
    Run the Python script, passing the directory containing your videos (use `.` for current directory):
    ```bash
    ./start_rtsp_python.py .
    ```
    *On the first run, it will automatically download MediaMTX.*

2.  **Connect a Client**:
    Open VLC, ffplay, or any RTSP monitoring software and connect to:
    ```
    rtsp://<SERVER_IP>:8554/stream
    ```
    (Replace `<SERVER_IP>` with the IP address of the machine running the script, e.g., `192.168.1.50`)

## Implementation Details

The solution uses a **"Scale-Everything" Architecture** to ensure maximum stability:

1.  **Supervisor (Python)**: Scans for files and manages the process lifecycle.
2.  **Persistent Encoder (FFmpeg)**: A single background process that runs forever. It accepts **Raw YUV420P** video data via a pipe (`stdin`) and encodes it to a continuous H.264 stream. This ensures the RTSP server never sees a "file close" event, preventing client disconnects.
3.  **Dynamic Decoders (FFmpeg)**: For each video file, the supervisor launches a temporary decoder that:
    -   Decodes the file.
    -   **Scales/Pads** the video to exactly 1920x1080.
    -   **Forces** the framerate to 30fps.
    -   Outputs raw video frames to the Persistent Encoder's pipe.

This architecture completely decouples the source media format from the broadcast stream, making it immune to "weird" video files or timeline discontinuities.

## Development History & Failed Trials

This project evolved through several failed approaches before arriving at the robust final solution:

1.  **Attempt 1: `rtsp_video_server.py` (FFmpeg Direct)**
    -   *Idea*: Use FFmpeg to listen for RTSP connections.
    -   *Failure*: FFmpeg is a client/pusher, not a fully functional RTSP server. It cannot handle multiple clients joining an ongoing stream properly.

2.  **Attempt 2: `rtsp_server.py` (GStreamer)**
    -   *Idea*: Use GStreamer's `gst-rtsp-server` library.
    -   *Failure*: Managing seamless switching of video sources within a single GStreamer pipeline proved complex, leading to pipeline errors and client disconnects upon End-Of-Stream (EOS).

3.  **Attempt 3: `multicast_server.py` (UDP Multicast)**
    -   *Idea*: Use RTP Multicast.
    -   *Failure*: This is not RTSP. It requires specific network switches and SDP file distribution, making it hard to use for standard clients like VLC.

4.  **Attempt 4: `start_rtsp_server.sh` (Bash + FFmpeg Concat Demuxer)**
    -   *Idea*: Use `ffmpeg -f concat` to read a playlist of files.
    -   *Failure*: FFmpeg's concat demuxer is fragile. If videos have slightly different headers, resolutions, or timestamps, FFmpeg creates glitches that cause VLC to disconnect. Also, looping "infinite" playlists caused memory/sync issues.

5.  **Final Solution: `start_rtsp_python.py` (Python Supervisor)**
    -   *Success*: By decoding to raw video first, we eliminated all container and codec compatibility issues. The stream is mathematically perfect 1080p raw data entering the encoder, guaranteeing a stable broadcast.

## License

MIT License

Copyright (c) 2026

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
