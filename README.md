# 🎬 Universal Media Downloader

[![下载最新版本](https://img.shields.io/github/v/release/xiaobaoliu849/Universal-Media-Downloader?label=下载最新版本&color=blue)](https://github.com/xiaobaoliu849/Universal-Media-Downloader/releases/latest)
[![GitHub stars](https://img.shields.io/github/stars/xiaobaoliu849/Universal-Media-Downloader)](https://github.com/xiaobaoliu849/Universal-Media-Downloader/stargazers)
[![License](https://img.shields.io/github/license/xiaobaoliu849/Universal-Media-Downloader)](LICENSE)

一个开箱即用的跨平台多媒体下载与**剧集字幕转电子书**工作台，配备现代化暖色调 Web UI，既能一键下载全平台超清音视频，也能将 **BBC iPlayer / YouTube / Bilibili** 等整季剧集或播放列表的字幕批量转换为**微信读书 / Kindle 友好的 EPUB & Markdown 电子书**。

---

## ✨ 主要特性

- 📚 **剧集 / 播放列表字幕批量转电子书 (v3.6.0 重磅新增)**：
  - **秒级剧集识别**：粘贴 BBC iPlayer 系列页（如 `/iplayer/episodes/...`）、YouTube 播放列表或 B站合集链接，2 秒内自动拉取全部分集并按季/集正序排列。
  - **灵活选集与并发下载**：支持按季一键筛选（如仅选 `Series 1` / `Series 2`）或自定义勾选分集，内置 4 线程并发批量提取字幕。
  - **深度排版优化（微信读书 / Kindle 友好）**：
    - 原生解析 BBC `.ttml` 说话人色彩标签，自动拆分同屏多说话人、合并断句与 `...`/`..` 续行，保留原始大小写。
    - 说话人左侧低饱和色条区分（完美适配微信读书日间 / 夜间模式），舞台音效自动转为斜体注释，长停顿自动插入场景时间戳（如 `— 05:08 —`）方便与原片对照。
    - 规范标点与词间空格，确保微信读书长按查词、划线和记笔记流畅识别；支持同时导出 **EPUB 3 (+ NCX)** 与 **Markdown (`.md`)**。
- 🌐 **全平台音视频支持**：支持 BBC iPlayer、YouTube、X (Twitter)、抖音/TikTok（无水印视频及高清图集）、Bilibili、MissAV 等上千个站点。
- 📺 **超清与全格式解析**：支持 1080p / 2K / 4K / 8K 原画画质自动嗅探与智能音视频合并。
- 🛡️ **突破 YouTube 403 限制**：
  - 自动集成 Node.js JavaScript 挑战求解引擎（自动计算 `nsig` 与 PO Token）。
  - 智能 Cookie 梯度认证：支持根目录 `cookies.txt` 与主流浏览器（Chrome / Edge / Brave）Cookies 自动探测提取。
- ⚡ **高速多线程与死代理自愈**：
  - 内置 Aria2 与多线程分块并发下载引擎。
  - 智能代理活性检测（Socket Pre-check），直连 / TUN / VPN 模式下无缝自动切换，避免无效代理挂死。
- 🔄 **内核在线一键更新**：前端界面内置 `yt-dlp` 内核更新管理，支持一键升级最新版。
- 🎨 **现代化双栏工作台界面**：左侧新建下载与剧集选集面板，右侧实时下载队列与进度条，支持浅色 / 深色主题切换与原生目录选择器。
- 🎯 **开箱即用免安装**：提供 Windows 绿色单包版，解压双击即可直接运行，无需配置 Python 环境。

---

## 📥 快速下载

**🚀 一键下载 Windows 免安装版（推荐）**

[⬇️ 点击前往 Releases 下载最新 Windows 绿色版压缩包](https://github.com/xiaobaoliu849/Universal-Media-Downloader/releases/latest)

> 下载后解压 `Universal Media Downloader_v3.6.0_Windows.zip`，双击运行 `Universal Media Downloader.exe` 即可自动启动并在浏览器中打开工作台！

---

## 📖 剧集字幕转微信读书 EPUB 使用指南

1. 启动应用后，直接将剧集或播放列表链接粘贴到输入框（例如 BBC iPlayer 的 `https://www.bbc.co.uk/iplayer/episodes/p0dvdttj/the-gold` 或 YouTube 播放列表链接）。
2. 系统会在 2 秒内自动识别所有季和分集，并弹出 **「剧集 / 播放列表」** 面板：
   - 可点击 `全选` / `仅 Series 1` / `仅 Series 2` 快速筛选，或单独勾选想看的集数。
   - 选择字幕语言（如英语 `en.*`、中文 `zh.*` 或双语）与输出格式（默认勾选 **EPUB**，可同时勾选 **Markdown**）。
3. 点击 **「批量下载字幕并生成电子书」**，右侧下载队列会实时显示并发下载和电子书合成进度。
4. 完成后点击队列中的 **打开所在文件夹**，将生成的 `.epub` 文件拖入 [微信读书网页版](https://weread.qq.com/) 的「传书到手机」即可在手机/平板上划词查字典、记笔记。

---

## 🛠️ 从源码运行

### 前提条件
- **Python 3.10+**
- **Node.js**（推荐安装，用于执行 YouTube 签名与 PO Token 求解器）
- **FFmpeg**（放置于 `ffmpeg/bin/` 目录或配置于系统 `PATH` 环境变量）

### 安装与启动
```bash
# 1. 克隆仓库
git clone https://github.com/xiaobaoliu849/Universal-Media-Downloader.git
cd Universal-Media-Downloader

# 2. 创建并激活虚拟环境
python -m venv .venv
.\.venv\Scripts\activate  # Windows
# source .venv/bin/activate  # Linux / macOS

# 3. 安装依赖包
pip install -r requirements.txt

# 4. 启动服务
python app.py
```
启动成功后，浏览器自动打开或访问 `http://localhost:5001` 即可体验。

### 运行自动化测试
```bash
python -m unittest tests/test_playlist_ebook.py -v
```

---

## 💡 进阶使用 & 常见问题

### 1. YouTube 下载 403 Forbidden 或需要登录认证
- 本程序现已内置浏览器 Cookies 自动提取功能（优先读取系统中已登录 YouTube 的 Chrome / Edge）。
- 若需要使用指定账号，可使用浏览器扩展（如 *Get cookies.txt LOCALLY*）导出 `cookies.txt`，直接放入应用根目录，程序会自动加载并优先使用。

### 2. 更改默认下载目录
- 打包版默认保存在电脑桌面 `流光视频下载` 文件夹。
- 在 Web 界面左侧点击 **更改** 按钮，即可调用系统原生文件夹选择器动态更改保存路径。

### 3. 网络与代理设置
- 若您的网络环境需要配置 HTTP/SOCKS 代理，可在项目根目录新建 `.env` 文件并填入：
  ```ini
  LUMINA_PROXY=http://127.0.0.1:7890
  ```
  *(注：若使用 Clash / FlClash 等 TUN 模式，程序会自动检测并直连系统虚拟网卡，无需繁琐设置)*。

---

## 💝 支持开发

如果这个项目对您有所帮助，欢迎 Star 关注或扫码打赏支持开发与维护！

<div align="center">
<img src="donate_qr.png" alt="打赏二维码" width="280">
<br>
<em>感谢您的支持与鼓励 ❤️</em>
</div>

---

## ⚖️ 免责声明
本工具仅供学习交流与个人研究使用，请严格遵守相关媒体网站的服务条款及版权规定。下载的媒体内容严禁用于任何商业用途！
