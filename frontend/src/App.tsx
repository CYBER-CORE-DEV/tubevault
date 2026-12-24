import React, { useEffect, useMemo, useState } from "react";
import {
  cancelJob,
  clearFinishedJobs,
  deleteJob,
  fetchDownloads,
  fetchHealth,
  fetchSettings,
  inspectUrl,
  openDownloadFolder,
  retryJob,
  startDownloads,
  updateSettings,
} from "./api";
import {
  ArchiveIcon,
  CheckIcon,
  DownloadIcon,
  FilmIcon,
  FolderIcon,
  ListIcon,
  MusicIcon,
  PlayIcon,
  RefreshIcon,
  SearchIcon,
  SettingsIcon,
  TrashIcon,
  XIcon,
} from "./icons";
import type {
  DownloadJob,
  HealthInfo,
  InspectResponse,
  PlaylistEntry,
} from "./types";
import {
  formatBytes,
  formatDuration,
  formatSpeed,
  formatViews,
  parseSelectionRange,
} from "./utils";

type QueueFilter = "all" | "active" | "completed" | "failed";

export default function App() {
  const [urlInput, setUrlInput] = useState("");
  const [inspecting, setInspecting] = useState(false);
  const [inspectError, setInspectError] = useState<string | null>(null);
  const [inspected, setInspected] = useState<InspectResponse | null>(null);

  // Format & options
  const [selectedFormat, setSelectedFormat] = useState("best_mp4");
  const [embedMetadata, setEmbedMetadata] = useState(true);
  const [embedThumbnail, setEmbedThumbnail] = useState(false);
  const [createSubfolder, setCreateSubfolder] = useState(true);

  // Playlist selection
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [playlistFilter, setPlaylistFilter] = useState("");
  const [rangeExpr, setRangeExpr] = useState("");
  const [startingDownload, setStartingDownload] = useState(false);

  // Queue & SSE
  const [jobs, setJobs] = useState<DownloadJob[]>([]);
  const [queueFilter, setQueueFilter] = useState<QueueFilter>("all");
  const [sseConnected, setSseConnected] = useState(false);

  // Health & Settings
  const [health, setHealth] = useState<HealthInfo | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [downloadDirInput, setDownloadDirInput] = useState("");
  const [maxConcurrentInput, setMaxConcurrentInput] = useState(2);
  const [cookiesTxt, setCookiesTxt] = useState(() => {
    try {
      return sessionStorage.getItem("tubevault_cookies_txt") || "";
    } catch {
      return "";
    }
  });
  const [savingSettings, setSavingSettings] = useState(false);
  const [settingsMsg, setSettingsMsg] = useState<string | null>(null);

  useEffect(() => {
    fetchHealth().then(setHealth).catch(() => {});
    fetchDownloads()
      .then((res) => setJobs(res.jobs))
      .catch(() => {});

    const es = new EventSource("/api/events");
    es.onopen = () => setSseConnected(true);
    es.onerror = () => setSseConnected(false);

    es.addEventListener("snapshot", (e) => {
      try {
        const data = JSON.parse((e as MessageEvent).data);
        if (Array.isArray(data.jobs)) setJobs(data.jobs);
      } catch {
        // ignore
      }
    });

    es.addEventListener("job_updated", (e) => {
      try {
        const updated: DownloadJob = JSON.parse((e as MessageEvent).data);
        setJobs((prev) => {
          const idx = prev.findIndex((j) => j.id === updated.id);
          if (idx === -1) return [updated, ...prev];
          const copy = [...prev];
          copy[idx] = updated;
          return copy;
        });
      } catch {
        // ignore
      }
    });

    es.addEventListener("job_deleted", (e) => {
      try {
        const { id } = JSON.parse((e as MessageEvent).data);
        setJobs((prev) => prev.filter((j) => j.id !== id));
      } catch {
        // ignore
      }
    });

    es.addEventListener("jobs_cleared", (e) => {
      try {
        const { ids } = JSON.parse((e as MessageEvent).data) as { ids: string[] };
        const idSet = new Set(ids);
        setJobs((prev) => prev.filter((j) => !idSet.has(j.id)));
      } catch {
        // ignore
      }
    });

    return () => {
      es.close();
    };
  }, []);

  async function runInspect(targetUrl: string, mode: "auto" | "video" | "playlist") {
    if (!targetUrl.trim()) return;
    setInspecting(true);
    setInspectError(null);
    try {
      const data = await inspectUrl(targetUrl.trim(), mode, cookiesTxt);
      setInspected(data);
      if (data.formats.length > 0) {
        const hasPrev = data.formats.some((f) => f.id === selectedFormat);
        if (!hasPrev) setSelectedFormat(data.formats[0].id);
      }
      if (data.media_type === "playlist") {
        setSelectedIds(new Set(data.entries.map((entry) => entry.id)));
        setPlaylistFilter("");
        setRangeExpr("");
      }
    } catch (err) {
      setInspectError(err instanceof Error ? err.message : "Failed to inspect URL");
    } finally {
      setInspecting(false);
    }
  }

  function handleInspectSubmit(e: React.FormEvent) {
    e.preventDefault();
    runInspect(urlInput, "auto");
  }

  const filteredEntries: PlaylistEntry[] = useMemo(() => {
    if (!inspected || inspected.media_type !== "playlist") return [];
    const q = playlistFilter.trim().toLowerCase();
    if (!q) return inspected.entries;
    return inspected.entries.filter(
      (entry) =>
        entry.title.toLowerCase().includes(q) ||
        (entry.uploader || "").toLowerCase().includes(q) ||
        String(entry.index).includes(q)
    );
  }, [inspected, playlistFilter]);

  function toggleEntry(id: string) {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function selectAllVisible() {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      filteredEntries.forEach((e) => next.add(e.id));
      return next;
    });
  }

  function clearVisible() {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      filteredEntries.forEach((e) => next.delete(e.id));
      return next;
    });
  }

  function applyRangeSelection() {
    if (!inspected) return;
    const indices = parseSelectionRange(rangeExpr, inspected.entries.length);
    if (indices.size === 0) return;
    const next = new Set<string>();
    inspected.entries.forEach((entry) => {
      if (indices.has(entry.index)) next.add(entry.id);
    });
    setSelectedIds(next);
  }

  async function handleStartDownload() {
    if (!inspected) return;
    setStartingDownload(true);
    setInspectError(null);
    try {
      if (inspected.media_type === "video") {
        await startDownloads({
          items: [
            {
              url: inspected.url,
              title: inspected.title,
              thumbnail: inspected.thumbnail,
              duration: inspected.duration,
              uploader: inspected.uploader,
            },
          ],
          format_id: selectedFormat,
          embed_metadata: embedMetadata,
          embed_thumbnail: embedThumbnail,
          ...(cookiesTxt.trim() ? { cookies_txt: cookiesTxt.trim() } : {}),
        });
      } else {
        const chosen = inspected.entries.filter((entry) => selectedIds.has(entry.id));
        if (chosen.length === 0) {
          setInspectError("Select at least one playlist video to download.");
          return;
        }
        await startDownloads({
          items: chosen.map((entry) => ({
            url: entry.url,
            title: entry.title,
            thumbnail: entry.thumbnail,
            duration: entry.duration,
            uploader: entry.uploader,
            playlist_index: entry.index,
          })),
          format_id: selectedFormat,
          playlist_title: inspected.title,
          create_subfolder: createSubfolder,
          embed_metadata: embedMetadata,
          embed_thumbnail: embedThumbnail,
          ...(cookiesTxt.trim() ? { cookies_txt: cookiesTxt.trim() } : {}),
        });
      }
    } catch (err) {
      setInspectError(err instanceof Error ? err.message : "Could not start download");
    } finally {
      setStartingDownload(false);
    }
  }

  async function openSettingsModal() {
    setSettingsMsg(null);
    setSettingsOpen(true);
    try {
      const s = await fetchSettings();
      setDownloadDirInput(s.download_dir);
      setMaxConcurrentInput(s.max_concurrent);
    } catch {
      // ignore
    }
  }

  async function handleSaveSettings(e: React.FormEvent) {
    e.preventDefault();
    setSavingSettings(true);
    setSettingsMsg(null);
    try {
      try {
        if (cookiesTxt.trim()) {
          sessionStorage.setItem("tubevault_cookies_txt", cookiesTxt.trim());
        } else {
          sessionStorage.removeItem("tubevault_cookies_txt");
        }
      } catch {
        // ignore storage errors
      }
      const saved = await updateSettings({
        download_dir: downloadDirInput,
        max_concurrent: maxConcurrentInput,
      });
      setHealth((h) =>
        h
          ? {
              ...h,
              download_dir: saved.download_dir,
              max_concurrent: saved.max_concurrent,
            }
          : h
      );
      setSettingsMsg("Settings saved.");
      setTimeout(() => setSettingsOpen(false), 500);
    } catch (err) {
      setSettingsMsg(err instanceof Error ? err.message : "Failed to save settings");
    } finally {
      setSavingSettings(false);
    }
  }

  const filteredJobs = useMemo(() => {
    return jobs.filter((job) => {
      if (queueFilter === "active") {
        return (
          job.status === "queued" ||
          job.status === "downloading" ||
          job.status === "processing"
        );
      }
      if (queueFilter === "completed") return job.status === "completed";
      if (queueFilter === "failed") {
        return job.status === "failed" || job.status === "cancelled";
      }
      return true;
    });
  }, [jobs, queueFilter]);

  // Group batch jobs together in display order while preserving standalone jobs
  const groupedDisplay = useMemo(() => {
    const blocks: Array<
      | { kind: "single"; job: DownloadJob }
      | { kind: "batch"; batchId: string; title: string; jobs: DownloadJob[] }
    > = [];
    const seenBatches = new Map<string, { kind: "batch"; batchId: string; title: string; jobs: DownloadJob[] }>();

    for (const job of filteredJobs) {
      if (job.batch_id) {
        let group = seenBatches.get(job.batch_id);
        if (!group) {
          group = {
            kind: "batch",
            batchId: job.batch_id,
            title: job.batch_title || "Playlist Batch",
            jobs: [],
          };
          seenBatches.set(job.batch_id, group);
          blocks.push(group);
        }
        group.jobs.push(job);
      } else {
        blocks.push({ kind: "single", job });
      }
    }
    return blocks;
  }, [filteredJobs]);

  const counts = useMemo(() => {
    let active = 0;
    let completed = 0;
    let failed = 0;
    for (const j of jobs) {
      if (j.status === "queued" || j.status === "downloading" || j.status === "processing") {
        active += 1;
      } else if (j.status === "completed") {
        completed += 1;
      } else {
        failed += 1;
      }
    }
    return { all: jobs.length, active, completed, failed };
  }, [jobs]);

  const renderJobCard = (job: DownloadJob) => {
    const isActive =
      job.status === "queued" ||
      job.status === "downloading" ||
      job.status === "processing";
    const isFailed = job.status === "failed" || job.status === "cancelled";

    return (
      <div className="job-card" key={job.id}>
        <img
          className="job-thumb"
          src={job.thumbnail || "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='160' height='90'/%3E"}
          alt={job.title}
        />
        <div className="job-main">
          <div className="job-title-row">
            {job.playlist_index != null && (
              <span className="format-ext">#{job.playlist_index}</span>
            )}
            <span className="job-title" title={job.title}>
              {job.title}
            </span>
            <span className={`status-badge status-${job.status}`}>
              {job.status === "processing" ? "merging" : job.status}
            </span>
          </div>

          <div className="progress-track">
            <div
              className={`progress-fill ${
                job.status === "processing"
                  ? "processing"
                  : isFailed
                  ? "failed"
                  : ""
              }`}
              style={{ width: `${Math.max(0, Math.min(100, job.progress))}%` }}
            />
          </div>

          <div className="job-sub">
            <span>{job.format_label}</span>
            <span>{job.progress.toFixed(1)}%</span>
            {job.speed ? <span>{formatSpeed(job.speed)}</span> : null}
            {job.eta != null && isActive ? <span>ETA {formatDuration(job.eta)}</span> : null}
            {job.downloaded_bytes && job.total_bytes && isActive ? (
              <span>
                {formatBytes(job.downloaded_bytes)} / {formatBytes(job.total_bytes)}
              </span>
            ) : null}
            {job.filesize ? <span>{formatBytes(job.filesize)}</span> : null}
            {job.filename ? <span title={job.filepath || job.filename}>{job.filename}</span> : null}
          </div>

          {job.error && (
            <div className="job-error">
              <div>{job.error}</div>
              {/not a bot|cookies/i.test(job.error) && (
                <div style={{ marginTop: 6 }}>
                  <button
                    type="button"
                    className="btn btn-sm btn-secondary"
                    onClick={openSettingsModal}
                  >
                    <SettingsIcon size={14} /> Attach cookies.txt in Settings
                  </button>
                </div>
              )}
            </div>
          )}
        </div>

        <div className="job-actions">
          {isActive && (
            <button
              className="btn btn-sm"
              onClick={() => cancelJob(job.id)}
              title="Cancel download"
            >
              <XIcon /> Cancel
            </button>
          )}
          {job.status === "completed" && job.filepath && (
            <>
              <a
                className="btn btn-sm btn-secondary"
                href={`/api/downloads/${job.id}/file`}
                download
                title="Download file in browser"
              >
                <DownloadIcon size={15} /> Save
              </a>
              {!health?.public_mode && (
                <button
                  className="btn btn-sm"
                  onClick={() => openDownloadFolder(job.id)}
                  title="Open containing folder"
                >
                  <FolderIcon size={15} />
                </button>
              )}
            </>
          )}
          {isFailed && (
            <button
              className="btn btn-sm btn-secondary"
              onClick={() => retryJob(job.id, cookiesTxt)}
              title="Retry download"
            >
              <RefreshIcon /> Retry
            </button>
          )}
          <button
            className="btn btn-sm btn-icon"
            onClick={() => deleteJob(job.id, false)}
            title="Remove from list"
          >
            <TrashIcon />
          </button>
        </div>
      </div>
    );
  };

  return (
    <div className="app-shell">
      {/* Header */}
      <header className="topbar">
        <div className="brand">
          <div className="brand-icon">
            <PlayIcon size={20} />
          </div>
          <div>
            <h1 className="brand-title">TubeVault</h1>
            <p className="brand-sub">YouTube Video &amp; Playlist Downloader</p>
          </div>
        </div>

        <div className="topbar-actions">
          <span className={`pill ${health?.ffmpeg_available ? "ok" : "warn"}`}>
            {health?.ffmpeg_available ? "FFmpeg Ready" : "FFmpeg Missing"}
          </span>
          <span className={`pill ${sseConnected ? "ok" : ""}`}>
            {sseConnected ? "Live Sync" : "Connecting..."}
          </span>
          {!health?.public_mode && (
            <button
              className="btn btn-sm"
              onClick={() => openDownloadFolder()}
              title={health?.download_dir || "Open downloads folder"}
            >
              <FolderIcon size={15} /> Folder
            </button>
          )}
          <button className="btn btn-sm" onClick={openSettingsModal}>
            <SettingsIcon size={15} /> Settings
          </button>
        </div>
      </header>

      {/* URL Input Card */}
      <section className="card">
        <form className="url-form" onSubmit={handleInspectSubmit}>
          <div className="url-input-wrap">
            <span className="url-input-icon">
              <SearchIcon size={18} />
            </span>
            <input
              type="url"
              className="url-input"
              placeholder="Paste a YouTube video or playlist URL (e.g. https://www.youtube.com/watch?v=... or /playlist?list=...)"
              value={urlInput}
              onChange={(e) => setUrlInput(e.target.value)}
              required
            />
            {urlInput && (
              <button
                type="button"
                className="clear-input-btn"
                onClick={() => setUrlInput("")}
                title="Clear URL"
              >
                <XIcon />
              </button>
            )}
          </div>
          <button
            type="submit"
            className="btn btn-primary"
            disabled={inspecting || !urlInput.trim()}
          >
            {inspecting ? (
              <>
                <span className="spinner" /> Analyzing...
              </>
            ) : (
              <>
                <SearchIcon size={16} /> Analyze URL
              </>
            )}
          </button>
        </form>

        <div className="mode-row">
          <span className="hint-text">
            Supports individual YouTube videos, Shorts, and full playlists with batch selection.
          </span>
          {!health?.public_mode && health?.download_dir && (
            <span className="hint-text">
              Saving to: <code>{health.download_dir}</code>
            </span>
          )}
        </div>

        {inspected?.has_playlist_context && (
          <div className="context-banner">
            <span>
              {inspected.media_type === "video"
                ? "This video link also contains a playlist ID. Want to download multiple videos from the playlist?"
                : "Viewing full playlist. You can also inspect just the single video."}
            </span>
            <div style={{ display: "flex", gap: 8 }}>
              {inspected.media_type === "video" && inspected.playlist_url && (
                <button
                  type="button"
                  className="btn btn-sm btn-secondary"
                  disabled={inspecting}
                  onClick={() => runInspect(inspected.playlist_url!, "playlist")}
                >
                  <ListIcon size={15} /> Load Full Playlist
                </button>
              )}
              {inspected.media_type === "playlist" && (
                <button
                  type="button"
                  className="btn btn-sm btn-secondary"
                  disabled={inspecting}
                  onClick={() => runInspect(urlInput, "video")}
                >
                  <FilmIcon size={15} /> Load Single Video
                </button>
              )}
            </div>
          </div>
        )}

        {inspectError && (
          <div className="error-banner">
            <div>{inspectError}</div>
            {/not a bot|cookies/i.test(inspectError) && (
              <div style={{ marginTop: 8 }}>
                <button
                  type="button"
                  className="btn btn-sm btn-secondary"
                  onClick={openSettingsModal}
                >
                  <SettingsIcon size={14} /> Attach cookies.txt in Settings
                </button>
              </div>
            )}
          </div>
        )}
      </section>

      {/* Inspected Media Preview */}
      {inspected && (
        <section className="card">
          <div className="preview-header">
            <div className="thumb-wrap">
              {inspected.thumbnail && (
                <img src={inspected.thumbnail} alt={inspected.title} />
              )}
              {inspected.media_type === "video" && inspected.duration ? (
                <span className="duration-badge">
                  {formatDuration(inspected.duration)}
                </span>
              ) : null}
              {inspected.media_type === "playlist" ? (
                <span className="duration-badge">
                  {inspected.entry_count} videos
                </span>
              ) : null}
            </div>

            <div>
              <span
                className={`media-badge ${
                  inspected.media_type === "playlist" ? "playlist" : ""
                }`}
              >
                {inspected.media_type === "playlist" ? (
                  <>
                    <ListIcon size={14} /> Playlist
                  </>
                ) : (
                  <>
                    <FilmIcon size={14} /> Video
                  </>
                )}
              </span>
              <h2 className="media-title">{inspected.title}</h2>
              <div className="media-meta">
                {inspected.uploader && <span>Channel: {inspected.uploader}</span>}
                {inspected.view_count != null && (
                  <span>{formatViews(inspected.view_count)}</span>
                )}
                {inspected.media_type === "playlist" && (
                  <span>{inspected.entry_count} downloadable items</span>
                )}
              </div>
              {inspected.description && (
                <p className="media-desc">{inspected.description}</p>
              )}
            </div>
          </div>

          {/* Format Selection */}
          <div className="section-label">Choose Format &amp; Quality</div>
          <div className="format-grid">
            {inspected.formats.map((fmt) => {
              const active = selectedFormat === fmt.id;
              return (
                <button
                  type="button"
                  key={fmt.id}
                  className={`format-card ${active ? "selected" : ""}`}
                  onClick={() => setSelectedFormat(fmt.id)}
                >
                  <div className="format-top">
                    <span className="format-name">{fmt.label}</span>
                    <span className="format-ext">{fmt.ext}</span>
                  </div>
                  <div className="format-sub">
                    <span>
                      {fmt.kind === "audio" ? (
                        <MusicIcon size={12} />
                      ) : (
                        <FilmIcon size={12} />
                      )}{" "}
                      {fmt.description}
                    </span>
                    {fmt.filesize_approx ? (
                      <span>~{formatBytes(fmt.filesize_approx)}</span>
                    ) : null}
                  </div>
                </button>
              );
            })}
          </div>

          {/* Playlist Entries */}
          {inspected.media_type === "playlist" && (
            <>
              <div className="playlist-toolbar">
                <div className="playlist-tools-left">
                  <input
                    type="text"
                    className="mini-input"
                    placeholder="Filter playlist videos..."
                    value={playlistFilter}
                    onChange={(e) => setPlaylistFilter(e.target.value)}
                  />
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={selectAllVisible}
                  >
                    <CheckIcon size={14} /> Select All
                  </button>
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={clearVisible}
                  >
                    Clear
                  </button>
                </div>

                <div className="playlist-tools-right">
                  <input
                    type="text"
                    className="mini-input"
                    style={{ width: 135 }}
                    placeholder="Range e.g. 1-5,8"
                    value={rangeExpr}
                    onChange={(e) => setRangeExpr(e.target.value)}
                  />
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={applyRangeSelection}
                  >
                    Apply Range
                  </button>
                  <span className="pill">
                    {selectedIds.size} / {inspected.entries.length} selected
                  </span>
                </div>
              </div>

              <div className="playlist-list">
                {filteredEntries.map((entry) => {
                  const checked = selectedIds.has(entry.id);
                  return (
                    <div
                      key={`${entry.index}-${entry.id}`}
                      className={`playlist-item ${checked ? "checked" : ""}`}
                      onClick={() => toggleEntry(entry.id)}
                    >
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => {}}
                        onClick={(e) => {
                          e.stopPropagation();
                          toggleEntry(entry.id);
                        }}
                      />
                      <span className="playlist-index">#{entry.index}</span>
                      {entry.thumbnail && (
                        <img
                          className="playlist-thumb"
                          src={entry.thumbnail}
                          alt={entry.title}
                          loading="lazy"
                        />
                      )}
                      <div className="playlist-info">
                        <div className="playlist-item-title">{entry.title}</div>
                        <div className="playlist-item-meta">
                          {entry.uploader || inspected.uploader || "YouTube"} •{" "}
                          {formatDuration(entry.duration)}
                        </div>
                      </div>
                    </div>
                  );
                })}
                {filteredEntries.length === 0 && (
                  <div className="empty-state">
                    No playlist items match "{playlistFilter}".
                  </div>
                )}
              </div>
            </>
          )}

          {/* Options & Download CTA */}
          <div className="options-bar">
            <div className="checkbox-group">
              {inspected.media_type === "playlist" && (
                <label className="toggle-label">
                  <input
                    type="checkbox"
                    checked={createSubfolder}
                    onChange={(e) => setCreateSubfolder(e.target.checked)}
                  />
                  Create playlist subfolder
                </label>
              )}
              <label className="toggle-label">
                <input
                  type="checkbox"
                  checked={embedMetadata}
                  onChange={(e) => setEmbedMetadata(e.target.checked)}
                />
                Embed metadata tags
              </label>
              <label className="toggle-label">
                <input
                  type="checkbox"
                  checked={embedThumbnail}
                  onChange={(e) => setEmbedThumbnail(e.target.checked)}
                />
                Embed thumbnail art
              </label>
            </div>

            <button
              type="button"
              className="btn btn-primary"
              disabled={
                startingDownload ||
                (inspected.media_type === "playlist" && selectedIds.size === 0)
              }
              onClick={handleStartDownload}
            >
              <DownloadIcon size={17} />
              {startingDownload
                ? "Queuing..."
                : inspected.media_type === "playlist"
                ? `Download Selected (${selectedIds.size})`
                : "Download Video"}
            </button>
          </div>
        </section>
      )}

      {/* Download Queue & History */}
      <section className="card">
        <div className="queue-header">
          <h2 className="queue-title">
            Downloads
            <span className="pill">{counts.all}</span>
          </h2>

          <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
            <div className="filter-tabs">
              {(
                [
                  ["all", `All (${counts.all})`],
                  ["active", `Active (${counts.active})`],
                  ["completed", `Completed (${counts.completed})`],
                  ["failed", `Failed (${counts.failed})`],
                ] as const
              ).map(([key, label]) => (
                <button
                  key={key}
                  className={`tab-btn ${queueFilter === key ? "active" : ""}`}
                  onClick={() => setQueueFilter(key)}
                >
                  {label}
                </button>
              ))}
            </div>

            {counts.completed + counts.failed > 0 && (
              <button
                className="btn btn-sm"
                onClick={() => clearFinishedJobs()}
                title="Clear completed and failed items from history"
              >
                <TrashIcon /> Clear Finished
              </button>
            )}
          </div>
        </div>

        {groupedDisplay.length === 0 ? (
          <div className="empty-state">
            No downloads yet. Paste a YouTube video or playlist link above to get started.
          </div>
        ) : (
          <div className="job-list">
            {groupedDisplay.map((block) => {
              if (block.kind === "single") {
                return renderJobCard(block.job);
              }
              const doneCount = block.jobs.filter((j) => j.status === "completed").length;
              return (
                <div className="batch-group" key={block.batchId}>
                  <div className="batch-header">
                    <div className="batch-title-wrap">
                      <ListIcon size={16} />
                      <span>{block.title}</span>
                      <span className="pill">
                        {doneCount} / {block.jobs.length} completed
                      </span>
                    </div>
                    {doneCount > 0 && (
                      <a
                        className="btn btn-sm btn-secondary"
                        href={`/api/batches/${block.batchId}/zip`}
                        download
                      >
                        <ArchiveIcon /> Download ZIP ({doneCount})
                      </a>
                    )}
                  </div>
                  <div className="job-list">
                    {block.jobs.map((job) => renderJobCard(job))}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>

      {/* Settings Modal */}
      {settingsOpen && (
        <div className="modal-backdrop" onClick={() => setSettingsOpen(false)}>
          <div className="modal-card" onClick={(e) => e.stopPropagation()}>
            <div className="modal-header">
              <h3>Downloader Settings</h3>
              <button
                className="btn btn-sm btn-icon"
                onClick={() => setSettingsOpen(false)}
              >
                <XIcon />
              </button>
            </div>
            <form onSubmit={handleSaveSettings}>
              {!health?.public_mode && (
                <div className="field">
                  <label>Download Folder Path</label>
                  <input
                    type="text"
                    value={downloadDirInput}
                    onChange={(e) => setDownloadDirInput(e.target.value)}
                    required
                  />
                </div>
              )}
              <div className="field">
                <label>Max Concurrent Downloads</label>
                <select
                  value={maxConcurrentInput}
                  onChange={(e) => setMaxConcurrentInput(Number(e.target.value))}
                >
                  <option value={1}>1 (Sequential)</option>
                  <option value={2}>2 (Recommended)</option>
                  <option value={3}>3</option>
                  <option value={4}>4</option>
                  <option value={5}>5</option>
                </select>
              </div>
              <div className="field">
                <label>YouTube Cookies (cookies.txt — Optional)</label>
                <input
                  type="file"
                  accept=".txt"
                  style={{ marginBottom: 8 }}
                  onChange={(e) => {
                    const file = e.target.files?.[0];
                    if (!file) return;
                    file.text().then((txt) => setCookiesTxt(txt));
                  }}
                />
                <textarea
                  rows={4}
                  placeholder="# Netscape HTTP Cookie File..."
                  value={cookiesTxt}
                  onChange={(e) => setCookiesTxt(e.target.value)}
                />
                <div className="hint-text" style={{ marginTop: 5 }}>
                  Stored only in this browser tab's session and sent per request when YouTube asks for sign-in on cloud IPs.
                </div>
              </div>
              {settingsMsg && (
                <div
                  className="hint-text"
                  style={{ marginBottom: 12, color: "#93c5fd" }}
                >
                  {settingsMsg}
                </div>
              )}
              <div style={{ display: "flex", justifyContent: "flex-end", gap: 10 }}>
                <button
                  type="button"
                  className="btn"
                  onClick={() => setSettingsOpen(false)}
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="btn btn-primary"
                  disabled={savingSettings}
                >
                  {savingSettings ? "Saving..." : "Save Settings"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
