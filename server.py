#!/usr/bin/env python3
"""
HLS 实时转码播放服务
功能：输入 H.265 HLS 流地址 -> 自动转码为 H.264 -> 浏览器播放
"""

import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
import urllib.parse
from pathlib import Path

WORK_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(WORK_DIR, "static")
STREAMS_DIR = os.path.join(WORK_DIR, "streams")
FFMPEG = shutil.which("ffmpeg") or "/tmp/ffmpeg_extracted/ffmpeg"

streams = {}
streams_lock = threading.Lock()


def stream_relay(stream_id, source_url, output_dir):
    """后台线程：持续拉取源流 TS 分片 -> ffmpeg 转码 -> 更新 m3u8"""
    os.makedirs(output_dir, exist_ok=True)
    seg_count = 0
    last_seg = ""
    streams[stream_id]["status"] = "connecting"
    streams[stream_id]["started_at"] = time.time()

    write_empty_m3u8(output_dir)
    print(f"[{stream_id}] 开始连接: {source_url}")

    while streams.get(stream_id, {}).get("running", False):
        try:
            result = subprocess.run(
                ["curl", "-s", "--connect-timeout", "10", "--max-time", "15", source_url],
                capture_output=True, text=True, timeout=20
            )
            if result.returncode != 0 or not result.stdout.strip():
                time.sleep(2)
                continue

            segments = [line.strip() for line in result.stdout.split("\n")
                        if line.strip().endswith(".ts")]

            if not segments:
                time.sleep(2)
                continue

            if streams[stream_id]["status"] == "connecting":
                streams[stream_id]["status"] = "streaming"
                print(f"[{stream_id}] 已连接, 当前 {len(segments)} 个分片")

            latest = segments[-1]
            if latest == last_seg:
                time.sleep(1)
                continue

            if not last_seg:
                new_ones = segments[-2:] if len(segments) >= 2 else segments
            else:
                new_ones = []
                found = False
                for s in segments:
                    if found:
                        new_ones.append(s)
                    if s == last_seg:
                        found = True
                if not new_ones:
                    new_ones = segments[-2:] if len(segments) >= 2 else segments

            parsed = urllib.parse.urlparse(source_url)
            base_path = os.path.dirname(parsed.path)
            base_url = f"{parsed.scheme}://{parsed.netloc}{base_path}"

            for seg in new_ones:
                if seg == last_seg:
                    continue
                seg_count += 1
                ts_url = f"{base_url}/{seg}"

                tmp_file = os.path.join(output_dir, f"_tmp_{seg_count}.ts")
                subprocess.run(
                    ["curl", "-s", "--connect-timeout", "5", "--max-time", "10",
                     ts_url, "-o", tmp_file],
                    timeout=15
                )

                if not os.path.exists(tmp_file) or os.path.getsize(tmp_file) < 1000:
                    print(f"[{stream_id}] 下载失败: {seg}")
                    continue

                out_file = os.path.join(output_dir, f"seg_{seg_count:05d}.ts")
                rc = subprocess.run(
                    [FFMPEG, "-y", "-loglevel", "error",
                     "-fflags", "+genpts+discardcorrupt",
                     "-analyzeduration", "10000000", "-probesize", "10000000",
                     "-i", tmp_file,
                     "-vcodec", "libx264", "-preset", "ultrafast", "-tune", "zerolatency",
                     "-an",
                     "-f", "mpegts", out_file],
                    timeout=20
                )
                if os.path.exists(tmp_file):
                    os.unlink(tmp_file)

                if rc.returncode != 0 or not os.path.exists(out_file) \
                        or os.path.getsize(out_file) < 1000:
                    print(f"[{stream_id}] 转码失败: {seg}")
                    continue

                last_seg = seg
                streams[stream_id]["seg_count"] = seg_count
                streams[stream_id]["last_seg"] = last_seg
                kb = os.path.getsize(out_file) // 1024
                print(f"[{stream_id}] #{seg_count} OK ({kb}KB)")

                write_m3u8(output_dir, seg_count)
                break

        except Exception as e:
            print(f"[{stream_id}] 错误: {e}")
            time.sleep(2)

    print(f"[{stream_id}] 流已停止")


def write_empty_m3u8(output_dir):
    """占位直播 m3u8（暂无分片），供 hls.js 轮询"""
    lines = [
        "#EXTM3U",
        "#EXT-X-VERSION:3",
        "#EXT-X-TARGETDURATION:2",
        "#EXT-X-MEDIA-SEQUENCE:0",
    ]
    m3u8_path = os.path.join(output_dir, "stream.m3u8")
    with open(m3u8_path, "w") as fh:
        fh.write("\n".join(lines) + "\n")


