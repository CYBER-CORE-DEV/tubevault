from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import shutil
import tempfile
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import parse_qs, urlparse

import yt_dlp

from .models import (
    DownloadJob,
    FormatOption,
    InspectResponse,
    JobStatus,
    MediaType,
    PlaylistEntry,
    StartDownloadRequest,
)


class DownloadCancelled(Exception):
    """Raised inside yt-dlp progress hook when user cancels a job."""


BASE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BASE_DIR.parent
DEFAULT_DOWNLOAD_DIR = Path(
    os.environ.get("TUBEVAULT_DOWNLOAD_DIR", str(PROJECT_ROOT / "downloads"))
)
HISTORY_FILE = BASE_DIR / "history.json"
SETTINGS_FILE = BASE_DIR / "settings.json"
BIN_DIR = BASE_DIR / "bin"
COOKIES_CACHE_FILE = BASE_DIR / ".cookies.txt"


def resolve_cookies_file() -> Optional[str]:
    env_file = os.environ.get("TUBEVAULT_COOKIES_FILE", "").strip()
    if env_file and Path(env_file).exists():
        return env_file
    b64 = os.environ.get("TUBEVAULT_COOKIES_B64", "").strip()
    if b64:
        try:
            COOKIES_CACHE_FILE.write_bytes(base64.b64decode(b64))
            return str(COOKIES_CACHE_FILE)
        except Exception:
            pass
    return None


def ensure_ffmpeg_binary() -> Optional[str]:
    """Return path to a working ffmpeg executable, copying from imageio-ffmpeg if needed."""
    system_ffmpeg = shutil.which("ffmpeg")
    if system_ffmpeg:
        return system_ffmpeg

    target_exe = BIN_DIR / ("ffmpeg.exe" if os.name == "nt" else "ffmpeg")
    if target_exe.exists():
        return str(target_exe)

    try:
        import imageio_ffmpeg

        src = Path(imageio_ffmpeg.get_ffmpeg_exe())
        if src.exists():
            BIN_DIR.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, target_exe)
            return str(target_exe)
    except Exception:
        pass
    return None


