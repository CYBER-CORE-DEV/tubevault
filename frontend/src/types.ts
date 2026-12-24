export type MediaType = "video" | "playlist";

export interface FormatOption {
  id: string;
  label: string;
  description: string;
  ext: string;
  kind: "video" | "audio";
  resolution?: number | null;
  filesize_approx?: number | null;
}

export interface PlaylistEntry {
  index: number;
  id: string;
  title: string;
  url: string;
  duration?: number | null;
  uploader?: string | null;
  thumbnail?: string | null;
}

export interface InspectResponse {
  media_type: MediaType;
  url: string;
  id: string;
  title: string;
  uploader?: string | null;
  thumbnail?: string | null;
  duration?: number | null;
  view_count?: number | null;
  upload_date?: string | null;
  description?: string | null;
  formats: FormatOption[];
  entries: PlaylistEntry[];
  entry_count: number;
  has_playlist_context: boolean;
  playlist_url?: string | null;
}

export type JobStatus =
  | "queued"
  | "downloading"
  | "processing"
  | "completed"
  | "failed"
  | "cancelled";

export interface DownloadJob {
  id: string;
  batch_id?: string | null;
  batch_title?: string | null;
  url: string;
  title: string;
  thumbnail?: string | null;
  uploader?: string | null;
  duration?: number | null;
  playlist_index?: number | null;
  format_id: string;
  format_label: string;
  status: JobStatus;
  progress: number;
  speed?: number | null;
  eta?: number | null;
  downloaded_bytes?: number | null;
  total_bytes?: number | null;
  filename?: string | null;
  filepath?: string | null;
  filesize?: number | null;
  error?: string | null;
  created_at: number;
  updated_at: number;
}

export interface HealthInfo {
  status: string;
  ffmpeg_available: boolean;
  download_dir: string;
  max_concurrent: number;
  public_mode?: boolean;
}

export interface SettingsPayload {
  download_dir: string;
  max_concurrent: number;
}