def write_m3u8(output_dir, seg_count):
    """生成包含最新分片的 m3u8，只保留最近 5 个分片"""
    seg_files = sorted(Path(output_dir).glob("seg_*.ts"))
    keep = seg_files[-5:]
    for f in seg_files[:-5]:
        f.unlink(missing_ok=True)

    if not keep:
        return

    seq = max(seg_count - len(keep), 0)

    lines = [
        "#EXTM3U",
        "#EXT-X-VERSION:3",
        "#EXT-X-TARGETDURATION:2",
        f"#EXT-X-MEDIA-SEQUENCE:{seq}",
    ]
    for f in keep:
        lines.append("#EXTINF:2.000000,")
        lines.append(f.name)

    m3u8_path = os.path.join(output_dir, "stream.m3u8")
    with open(m3u8_path, "w") as fh:
        fh.write("\n".join(lines) + "\n")


class Handler(http.server.SimpleHTTPRequestHandler):
    """自定义请求处理：静态文件 + 流管理 API"""

    def log_message(self, fmt, *args):
        msg = (f"{self.address_string()} - - [{self.log_date_time_string()}] "
               + (fmt % args))
        try:
            sys.stderr.write(msg + "\n")
            sys.stderr.flush()
        except Exception:
            pass

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)

        if parsed.path.startswith("/api/stop/"):
            sid = parsed.path.split("/")[-1]
            self._stop_stream(sid)
            return

        if parsed.path.startswith("/api/status/"):
            sid = parsed.path.split("/")[-1]
            self._stream_status(sid)
            return

        m = re.match(r"^/hls/([^/]+)/(.+)$", parsed.path)
        if m:
            sid = m.group(1)
            filename = m.group(2)
            filepath = os.path.join(STREAMS_DIR, sid, filename)
            if os.path.isfile(filepath):
                self._serve_file(filepath)
            elif filename == "stream.m3u8":
                body = "#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:2\n#EXT-X-MEDIA-SEQUENCE:0\n"
                self.send_response(200)
                self.send_header("Content-Type", "application/x-mpegURL")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body.encode())
            else:
                self.send_error(404)
            return

        if parsed.path in ("/", ""):
            self.path = "/index.html"
        filepath = os.path.join(STATIC_DIR, self.path.lstrip("/"))
        if os.path.isfile(filepath):
            self._serve_file(filepath)
        else:
            self.send_error(404)

    def do_POST(self):
        if self.path == "/api/start":
            self._start_stream()
        else:
            self.send_error(404)

    def _serve_file(self, filepath):
        ext = os.path.splitext(filepath)[1].lower()
        ct = {
            ".html": "text/html; charset=utf-8",
            ".js": "application/javascript",
            ".css": "text/css",
            ".ts": "video/mp2t",
            ".m3u8": "application/x-mpegURL",
        }.get(ext, "application/octet-stream")

        try:
            with open(filepath, "rb") as f:
                data = f.read()
        except Exception:
            self.send_error(500)
            return

        self.send_response(200)
        self.send_header("Content-Type", ct)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def _start_stream(self):
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length)
        try:
            data = json.loads(body)
            url = data.get("url", "").strip()
        except Exception:
            self._json(400, {"error": "无效请求"})
            return

        if not url:
            self._json(400, {"error": "请输入视频流地址"})
            return

        sid = uuid.uuid4().hex[:12]
        odir = os.path.join(STREAMS_DIR, sid)

        with streams_lock:
            streams[sid] = {
                "id": sid,
                "source_url": url,
                "output_dir": odir,
                "status": "starting",
                "seg_count": 0,
                "running": True,
            }

        os.makedirs(odir, exist_ok=True)
        write_empty_m3u8(odir)

        t = threading.Thread(target=stream_relay, args=(sid, url, odir), daemon=True)
        t.start()

        self._json(200, {"stream_id": sid, "hls_url": f"/hls/{sid}/stream.m3u8"})

    def _stop_stream(self, sid):
        with streams_lock:
            if sid in streams:
                streams[sid]["running"] = False
                self._json(200, {"ok": True})
            else:
                self._json(404, {"error": "流不存在"})

    def _stream_status(self, sid):
        with streams_lock:
            info = streams.get(sid)
        if info:
            self._json(200, {
                "status": info["status"],
                "seg_count": info["seg_count"],
            })
        else:
            self._json(404, {"error": "流不存在"})

    def _json(self, code, data):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8888

    os.makedirs(STREAMS_DIR, exist_ok=True)

    if not os.path.isfile(FFMPEG):
        print("ERROR: ffmpeg not found at", FFMPEG)
        print("Please install ffmpeg: brew install ffmpeg / apt install ffmpeg")
        sys.exit(1)

    server = http.server.ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print("=" * 50)
    print("  HLS 实时转码播放器 已启动")
    print(f"  打开浏览器: http://127.0.0.1:{port}")
    print("=" * 50)
    server.serve_forever()


if __name__ == "__main__":
    main()