def sanitize_filename(name: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip()
    cleaned = cleaned.rstrip(". ")
    return cleaned or "download"


FORMAT_PRESETS: list[dict[str, Any]] = [
    {
        "id": "best_mp4",
        "label": "Best Quality (MP4)",
        "description": "Highest available resolution with audio",
        "ext": "mp4",
        "kind": "video",
        "resolution": None,
        "format_str": "bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best",
        "merge_output_format": "mp4",
    },
    {
        "id": "2160p",
        "label": "4K Ultra HD (2160p)",
        "description": "MP4 video up to 2160p",
        "ext": "mp4",
        "kind": "video",
        "resolution": 2160,
        "format_str": "bestvideo[height<=2160][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<=2160]+bestaudio/best[height<=2160]",
        "merge_output_format": "mp4",
    },
    {
        "id": "1440p",
        "label": "2K QHD (1440p)",
        "description": "MP4 video up to 1440p",
        "ext": "mp4",
        "kind": "video",
        "resolution": 1440,
        "format_str": "bestvideo[height<=1440][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<=1440]+bestaudio/best[height<=1440]",
        "merge_output_format": "mp4",
    },
    {
        "id": "1080p",
        "label": "Full HD (1080p)",
        "description": "MP4 video up to 1080p",
        "ext": "mp4",
        "kind": "video",
        "resolution": 1080,
        "format_str": "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<=1080]+bestaudio/best[height<=1080]",
        "merge_output_format": "mp4",
    },
    {
        "id": "720p",
        "label": "HD (720p)",
        "description": "MP4 video up to 720p",
        "ext": "mp4",
        "kind": "video",
        "resolution": 720,
        "format_str": "bestvideo[height<=720][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<=720]+bestaudio/best[height<=720]",
        "merge_output_format": "mp4",
    },
    {
        "id": "480p",
        "label": "SD (480p)",
        "description": "MP4 video up to 480p",
        "ext": "mp4",
        "kind": "video",
        "resolution": 480,
        "format_str": "bestvideo[height<=480][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<=480]+bestaudio/best[height<=480]",
        "merge_output_format": "mp4",
    },
    {
        "id": "360p",
        "label": "Compact (360p)",
        "description": "Smaller MP4 file up to 360p",
        "ext": "mp4",
        "kind": "video",
        "resolution": 360,
        "format_str": "bestvideo[height<=360][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<=360]+bestaudio/best[height<=360]",
        "merge_output_format": "mp4",
    },
    {
        "id": "audio_mp3",
        "label": "Audio Only (MP3)",
        "description": "Extracted MP3 audio (320 kbps)",
        "ext": "mp3",
        "kind": "audio",
        "resolution": None,
        "format_str": "bestaudio/best",
        "audio_codec": "mp3",
        "audio_quality": "320",
    },
    {
        "id": "audio_m4a",
        "label": "Audio Only (M4A)",
        "description": "Original AAC/M4A audio stream",
        "ext": "m4a",
        "kind": "audio",
        "resolution": None,
        "format_str": "bestaudio[ext=m4a]/bestaudio/best",
        "audio_codec": "m4a",
        "audio_quality": "0",
    },
]

PRESETS_BY_ID = {p["id"]: p for p in FORMAT_PRESETS}


def _pick_thumbnail(entry: dict[str, Any], fallback_id: Optional[str] = None) -> Optional[str]:
    if entry.get("thumbnail"):
        return entry["thumbnail"]
    thumbs = entry.get("thumbnails") or []
    if thumbs:
        # Prefer medium/high quality thumbnail
        return thumbs[-1].get("url") or thumbs[0].get("url")
    vid_id = fallback_id or entry.get("id")
    if vid_id and len(vid_id) == 11:
        return f"https://i.ytimg.com/vi/{vid_id}/mqdefault.jpg"
    return None


def _estimate_size_for_height(formats: list[dict[str, Any]], max_height: Optional[int]) -> Optional[int]:
    if not formats:
        return None
    best_audio_size = 0
    for f in formats:
        if f.get("vcodec") == "none" and f.get("acodec") != "none":
            sz = f.get("filesize") or f.get("filesize_approx") or 0
            if sz > best_audio_size:
                best_audio_size = sz

    best_video_size = 0
    for f in formats:
        h = f.get("height")
        if f.get("vcodec") != "none" and h:
            if max_height is None or h <= max_height:
                sz = f.get("filesize") or f.get("filesize_approx") or 0
                if sz > best_video_size:
                    best_video_size = sz

    if best_video_size > 0:
        return best_video_size + best_audio_size
    return None


def _build_base_ydl_opts(ffmpeg_path: Optional[str], cookiefile_override: Optional[str] = None) -> dict[str, Any]:
    opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "socket_timeout": 45,
        "remote_components": ["ejs:github"],
    }
    node_path = shutil.which("node")
    if node_path:
        opts["js_runtimes"] = {"node": {"path": node_path}}
    if ffmpeg_path:
        opts["ffmpeg_location"] = str(Path(ffmpeg_path).parent)
    cookies_file = cookiefile_override or resolve_cookies_file()
    if cookies_file:
        opts["cookiefile"] = cookies_file
    return opts


@contextmanager
def _temp_cookies_file(cookies_txt: Optional[str]):
    text = (cookies_txt or "").strip()
    if not text:
        yield None
        return
    tmp_path: Optional[str] = None
    try:
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as f:
            f.write(text + ("\n" if not text.endswith("\n") else ""))
            tmp_path = f.name
        yield tmp_path
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except Exception:
                pass


