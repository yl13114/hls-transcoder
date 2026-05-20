#!/bin/bash
# HLS 转码播放器 启动脚本
# 用法: ./start.sh [端口号，默认8888]

PORT=${1:-8888}
DIR="$(cd "$(dirname "$0")" && pwd)"

echo "正在启动 HLS 转码播放器..."

# 杀掉旧进程（.pid 记录）
if [ -f "$DIR/.pid" ]; then
    OLD_PID=$(cat "$DIR/.pid" 2>/dev/null)
    if [ -n "$OLD_PID" ] && kill -0 "$OLD_PID" 2>/dev/null; then
        echo "停止旧服务 (PID: $OLD_PID)..."
        kill "$OLD_PID" 2>/dev/null
        sleep 1
    fi
fi

# 释放被占用的端口
for p in $(lsof -tiTCP:"$PORT" -sTCP:LISTEN 2>/dev/null); do
    echo "占用端口 ${PORT} 的进程 PID $p ，正在停止..."
    kill "$p" 2>/dev/null
done
sleep 1

# 确保 ffmpeg 可用
if ! command -v ffmpeg &>/dev/null && [ ! -f /tmp/ffmpeg_extracted/ffmpeg ]; then
    echo "ffmpeg 未安装，正在下载..."
    curl -L -o /tmp/ffmpeg.zip "https://evermeet.cx/ffmpeg/getrelease/ffmpeg/zip" 2>/dev/null
    unzip -o /tmp/ffmpeg.zip -d /tmp/ffmpeg_extracted/ 2>/dev/null
    echo "ffmpeg 下载完成"
fi

# 启动服务
cd "$DIR"
python3 server.py "$PORT" >> "$DIR/server.log" 2>&1 &
echo $! > "$DIR/.pid"

sleep 2
echo ""
echo "============================================"
echo "  HLS 转码播放器 已启动"
echo "  打开浏览器访问: http://127.0.0.1:$PORT"
echo "  运行日志: $DIR/server.log"
echo "  停止服务: kill \$(cat $DIR/.pid)"
echo "============================================"
