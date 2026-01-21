#!/bin/bash
#
# RTSP Endless Video Loop Streaming Server
# 
# Uses single FFmpeg with timestamp correction for seamless transitions.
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
FFMPEG_PID=""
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
    [ -n "$FFMPEG_PID" ] && kill "$FFMPEG_PID" 2>/dev/null || true
    [ -n "$MEDIAMTX_PID" ] && kill "$MEDIAMTX_PID" 2>/dev/null || true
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
    
    log_info "Downloading MediaMTX $MEDIAMTX_VERSION..."
    mkdir -p "$MEDIAMTX_DIR"
    
    ARCH=$(uname -m)
    case "$ARCH" in
        x86_64)  ARCH_NAME="linux_amd64" ;;
        aarch64) ARCH_NAME="linux_arm64v8" ;;
        armv7l)  ARCH_NAME="linux_armv7" ;;
        *) log_error "Unsupported architecture: $ARCH"; exit 1 ;;
    esac
    
    wget -q --show-progress -O "/tmp/mediamtx.tar.gz" \
        "https://github.com/bluenviron/mediamtx/releases/download/${MEDIAMTX_VERSION}/mediamtx_${MEDIAMTX_VERSION}_${ARCH_NAME}.tar.gz"
    tar -xzf "/tmp/mediamtx.tar.gz" -C "$MEDIAMTX_DIR"
    rm -f "/tmp/mediamtx.tar.gz"
    chmod +x "$MEDIAMTX_BIN"
    
    log_info "MediaMTX installed"
}

discover_and_create_playlist() {
    local dir="$1"
    VIDEO_FILES=()
    
    log_info "Scanning for videos in: $(realpath "$dir")"
    
    # First collect all videos into an array
    while IFS= read -r file; do
        if [ -f "$file" ]; then
            VIDEO_FILES+=("$file")
            echo "  Found: $(basename "$file")"
        fi
    done < <(find "$(realpath "$dir")" -type f \( \
        -iname "*.mp4" -o -iname "*.avi" -o -iname "*.mkv" -o \
        -iname "*.mov" -o -iname "*.ts" -o -iname "*.m4v" \
    \) 2>/dev/null | sort)
    
    [ ${#VIDEO_FILES[@]} -eq 0 ] && log_error "No video files found" && exit 1
    
    log_info "Found ${#VIDEO_FILES[@]} video file(s)"
    log_info "Creating interleaved mega-playlist..."
    > "$PLAYLIST_FILE"
    
    # Add the full sequence of videos 10000 times
    for ((i=0; i<10000; i++)); do
        for video in "${VIDEO_FILES[@]}"; do
            echo "file '$video'" >> "$PLAYLIST_FILE"
        done
    done
    
    log_info "Mega-playlist created with $((${#VIDEO_FILES[@]} * 10000)) entries"
}

start_mediamtx() {
    log_info "Starting MediaMTX RTSP server on port $RTSP_PORT..."
    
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
    
    kill -0 "$MEDIAMTX_PID" 2>/dev/null || { log_error "MediaMTX failed"; exit 1; }
    log_info "MediaMTX started (PID: $MEDIAMTX_PID)"
}

start_ffmpeg() {
    local rtsp_url="rtsp://localhost:$RTSP_PORT/$MOUNT_PATH"
    
    log_info "Starting FFmpeg streamer..."
    
    # Use -fflags +genpts+igndts to regenerate timestamps
    # Use -vsync cfr for constant frame rate output
    # Use -async 1 for audio sync
    ffmpeg \
        -hide_banner \
        -loglevel warning \
        -re \
        -fflags +genpts+igndts \
        -f concat \
        -safe 0 \
        -i "$PLAYLIST_FILE" \
        -vf "fps=30,format=yuv420p" \
        -c:v libx264 \
        -preset ultrafast \
        -tune zerolatency \
        -b:v 2000k \
        -maxrate 2500k \
        -bufsize 5000k \
        -g 60 \
        -vsync cfr \
        -c:a aac \
        -b:a 128k \
        -async 1 \
        -f rtsp \
        -rtsp_transport tcp \
        "$rtsp_url" 2>&1 &
    
    FFMPEG_PID=$!
    sleep 2
    
    kill -0 "$FFMPEG_PID" 2>/dev/null || { log_error "FFmpeg failed"; return 1; }
    log_info "FFmpeg started (PID: $FFMPEG_PID)"
}

print_info() {
    local ip
    ip=$(hostname -I 2>/dev/null | awk '{print $1}')
    [ -z "$ip" ] && ip="localhost"
    
    echo ""
    echo -e "${CYAN}============================================${NC}"
    echo -e "${CYAN}  RTSP Endless Video Loop Server${NC}"
    echo -e "${CYAN}============================================${NC}"
    echo ""
    echo -e "  ${GREEN}Stream URL:${NC} rtsp://$ip:$RTSP_PORT/$MOUNT_PATH"
    echo ""
    echo -e "  ${YELLOW}To connect:${NC}"
    echo "    vlc rtsp://$ip:$RTSP_PORT/$MOUNT_PATH"
    echo "    ffplay -rtsp_transport tcp rtsp://$ip:$RTSP_PORT/$MOUNT_PATH"
    echo ""
    echo "  Press Ctrl+C to stop."
    echo ""
    echo -e "${CYAN}============================================${NC}"
    echo ""
}

monitor_loop() {
    local restart_count=0
    
    while $IS_RUNNING; do
        # Check MediaMTX
        if ! kill -0 "$MEDIAMTX_PID" 2>/dev/null; then
            log_warn "MediaMTX died, restarting..."
            start_mediamtx
        fi
        
        # Check FFmpeg
        if ! kill -0 "$FFMPEG_PID" 2>/dev/null; then
            restart_count=$((restart_count + 1))
            log_warn "FFmpeg stopped, restarting (count: $restart_count)..."
            start_ffmpeg || sleep 5
        fi
        
        sleep 5
    done
}

main() {
    echo ""
    log_info "RTSP Endless Video Loop Server"
    echo ""
    
    check_dependencies
    ensure_mediamtx
    discover_and_create_playlist "$VIDEO_DIR"
    start_mediamtx
    start_ffmpeg || exit 1
    print_info
    
    log_info "Server is running. Press Ctrl+C to stop."
    monitor_loop
}

main