def inspect_url_sync(url: str, mode: str = "auto", cookies_txt: Optional[str] = None) -> InspectResponse:
    url = url.strip()
    if not url:
        raise ValueError("Please provide a YouTube URL.")

    parsed = urlparse(url)
    if not parsed.scheme:
        url = "https://" + url
        parsed = urlparse(url)

    qs = parse_qs(parsed.query)
    list_id = qs.get("list", [None])[0]
    video_id = qs.get("v", [None])[0]
    is_playlist_path = "/playlist" in parsed.path

    has_playlist_context = bool(list_id)
    playlist_url = f"https://www.youtube.com/playlist?list={list_id}" if list_id else None

    if mode == "playlist":
        target_url = playlist_url or url
        treat_as_playlist = True
    elif mode == "video":
        target_url = url
        treat_as_playlist = False
    else:
        # Auto mode: treat explicit /playlist or list-only URL as playlist.
        # If both v= and list= exist, default to single video and expose playlist_url toggle.
        treat_as_playlist = bool(is_playlist_path or (list_id and not video_id))
        target_url = playlist_url if (treat_as_playlist and playlist_url) else url

    ffmpeg_path = ensure_ffmpeg_binary()

    with _temp_cookies_file(cookies_txt) as temp_cookiefile:
        if treat_as_playlist:
            ydl_opts: dict[str, Any] = {
                **_build_base_ydl_opts(ffmpeg_path, temp_cookiefile),
                "extract_flat": "in_playlist",
                "ignoreerrors": True,
                "skip_download": True,
            }

            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(target_url, download=False)

            if not info:
                raise ValueError("Could not extract playlist metadata. Check the URL or privacy settings.")

            raw_entries = info.get("entries") or []
            entries: list[PlaylistEntry] = []
            for idx, entry in enumerate(raw_entries, start=1):
                if not entry:
                    continue
                title = entry.get("title") or "Untitled video"
                vid_id = entry.get("id") or f"item_{idx}"
                # Skip unavailable entries cleanly if title marks private/deleted with no duration
                if title in ("[Private video]", "[Deleted video]") and not entry.get("duration"):
                    continue
                entry_url = entry.get("url") or entry.get("webpage_url")
                if entry_url and not str(entry_url).startswith("http"):
                    entry_url = f"https://www.youtube.com/watch?v={entry_url}"
                if not entry_url:
                    entry_url = f"https://www.youtube.com/watch?v={vid_id}"

                entries.append(
                    PlaylistEntry(
                        index=len(entries) + 1,
                        id=vid_id,
                        title=title,
                        url=entry_url,
                        duration=entry.get("duration"),
                        uploader=entry.get("uploader") or entry.get("channel") or info.get("uploader"),
                        thumbnail=_pick_thumbnail(entry, vid_id),
                    )
                )

            if not entries:
                raise ValueError("This playlist has no downloadable public videos.")

            formats = [
                FormatOption(
                    id=p["id"],
                    label=p["label"],
                    description=p["description"],
                    ext=p["ext"],
                    kind=p["kind"],
                    resolution=p["resolution"],
                )
                for p in FORMAT_PRESETS
            ]

            return InspectResponse(
                media_type=MediaType.PLAYLIST,
                url=target_url,
                id=info.get("id") or (list_id or "playlist"),
                title=info.get("title") or "YouTube Playlist",
                uploader=info.get("uploader") or info.get("channel"),
                thumbnail=_pick_thumbnail(info) or (entries[0].thumbnail if entries else None),
                description=(info.get("description") or "")[:300] or None,
                formats=formats,
                entries=entries,
                entry_count=len(entries),
                has_playlist_context=has_playlist_context,
                playlist_url=playlist_url,
            )

        # Single video inspection
        ydl_opts = {
            **_build_base_ydl_opts(ffmpeg_path, temp_cookiefile),
            "noplaylist": True,
            "skip_download": True,
        }

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(target_url, download=False)

    if not info:
        raise ValueError("Could not extract video details. Please verify the URL.")

    # If yt-dlp still returned a playlist container (e.g. channel/mix), normalize cleanly
    if info.get("_type") == "playlist" and info.get("entries"):
        first = next((e for e in info["entries"] if e), None)
        if first:
            info = first

    raw_formats = info.get("formats") or []
    available_heights = {
        f.get("height")
        for f in raw_formats
        if f.get("vcodec") != "none" and isinstance(f.get("height"), int)
    }
    max_height = max(available_heights) if available_heights else 1080

    best_audio_size = None
    audio_sizes = [
        f.get("filesize") or f.get("filesize_approx")
        for f in raw_formats
        if f.get("vcodec") == "none" and f.get("acodec") != "none" and (f.get("filesize") or f.get("filesize_approx"))
    ]
    if audio_sizes:
        best_audio_size = max(audio_sizes)

    formats: list[FormatOption] = []
    for p in FORMAT_PRESETS:
        res = p["resolution"]
        if res is not None and res > max_height:
            # Only offer resolutions the video actually supports (plus always offer 720p/480p/360p fallback if needed)
            continue
        approx = None
        if p["kind"] == "video":
            approx = _estimate_size_for_height(raw_formats, res)
        else:
            approx = best_audio_size
        formats.append(
            FormatOption(
                id=p["id"],
                label=p["label"],
                description=p["description"],
                ext=p["ext"],
                kind=p["kind"],
                resolution=res,
                filesize_approx=approx,
            )
        )

    return InspectResponse(
        media_type=MediaType.VIDEO,
        url=info.get("webpage_url") or target_url,
        id=info.get("id") or "video",
        title=info.get("title") or "YouTube Video",
        uploader=info.get("uploader") or info.get("channel"),
        thumbnail=_pick_thumbnail(info),
        duration=info.get("duration"),
        view_count=info.get("view_count"),
        upload_date=info.get("upload_date"),
        description=(info.get("description") or "")[:400] or None,
        formats=formats,
        entries=[],
        entry_count=1,
        has_playlist_context=has_playlist_context,
        playlist_url=playlist_url,
    )


