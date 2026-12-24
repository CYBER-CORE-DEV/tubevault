import type {
  DownloadJob,
  HealthInfo,
  InspectResponse,
  SettingsPayload,
} from "./types";

async function request<T>(url: string, options?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(options?.headers || {}) },
    ...options,
  });
  if (!res.ok) {
    let message = `Request failed (${res.status})`;
    try {
      const body = await res.json();
      if (body?.detail) message = body.detail;
    } catch {
      // ignore parse failure
    }
    throw new Error(message);
  }
  return res.json() as Promise<T>;
}

export function fetchHealth(): Promise<HealthInfo> {
  return request<HealthInfo>("/api/health");
}

export function fetchSettings(): Promise<SettingsPayload> {
  return request<SettingsPayload>("/api/settings");
}

export function updateSettings(payload: SettingsPayload): Promise<SettingsPayload> {
  return request<SettingsPayload>("/api/settings", {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function inspectUrl(
  url: string,
  mode: "auto" | "video" | "playlist" = "auto",
  cookiesTxt?: string
): Promise<InspectResponse> {
  return request<InspectResponse>("/api/inspect", {
    method: "POST",
    body: JSON.stringify({
      url,
      mode,
      ...(cookiesTxt?.trim() ? { cookies_txt: cookiesTxt.trim() } : {}),
    }),
  });
}

export interface StartDownloadPayload {
  items: {
    url: string;
    title?: string | null;
    thumbnail?: string | null;
    duration?: number | null;
    uploader?: string | null;
    playlist_index?: number | null;
  }[];
  format_id: string;
  playlist_title?: string | null;
  create_subfolder?: boolean;
  embed_metadata?: boolean;
  embed_thumbnail?: boolean;
  cookies_txt?: string;
}

export function startDownloads(
  payload: StartDownloadPayload
): Promise<{ jobs: DownloadJob[] }> {
  return request<{ jobs: DownloadJob[] }>("/api/downloads", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function fetchDownloads(): Promise<{ jobs: DownloadJob[] }> {
  return request<{ jobs: DownloadJob[] }>("/api/downloads");
}

export function cancelJob(jobId: string): Promise<{ job: DownloadJob }> {
  return request<{ job: DownloadJob }>(`/api/downloads/${jobId}/cancel`, {
    method: "POST",
  });
}

export function retryJob(
  jobId: string,
  cookiesTxt?: string
): Promise<{ job: DownloadJob }> {
  return request<{ job: DownloadJob }>(`/api/downloads/${jobId}/retry`, {
    method: "POST",
    body: JSON.stringify(
      cookiesTxt?.trim() ? { cookies_txt: cookiesTxt.trim() } : {}
    ),
  });
}

export function deleteJob(jobId: string, deleteFile = false): Promise<{ deleted: boolean }> {
  return request<{ deleted: boolean }>(
    `/api/downloads/${jobId}?delete_file=${deleteFile ? "true" : "false"}`,
    { method: "DELETE" }
  );
}

export function clearFinishedJobs(): Promise<{ cleared: number }> {
  return request<{ cleared: number }>("/api/downloads/clear", {
    method: "POST",
  });
}

export function openDownloadFolder(jobId?: string): Promise<{ opened: string }> {
  const qs = jobId ? `?job_id=${encodeURIComponent(jobId)}` : "";
  return request<{ opened: string }>(`/api/open-folder${qs}`, {
    method: "POST",
  });
}
