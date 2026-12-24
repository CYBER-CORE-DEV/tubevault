from __future__ import annotations

from enum import Enum
from typing import Optional
from pydantic import BaseModel, Field


class MediaType(str, Enum):
    VIDEO = "video"
    PLAYLIST = "playlist"


class FormatOption(BaseModel):
    id: str
    label: str
    description: str
    ext: str
    kind: str  # "video" | "audio"
    resolution: Optional[int] = None
    filesize_approx: Optional[int] = None


class PlaylistEntry(BaseModel):
    index: int
    id: str
    title: str
    url: str
    duration: Optional[float] = None
    uploader: Optional[str] = None
    thumbnail: Optional[str] = None


class InspectRequest(BaseModel):
    url: str
    mode: str = Field(default="auto", description="'auto', 'video', or 'playlist'")
    cookies_txt: Optional[str] = None


class InspectResponse(BaseModel):
    media_type: MediaType
    url: str
    id: str
    title: str
    uploader: Optional[str] = None
    thumbnail: Optional[str] = None
    duration: Optional[float] = None
    view_count: Optional[int] = None
    upload_date: Optional[str] = None
    description: Optional[str] = None
    formats: list[FormatOption] = []
    entries: list[PlaylistEntry] = []
    entry_count: int = 0
    has_playlist_context: bool = False
    playlist_url: Optional[str] = None


class DownloadItemInput(BaseModel):
    url: str
    title: Optional[str] = None
    thumbnail: Optional[str] = None
    duration: Optional[float] = None
    uploader: Optional[str] = None
    playlist_index: Optional[int] = None


class StartDownloadRequest(BaseModel):
    items: list[DownloadItemInput]
    format_id: str = "best_mp4"
    output_dir: Optional[str] = None
    playlist_title: Optional[str] = None
    create_subfolder: bool = True
    embed_metadata: bool = True
    embed_thumbnail: bool = False
    cookies_txt: Optional[str] = None


class RetryRequest(BaseModel):
    cookies_txt: Optional[str] = None


class JobStatus(str, Enum):
    QUEUED = "queued"
    DOWNLOADING = "downloading"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class DownloadJob(BaseModel):
    id: str
    batch_id: Optional[str] = None
    batch_title: Optional[str] = None
    url: str
    title: str
    thumbnail: Optional[str] = None
    uploader: Optional[str] = None
    duration: Optional[float] = None
    playlist_index: Optional[int] = None
    format_id: str
    format_label: str
    status: JobStatus = JobStatus.QUEUED
    progress: float = 0.0
    speed: Optional[float] = None
    eta: Optional[int] = None
    downloaded_bytes: Optional[int] = None
    total_bytes: Optional[int] = None
    filename: Optional[str] = None
    filepath: Optional[str] = None
    filesize: Optional[int] = None
    error: Optional[str] = None
    created_at: float
    updated_at: float


class SettingsPayload(BaseModel):
    download_dir: str
    max_concurrent: int = Field(default=2, ge=1, le=5)