class DownloadManager:
    def __init__(self) -> None:
        self.jobs: dict[str, DownloadJob] = {}
        self.job_order: list[str] = []
        self.cancel_flags: dict[str, asyncio.Event] = {}
        self.subscribers: set[asyncio.Queue[dict[str, Any]]] = set()
        self.loop: Optional[asyncio.AbstractEventLoop] = None

        self.download_dir: Path = DEFAULT_DOWNLOAD_DIR
        self.max_concurrent: int = 2
        self._load_settings()
        self.download_dir.mkdir(parents=True, exist_ok=True)
        self._load_history()

        self.executor = ThreadPoolExecutor(max_workers=self.max_concurrent)
        self.ffmpeg_path = ensure_ffmpeg_binary()

    def attach_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self.loop = loop

    def _load_settings(self) -> None:
        if SETTINGS_FILE.exists():
            try:
                data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
                if data.get("download_dir"):
                    self.download_dir = Path(data["download_dir"])
                if isinstance(data.get("max_concurrent"), int):
                    self.max_concurrent = max(1, min(5, data["max_concurrent"]))
            except Exception:
                pass

    def save_settings(self, download_dir: str, max_concurrent: int) -> None:
        target = Path(download_dir).expanduser()
        target.mkdir(parents=True, exist_ok=True)
        self.download_dir = target
        if max_concurrent != self.max_concurrent:
            self.max_concurrent = max(1, min(5, max_concurrent))
            old_exec = self.executor
            self.executor = ThreadPoolExecutor(max_workers=self.max_concurrent)
            old_exec.shutdown(wait=False)
        SETTINGS_FILE.write_text(
            json.dumps(
                {"download_dir": str(self.download_dir), "max_concurrent": self.max_concurrent},
                indent=2,
            ),
            encoding="utf-8",
        )

    def _load_history(self) -> None:
        if not HISTORY_FILE.exists():
            return
        try:
            items = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
            for raw in items:
                job = DownloadJob(**raw)
                # Mark interrupted active jobs from previous server run as failed
                if job.status in (JobStatus.QUEUED, JobStatus.DOWNLOADING, JobStatus.PROCESSING):
                    job.status = JobStatus.FAILED
                    job.error = "Interrupted by server restart"
                self.jobs[job.id] = job
                self.job_order.append(job.id)
        except Exception:
            pass

    def _save_history(self) -> None:
        try:
            data = [self.jobs[jid].model_dump() for jid in self.job_order if jid in self.jobs]
            HISTORY_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except Exception:
            pass

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=200)
        self.subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[dict[str, Any]]) -> None:
        self.subscribers.discard(q)

    def _emit_event(self, event_type: str, payload: Any) -> None:
        if not self.loop:
            return
        message = {"type": event_type, "data": payload}

        def _dispatch() -> None:
            for q in list(self.subscribers):
                try:
                    q.put_nowait(message)
                except asyncio.QueueFull:
                    pass

        self.loop.call_soon_threadsafe(_dispatch)

    def list_jobs(self) -> list[DownloadJob]:
        # Return newest first
        return [self.jobs[jid] for jid in reversed(self.job_order) if jid in self.jobs]

    def get_job(self, job_id: str) -> Optional[DownloadJob]:
        return self.jobs.get(job_id)

    def enqueue_downloads(self, req: StartDownloadRequest) -> list[DownloadJob]:
        if not req.items:
            raise ValueError("No items selected for download.")

        preset = PRESETS_BY_ID.get(req.format_id, PRESETS_BY_ID["best_mp4"])
        base_dir = Path(req.output_dir).expanduser() if req.output_dir else self.download_dir
        if req.playlist_title and req.create_subfolder:
            target_dir = base_dir / sanitize_filename(req.playlist_title)
        else:
            target_dir = base_dir
        target_dir.mkdir(parents=True, exist_ok=True)

        batch_id = uuid.uuid4().hex[:10] if (req.playlist_title or len(req.items) > 1) else None
        now = time.time()
        created_jobs: list[DownloadJob] = []

        for idx, item in enumerate(req.items, start=1):
            job_id = uuid.uuid4().hex[:12]
            job = DownloadJob(
                id=job_id,
                batch_id=batch_id,
                batch_title=req.playlist_title,
                url=item.url,
                title=item.title or "YouTube Video",
                thumbnail=item.thumbnail,
                uploader=item.uploader,
                duration=item.duration,
                playlist_index=item.playlist_index if item.playlist_index is not None else (idx if batch_id else None),
                format_id=preset["id"],
                format_label=preset["label"],
                status=JobStatus.QUEUED,
                progress=0.0,
                created_at=now,
                updated_at=now,
            )
            self.jobs[job_id] = job
            self.job_order.append(job_id)
            self.cancel_flags[job_id] = asyncio.Event()
            created_jobs.append(job)
            self._emit_event("job_updated", job.model_dump())

            self.executor.submit(
                self._run_download_worker,
                job_id,
                target_dir,
                preset,
                req.embed_metadata,
                req.embed_thumbnail,
                req.cookies_txt,
            )

        self._save_history()
        return created_jobs

    def cancel_job(self, job_id: str) -> Optional[DownloadJob]:
        job = self.jobs.get(job_id)
        if not job:
            return None
        flag = self.cancel_flags.get(job_id)
        if flag:
            flag.set()
        if job.status in (JobStatus.QUEUED, JobStatus.DOWNLOADING, JobStatus.PROCESSING):
            job.status = JobStatus.CANCELLED
            job.error = "Cancelled by user"
            job.speed = None
            job.eta = None
            job.updated_at = time.time()
            self._save_history()
            self._emit_event("job_updated", job.model_dump())
        return job

    def retry_job(self, job_id: str, cookies_txt: Optional[str] = None) -> Optional[DownloadJob]:
        job = self.jobs.get(job_id)
        if not job:
            return None
        if job.status in (JobStatus.DOWNLOADING, JobStatus.PROCESSING, JobStatus.QUEUED):
            return job
        preset = PRESETS_BY_ID.get(job.format_id, PRESETS_BY_ID["best_mp4"])
        target_dir = self.download_dir
        if job.batch_title:
            target_dir = self.download_dir / sanitize_filename(job.batch_title)
        target_dir.mkdir(parents=True, exist_ok=True)

        job.status = JobStatus.QUEUED
        job.progress = 0.0
        job.speed = None
        job.eta = None
        job.error = None
        job.updated_at = time.time()
        self.cancel_flags[job_id] = asyncio.Event()
        self._save_history()
        self._emit_event("job_updated", job.model_dump())

        self.executor.submit(
            self._run_download_worker, job_id, target_dir, preset, True, False, cookies_txt
        )
        return job

    def delete_job(self, job_id: str, delete_file: bool = False) -> bool:
        job = self.jobs.get(job_id)
        if not job:
            return False
        if job.status in (JobStatus.QUEUED, JobStatus.DOWNLOADING, JobStatus.PROCESSING):
            self.cancel_job(job_id)
        if delete_file and job.filepath:
            try:
                p = Path(job.filepath)
                if p.exists() and p.is_file():
                    p.unlink()
            except Exception:
                pass
        self.jobs.pop(job_id, None)
        if job_id in self.job_order:
            self.job_order.remove(job_id)
        self.cancel_flags.pop(job_id, None)
        self._save_history()
        self._emit_event("job_deleted", {"id": job_id})
        return True

    def clear_finished(self) -> int:
        to_remove = [
            jid
            for jid, j in self.jobs.items()
            if j.status in (JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED)
        ]
        for jid in to_remove:
            self.jobs.pop(jid, None)
            if jid in self.job_order:
                self.job_order.remove(jid)
            self.cancel_flags.pop(jid, None)
        self._save_history()
        self._emit_event("jobs_cleared", {"ids": to_remove})
        return len(to_remove)

    def _run_download_worker(
        self,
        job_id: str,
        target_dir: Path,
        preset: dict[str, Any],
        embed_metadata: bool,
        embed_thumbnail: bool,
        cookies_txt: Optional[str] = None,
    ) -> None:
        job = self.jobs.get(job_id)
        if not job:
            return
        cancel_flag = self.cancel_flags.get(job_id)
        if cancel_flag and cancel_flag.is_set():
            return

        job.status = JobStatus.DOWNLOADING
        job.updated_at = time.time()
        self._emit_event("job_updated", job.model_dump())

        last_emit = 0.0
        final_filepath: Optional[str] = None

        def progress_hook(d: dict[str, Any]) -> None:
            nonlocal last_emit, final_filepath
            if cancel_flag and cancel_flag.is_set():
                raise DownloadCancelled("Download cancelled by user.")

            status = d.get("status")
            now = time.time()

            if status == "downloading":
                total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                downloaded = d.get("downloaded_bytes") or 0
                pct = (downloaded / total * 100.0) if total > 0 else job.progress
                job.status = JobStatus.DOWNLOADING
                job.progress = round(min(99.5, pct), 1)
                job.speed = d.get("speed")
                job.eta = d.get("eta")
                job.downloaded_bytes = downloaded
                job.total_bytes = total if total > 0 else None
                job.updated_at = now
                if now - last_emit >= 0.25:
                    last_emit = now
                    self._emit_event("job_updated", job.model_dump())
            elif status == "finished":
                if d.get("filename"):
                    final_filepath = d["filename"]
                job.status = JobStatus.PROCESSING
                job.progress = 99.5
                job.speed = None
                job.eta = 0
                job.updated_at = now
                self._emit_event("job_updated", job.model_dump())

        def postprocessor_hook(d: dict[str, Any]) -> None:
            nonlocal final_filepath
            if cancel_flag and cancel_flag.is_set():
                raise DownloadCancelled("Download cancelled by user.")
            if d.get("status") == "finished":
                info_dict = d.get("info_dict") or {}
                if info_dict.get("filepath"):
                    final_filepath = info_dict["filepath"]

        prefix = f"{job.playlist_index:03d} - " if job.playlist_index is not None else ""
        outtmpl = str(target_dir / f"{prefix}%(title).160s [%(id)s].%(ext)s")

        postprocessors: list[dict[str, Any]] = []
        if preset["kind"] == "audio":
            postprocessors.append(
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": preset["audio_codec"],
                    "preferredquality": preset["audio_quality"],
                }
            )
        if embed_metadata:
            postprocessors.append({"key": "FFmpegMetadata", "add_metadata": True})
        if embed_thumbnail and preset["ext"] in ("mp3", "m4a", "mp4"):
            postprocessors.append({"key": "EmbedThumbnail"})

        ydl_opts: dict[str, Any] = {
            **_build_base_ydl_opts(self.ffmpeg_path),
            "format": preset["format_str"],
            "outtmpl": outtmpl,
            "noplaylist": True,
            "noprogress": True,
            "windowsfilenames": True,
            "progress_hooks": [progress_hook],
            "postprocessor_hooks": [postprocessor_hook],
            "postprocessors": postprocessors,
            "retries": 5,
            "fragment_retries": 5,
            "writethumbnail": embed_thumbnail,
        }

        if preset["kind"] == "video" and preset.get("merge_output_format"):
            ydl_opts["merge_output_format"] = preset["merge_output_format"]

        try:
            with _temp_cookies_file(cookies_txt) as temp_cookiefile:
                if temp_cookiefile:
                    ydl_opts["cookiefile"] = temp_cookiefile
                with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                    info = ydl.extract_info(job.url, download=True)
                    if info:
                        job.title = info.get("title") or job.title
                        job.uploader = info.get("uploader") or info.get("channel") or job.uploader
                        job.duration = info.get("duration") or job.duration
                        job.thumbnail = _pick_thumbnail(info) or job.thumbnail

                        # Determine final file path reliably
                        candidates: list[Path] = []
                        if final_filepath:
                            candidates.append(Path(final_filepath))
                        req_downloads = info.get("requested_downloads") or []
                        for rd in req_downloads:
                            if rd.get("filepath"):
                                candidates.append(Path(rd["filepath"]))
                        prepared = Path(ydl.prepare_filename(info))
                        candidates.append(prepared.with_suffix(f".{preset['ext']}"))
                        candidates.append(prepared)

                        for cand in candidates:
                            if cand.exists() and cand.is_file():
                                final_filepath = str(cand)
                                break

            if cancel_flag and cancel_flag.is_set():
                raise DownloadCancelled("Download cancelled by user.")

            job.status = JobStatus.COMPLETED
            job.progress = 100.0
            job.speed = None
            job.eta = None
            if final_filepath and Path(final_filepath).exists():
                p = Path(final_filepath)
                job.filepath = str(p)
                job.filename = p.name
                job.filesize = p.stat().st_size
            job.updated_at = time.time()
        except DownloadCancelled:
            job.status = JobStatus.CANCELLED
            job.error = "Cancelled by user"
            job.speed = None
            job.eta = None
            job.updated_at = time.time()
        except Exception as exc:
            job.status = JobStatus.FAILED
            job.error = str(exc)
            job.speed = None
            job.eta = None
            job.updated_at = time.time()
        finally:
            self._save_history()
            self._emit_event("job_updated", job.model_dump())
