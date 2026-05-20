# HLS 实时转码播放器

将 H.265/HEVC 实时视频流转码为 H.264，让 Chrome 等浏览器可以直接播放。

## 功能

- 输入任意 HLS 流地址（支持 H.265/HEVC），自动转码为 H.264
- 实时直播播放，无需等待全部转码完成
- 支持 Chrome（通过 hls.js）和 Safari（原生 HLS）
- 自动处理流 ID 过期、网络抖动等异常
- 一键启动，简洁的 Web 界面

## 原理

```
H.265 HLS 流 → 下载 TS 分片 → ffmpeg 转码为 H.264 → 本地 HTTP 服务 → 浏览器 hls.js 播放
```

## 快速开始

### 前置要求

- **Python 3.6+**
- **ffmpeg**（转码用）

安装 ffmpeg：

```bash
# macOS
brew install ffmpeg

# Ubuntu/Debian
sudo apt install ffmpeg

# Windows (scoop)
scoop install ffmpeg
```

### 启动服务

```bash
# 克隆仓库
git clone https://github.com/yourusername/hls-transcoder.git
cd hls-transcoder

# 一键启动（默认端口 8888）
chmod +x start.sh
./start.sh

# 或指定端口
./start.sh 9999
```

### 使用

1. 打开浏览器访问 `http://127.0.0.1:8888`
2. 在输入框粘贴你的 HLS 视频流地址（如 `http://10.254.11.14:9094/rtp/XXXXXX/hls.m3u8`）
3. 点击「开始播放」
4. 等待几秒，转码完成后自动播放

### 停止服务

```bash
kill $(cat .pid)
```

## 项目结构

```
hls-transcoder/
├── server.py          # Python 后端（转码 + HTTP 服务）
├── start.sh           # 一键启动脚本
├── static/
│   ├── index.html     # Web 界面
│   └── hls.min.js     # HLS.js 播放器库
├── .gitignore
└── README.md
```

## 常见问题

### 为什么不用 GitHub Pages？

本工具的核心是 Python 后端 + ffmpeg 实时转码，GitHub Pages 只能托管静态文件，无法运行服务端代码。所以需要本地启动服务。

### 流播放几秒后断了？

源流的流 ID 可能会定期更换。重新输入最新的流地址即可。

### Chrome 提示不支持 HLS？

本工具已内嵌 hls.js，Chrome 通过 MSE 播放转码后的 H.264 流。如果仍有问题，检查浏览器控制台是否有报错。

## License

MIT
