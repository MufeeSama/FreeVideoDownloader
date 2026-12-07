# Free Video Downloader 桌面端无水印视频下载器

<div align="center">

![Python](https://img.shields.io/badge/Python-3.12+-3776ab?style=for-the-badge&logo=python)
![pywebview](https://img.shields.io/badge/pywebview-6.x-2f6f9f?style=for-the-badge)
![React](https://img.shields.io/badge/React-18.3-61dafb?style=for-the-badge&logo=react)
![TypeScript](https://img.shields.io/badge/TypeScript-5.7-3178c6?style=for-the-badge&logo=typescript)
![TailwindCSS](https://img.shields.io/badge/TailwindCSS-3.4-38bdf8?style=for-the-badge&logo=tailwindcss)

基于 **pywebview 6 + Python 3.12+ + React 18 + TypeScript + Vite + Tailwind CSS** 构建的 Windows 桌面短视频无水印下载工具。界面沿用原桌面端的无边框毛玻璃设计，后端使用 Python 原生线程与 httpx 完成解析、代理与流式下载。

</div>

---

## 核心特性

- **协议解析**：还原 HelloTik 动态网关签名、AES-256-GCM 请求信封与 AES-256-CBC 响应解密。
- **多清晰度**：540p、720p、1080p、2K、4K 原画自由选择，4K 直链缺失时明确提示降级。
- **图集与 LivePhoto**：小红书、抖音图文作品原图预览、单张下载与一键打包。
- **背景音乐提取**：分离短视频 BGM 并保存为 MP3。
- **剪贴板监听**：识别抖音、小红书等分享文本，浮窗提示一键解析。
- **流式下载**：分块写入、`.part` 断点续传、实时速度与进度推送。
- **智能归档**：按作者或下载日期分层，文件名清洗与模板命名。
- **桌面集成**：无边框自绘标题栏、系统托盘、原生目录选择、资源管理器定位。

## 支持平台

| 平台 | 视频解析 | 图集/LivePhoto | 音频提取 | 多清晰度 |
|---|:---:|:---:|:---:|:---:|
| **抖音 (Douyin)** | ✅ | ✅ | ✅ | ✅ |
| **小红书 (Rednote)** | ✅ | ✅ | ✅ | ✅ |
| **TikTok** | ✅ | ✅ | ✅ | ✅ |
| **快手 (Kuaishou)** | ✅ | ✅ | ✅ | ✅ |
| **Bilibili (B站)** | ✅ | ✅ | ✅ | ✅ |
| **Instagram** | ✅ | ✅ | ✅ | ✅ |

## 技术架构

```text
FreeVideoDownloader/
├── app/                     # Python 桌面后端
│   ├── main.py              # pywebview 窗口、托盘、关闭拦截
│   ├── api.py               # window.pywebview.api 桥接与事件推送
│   ├── server.py            # 本地静态资源服务 + 媒体代理（Range）
│   ├── downloader.py        # 流式下载、断点续传、取消
│   ├── parser.py            # HelloTik 加解密与 4K 直链解析
│   ├── storage.py           # 设置与下载历史 JSON 持久化
│   └── assets/              # 应用图标
├── src/                     # React 前端
│   ├── components/          # 标题栏、解析、媒体、下载、设置
│   ├── hooks/               # 主题、剪贴板、下载队列
│   ├── services/desktopApi.ts # pywebview IPC 封装
│   └── types/
├── scripts/
│   ├── build.ps1            # 一键构建单 exe
│   └── check.py             # 离线后端校验
├── launcher.py              # PyInstaller 入口
├── pyproject.toml
├── uv.lock
└── package.json
```

运行时前端由本地 `127.0.0.1` 随机端口提供，因此 `navigator.clipboard` 处于安全上下文；同一服务提供 `/__proxy` 媒体代理，按平台注入 Referer 并透传 `Range`，解决防盗链与视频拖拽快进。

## 环境要求

- **Windows 10 1803+ / Windows 11**，需要 WebView2 Runtime（Win11 自带，Win10 通常随 Edge 安装）。
- **Python 3.12+**
- **uv**：`https://docs.astral.sh/uv/`
- **Node.js 18+** 与 npm

## 开发

```powershell
uv sync --group dev
npm install
```

终端 1 启动 Vite：

```powershell
npm run dev
```

终端 2 启动桌面窗口（`--dev` 会加载 `http://127.0.0.1:5173`，保留 HMR）：

```powershell
npm run app:dev
```

需要 DevTools 调试时设置 `FVD_DEBUG_PORT=9222`，再用 Chrome DevTools 连接 `http://127.0.0.1:9222`。

不启动 Vite 时，先构建前端再运行：

```powershell
npm run build
npm run app
```

## 构建发布

```powershell
npm run package
```

脚本会构建前端、同步 Python 依赖，并用 PyInstaller 生成单文件：

```text
release/FreeVideoDownloader.exe
```

onefile 首次启动会解压到临时目录，速度略慢；未签名 exe 可能触发 SmartScreen 或杀软误报，正式分发时建议追加代码签名。

## 数据位置

- 设置：`%LOCALAPPDATA%\FreeVideoDownloader\settings.json`
- 历史：`%LOCALAPPDATA%\FreeVideoDownloader\history.json`
- 默认下载目录：`%USERPROFILE%\Downloads\FreeVideoDownloader`

## 免责声明

本工具仅供技术交流与个人学习研究使用。视频与图片版权均归原平台及创作者所有，请勿用于商业盈利或侵犯他人知识产权。
