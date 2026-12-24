# TubeVault — Full-Stack YouTube Video & Playlist Downloader

A full-stack web application built with **FastAPI + yt-dlp + FFmpeg** on the backend and **React + TypeScript + Vite** on the frontend for downloading individual YouTube videos and playlists.

## Features

- **Single Video & Playlist Detection**: Paste any YouTube video, Shorts, or playlist URL to inspect metadata, thumbnails, durations, and available formats.
- **Playlist Batch Selection**:
  - Fast flat playlist inspection.
  - Filter videos by title/channel, Select All / Clear, or select index ranges (e.g., `1-5, 8`).
  - Optional automatic playlist subfolder organization and one-click **ZIP download** for completed batches.
- **Flexible Quality & Audio Presets**:
  - Video (MP4): Best Quality, 4K (2160p), 2K (1440p), 1080p, 720p, 480p, 360p.
  - Audio Only: MP3 (320 kbps) and M4A (AAC).
  - Optional metadata and thumbnail embedding via FFmpeg.
- **Real-Time Progress Queue**:
  - Live progress bar, download speed, ETA, and status via Server-Sent Events (SSE).
  - Cancel active jobs, retry failed jobs, open local folder (local mode), or save directly in the browser.
- **Cloud-Ready Mode (`TUBEVAULT_PUBLIC_MODE=true`)**:
  - Automatically enabled when `PORT` is set by cloud platforms, disabling host folder access and locking server download paths.
  - Optional `TUBEVAULT_COOKIES_B64` environment variable (base64-encoded Netscape `cookies.txt`) if a cloud host IP hits YouTube bot checks.

## Deploy Live via GitHub

Because this app runs a Python backend (`FastAPI`, `yt-dlp`, `ffmpeg`), GitHub Pages alone cannot execute the backend—instead, push this repository to GitHub and connect it to a Docker-capable host:

### Option A: Deploy to Render (via `render.yaml`)
1. Push this repo to GitHub (`main` branch).
2. In Render Dashboard, click **New + -> Blueprint** (or **Web Service**), connect your GitHub repository, and deploy.
3. Render automatically builds `Dockerfile` and exposes your live HTTPS URL.

### Option B: Deploy to Railway (via `railway.toml`)
1. Push this repo to GitHub.
2. In Railway, click **New Project -> Deploy from GitHub repo** and select your repository.
3. Generate a public domain under **Settings -> Networking**.

## Local Development

### Unified App (Windows PowerShell)
```powershell
.\start.ps1
```

### Hot Reload Mode
```powershell
# Terminal 1
.\.venv\Scripts\uvicorn.exe backend.main:app --reload --port 8000

# Terminal 2
cd frontend
npm run dev
```
