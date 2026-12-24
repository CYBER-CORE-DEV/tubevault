from __future__ import annotations

import asyncio
import io
import json
import os
import subprocess
import zipfile
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncGenerator

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .downloader import DownloadManager, PROJECT_ROOT, inspect_url_sync, sanitize_filename
from .models import (
    InspectRequest,
    InspectResponse,
    RetryRequest,
    SettingsPayload,
    StartDownloadRequest,
)

manager = DownloadManager()
PUBLIC_MODE = os.environ.get("TUBEVAULT_PUBLIC_MODE", "").lower() in ("1", "true", "yes") or bool(
    os.environ.get("PORT")
)


@asynccontextmanager
async def lifespan(_: FastAPI):
    manager.attach_loop(asyncio.get_running_loop())
    yield


app = FastAPI(
    title="TubeVault — YouTube Video & Playlist Downloader",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
async def health() -> dict:
    return {
        "status": "ok",
        "ffmpeg_available": bool(manager.ffmpeg_path),
        "download_dir": "" if PUBLIC_MODE else str(manager.download_dir),
        "max_concurrent": manager.max_concurrent,
        "public_mode": PUBLIC_MODE,
    }


@app.get("/api/settings", response_model=SettingsPayload)
async def get_settings() -> SettingsPayload:
    return SettingsPayload(
        download_dir=str(manager.download_dir) if not PUBLIC_MODE else "Server managed",
        max_concurrent=manager.max_concurrent,
    )


@app.put("/api/settings", response_model=SettingsPayload)
async def update_settings(payload: SettingsPayload) -> SettingsPayload:
    try:
        target_dir = str(manager.download_dir) if PUBLIC_MODE else payload.download_dir
        manager.save_settings(target_dir, payload.max_concurrent)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid settings: {exc}") from exc
    return SettingsPayload(
        download_dir=str(manager.download_dir) if not PUBLIC_MODE else "Server managed",
        max_concurrent=manager.max_concurrent,
    )


@app.post("/api/inspect", response_model=InspectResponse)
async def inspect_url(req: InspectRequest) -> InspectResponse:
    try:
        return await asyncio.to_thread(inspect_url_sync, req.url, req.mode, req.cookies_txt)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to inspect URL: {exc}") from exc


@app.get("/api/downloads")
async def list_downloads():
    return {"jobs": [j.model_dump() for j in manager.list_jobs()]}


@app.post("/api/downloads")
async def start_downloads(req: StartDownloadRequest):
    try:
        jobs = manager.enqueue_downloads(req)
        return {"jobs": [j.model_dump() for j in jobs]}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/downloads/{job_id}/cancel")
async def cancel_download(job_id: str):
    job = manager.cancel_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return {"job": job.model_dump()}


@app.post("/api/downloads/{job_id}/retry")
async def retry_download(job_id: str, req: RetryRequest | None = None):
    job = manager.retry_job(job_id, cookies_txt=req.cookies_txt if req else None)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return {"job": job.model_dump()}


@app.delete("/api/downloads/{job_id}")
async def delete_download(job_id: str, delete_file: bool = Query(default=False)):
    ok = manager.delete_job(job_id, delete_file=delete_file)
    if not ok:
        raise HTTPException(status_code=404, detail="Job not found")
    return {"deleted": True}


@app.post("/api/downloads/clear")
async def clear_downloads():
    count = manager.clear_finished()
    return {"cleared": count}


@app.get("/api/downloads/{job_id}/file")
async def download_job_file(job_id: str):
    job = manager.get_job(job_id)
    if not job or not job.filepath:
        raise HTTPException(status_code=404, detail="Downloaded file not found")
    path = Path(job.filepath)
    if not path.exists() or not path.is_file():
        raise HTTPException(status_code=404, detail="File no longer exists on disk")
    return FileResponse(
        path=str(path),
        filename=path.name,
        media_type="application/octet-stream",
    )


@app.get("/api/batches/{batch_id}/zip")
async def download_batch_zip(batch_id: str):
    batch_jobs = [
        j for j in manager.list_jobs() if j.batch_id == batch_id and j.filepath and Path(j.filepath).exists()
    ]
    if not batch_jobs:
        raise HTTPException(status_code=404, detail="No completed files found for this batch")

    batch_title = sanitize_filename(batch_jobs[0].batch_title or f"playlist_{batch_id}")

    def zip_stream() -> AsyncGenerator[bytes, None]:  # type: ignore[misc]
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_STORED) as zf:
            for job in sorted(batch_jobs, key=lambda x: x.playlist_index or 0):
                p = Path(job.filepath)  # type: ignore[arg-type]
                if p.exists():
                    zf.write(p, arcname=p.name)
        buf.seek(0)
        yield buf.read()

    # For large files, stream directly from a temporary zip or chunked generator:
    # Build zip on disk in downloads/.tmp to avoid holding gigabytes in RAM
    tmp_dir = manager.download_dir / ".tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    zip_path = tmp_dir / f"{batch_title}_{batch_id}.zip"

    def build_zip() -> None:
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_STORED) as zf:
            for job in sorted(batch_jobs, key=lambda x: x.playlist_index or 0):
                p = Path(job.filepath)  # type: ignore[arg-type]
                if p.exists():
                    zf.write(p, arcname=p.name)

    await asyncio.to_thread(build_zip)
    return FileResponse(
        path=str(zip_path),
        filename=f"{batch_title}.zip",
        media_type="application/zip",
    )


@app.post("/api/open-folder")
async def open_download_folder(job_id: str | None = None):
    if PUBLIC_MODE:
        raise HTTPException(status_code=403, detail="Opening server folder is disabled in public web mode")
    target = manager.download_dir
    if job_id:
        job = manager.get_job(job_id)
        if job and job.filepath and Path(job.filepath).exists():
            target = Path(job.filepath).parent
    target.mkdir(parents=True, exist_ok=True)
    try:
        if os.name == "nt":
            os.startfile(str(target))  # type: ignore[attr-defined]
        elif os.uname().sysname == "Darwin":  # type: ignore[attr-defined]
            subprocess.Popen(["open", str(target)])
        else:
            subprocess.Popen(["xdg-open", str(target)])
        return {"opened": str(target)}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Could not open folder: {exc}") from exc


@app.get("/api/events")
async def sse_events():
    queue = manager.subscribe()

    async def event_generator():
        try:
            # Initial snapshot
            snapshot = {"jobs": [j.model_dump() for j in manager.list_jobs()]}
            yield f"event: snapshot\ndata: {json.dumps(snapshot)}\n\n"
            while True:
                try:
                    msg = await asyncio.wait_for(queue.get(), timeout=20.0)
                    yield f"event: {msg['type']}\ndata: {json.dumps(msg['data'])}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            manager.unsubscribe(queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# Serve built React frontend in production if present
FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"
if FRONTEND_DIST.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIST), html=True), name="frontend")
