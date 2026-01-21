#!/bin/bash
#
# RTSP Endless Video Loop Streaming Server (Decoupled Architecture)
# 
# Architecture:
#   [Playlist] -> [FFmpeg Decoder] -> [Raw Video Pipe] -> [FFmpeg Encoder] -> [MediaMTX] -> [Clients]
#
# This completely isolates the RTSP stream from file container/timestamp issues.
# Clients see a single, perfectly continuous H.264 stream.
#

set -e

# Configuration
VIDEO_DIR="${1:-.}"
RTSP_PORT="${2:-8554}"
MOUNT_PATH="stream"
MEDIAMTX_DIR="$HOME/.local/mediamtx"
MEDIAMTX_BIN="$MEDIAMTX_DIR/mediamtx"
MEDIAMTX_VERSION="v1.9.3"
CONFIG_FILE="/tmp/mediamtx_$$.yml"
PLAYLIST_FILE="/tmp/rtsp_playlist_$$.txt"

# Process tracking
MEDIAMTX_PID=""
DECODER_PID=""
ENCODER_PID=""
IS_RUNNING=true

# Colors
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
NC='\033[0m'

log_info() { echo -e "${GREEN}[INFO]${NC} $1"; }
log_warn() { echo -e "${YELLOW}[WARN]${NC} $1"; }
log_error() { echo -e "${RED}[ERROR]${NC} $1"; }

cleanup() {
    IS_RUNNING=false
    echo ""
    log_info "Shutting down..."
    # Kill process group
    pkill -P $$ 2>/dev/null || true
    rm -f "$CONFIG_FILE" "$PLAYLIST_FILE"
    log_info "Clean exit."
    exit 0
}

trap cleanup SIGINT SIGTERM EXIT

check_dependencies() {
    command -v ffmpeg &>/dev/null || { log_error "FFmpeg not installed"; exit 1; }
}

ensure_mediamtx() {
    if [ -x "$MEDIAMTX_BIN" ]; then
        log_info "MediaMTX found"
        return 0
    fi
    mkdir -p "$MEDIAMTX_DIR"
    ARCH=$(uname -m)
    [ "$ARCH" = "x86_64" ] && ARCH_NAME="linux_amd64" || ARCH_NAME="linux_arm64v8"
    wget -qO- "https://github.com/bluenviron/mediamtx/releases/download/${MEDIAMTX_VERSION}/mediamtx_${MEDIAMTX_VERSION}_${ARCH_NAME}.tar.gz" | tar -xz -C "$MEDIAMTX_DIR"
    chmod +x "$MEDIAMTX_BIN"
    log_info "MediaMTX installed"
}

discover_and_create_playlist() {
    local dir="$1"
    VIDEO_FILES=()
    
    log_info "Scanning videos in: $(realpath "$dir")"
    while IFS= read -r file; do
        [ -f "$file" ] && VIDEO_FILES+=("$file") && echo "  Found: $(basename "$file")"
    done < <(find "$(realpath "$dir")" -type f \( -iname "*.mp4" -o -iname "*.avi" -o -iname "*.mkv" -o -iname "*.mov" \) 2>/dev/null | sort)
    
    [ ${#VIDEO_FILES[@]} -eq 0 ] && log_error "No videos found" && exit 1
    
    log_info "Creating interleaved mega-playlist..."
    > "$PLAYLIST_FILE"
    for ((i=0; i<10000; i++)); do
        for video in "${VIDEO_FILES[@]}"; do
            echo "file '$video'" >> "$PLAYLIST_FILE"
        done
    done
    log_info "Playlist created (${#VIDEO_FILES[@]} videos x 10000 loops)"
}

start_mediamtx() {
    log_info "Starting MediaMTX on port $RTSP_PORT..."
    cat > "$CONFIG_FILE" << EOF
logLevel: warn
rtspAddress: :$RTSP_PORT
protocols: [tcp, udp]
paths:
  all:
    source: publisher
EOF
    "$MEDIAMTX_BIN" "$CONFIG_FILE" > /dev/null 2>&1 &
    MEDIAMTX_PID=$!
    sleep 2
}

start_streaming() {
    local rtsp_url="rtsp://localhost:$RTSP_PORT/$MOUNT_PATH"
    log_info "Starting Double-FFmpeg Streamer..."
    
    # PIPELINE:
    # 1. Decoder: Reads playlist -> Decodes to Raw YUV420P -> Stdout
    # 2. Encoder: Reads Stdin -> Encodes H.264 -> Pushes RTSP
    
    (
        ffmpeg \
            -hide_banner -loglevel error \
            -re \
            -f concat -safe 0 -i "$PLAYLIST_FILE" \
            -vf "fps=30,scale=1920:1080,format=yuv420p" \
            -f rawvideo - \
        | \
        ffmpeg \
            -hide_banner -loglevel warning \
            -f rawvideo -pixel_format yuv420p -video_size 1920x1080 -framerate 30 -i - \
            -c:v libx264 -preset ultrafast -tune zerolatency \
            -b:v 2000k -maxrate 2500k -bufsize 5000k -g 60 \
            -f rtsp -rtsp_transport tcp "$rtsp_url"
    ) &
    
    PIPELINE_PID=$!
    log_info "Stream pipeline started (PID: $PIPELINE_PID)"
}

monitor() {
    while $IS_RUNNING; do
        if ! kill -0 "$MEDIAMTX_PID" 2>/dev/null; then
            log_error "MediaMTX died, restarting..."
            start_mediamtx
        fi
        sleep 5
    done
}

main() {
    check_dependencies
    ensure_mediamtx
    discover_and_create_playlist "$VIDEO_DIR"
    start_mediamtx
    start_streaming
    
    echo ""
    echo -e "${CYAN}Server Running!${NC}"
    echo -e "Stream: ${GREEN}rtsp://$(hostname -I | awk '{print $1}'):$RTSP_PORT/$MOUNT_PATH${NC}"
    echo "Press Ctrl+C to stop."
    
    monitor
}

main
