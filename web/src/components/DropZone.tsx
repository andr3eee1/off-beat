"use client";

import { useEffect, useMemo, useState, type DragEvent } from "react";
import StepMark from "./StepMark";

interface Props {
  name: string;
  step: number;
  art: "wave" | "photos";
  title: string;
  hint: string;
  accept: string;
  multiple?: boolean;
  // A single picked file can also be taken out again, for optional uploads.
  removable?: boolean;
  files: File[];
  onFiles: (files: File[]) => void;
}

// Matches a dropped file against an `accept` string (extensions and mime types),
// since drag and drop skips the input's own filter.
function accepts(file: File, accept: string): boolean {
  const name = file.name.toLowerCase();
  return accept
    .split(",")
    .map((s) => s.trim().toLowerCase())
    .some((rule) =>
      rule.startsWith(".")
        ? name.endsWith(rule)
        : rule.endsWith("/*")
          ? file.type.startsWith(rule.slice(0, -1))
          : file.type === rule,
    );
}

// Bar heights for the track zone's waveform drawing: fixed, so it never
// changes between renders.
const WAVE = Array.from({ length: 56 }, (_, i) =>
  Math.round(18 + 82 * Math.abs(Math.sin(i * 0.71) * Math.cos(i * 0.19 + 0.4))),
);

// Same file picked twice (from two rounds of picking) counts once.
function fileKey(f: File): string {
  return `${f.name}:${f.size}:${f.lastModified}`;
}

function formatSize(bytes: number): string {
  if (bytes >= 1_000_000) return `${(bytes / 1_000_000).toFixed(1)} MB`;
  return `${Math.max(1, Math.round(bytes / 1000))} KB`;
}

export default function DropZone({
  name,
  step,
  art,
  title,
  hint,
  accept,
  multiple = false,
  removable = false,
  files,
  onFiles,
}: Props) {
  const [over, setOver] = useState(false);
  const [rejected, setRejected] = useState(0);

  // Thumbnails for images; object URLs are released when the files change.
  const previews = useMemo(
    () =>
      files.map((f) => ({
        file: f,
        url: f.type.startsWith("image/") ? URL.createObjectURL(f) : null,
      })),
    [files],
  );
  useEffect(
    () => () => {
      for (const p of previews) if (p.url) URL.revokeObjectURL(p.url);
    },
    [previews],
  );

  function take(list: FileList | null) {
    const all = Array.from(list ?? []);
    const ok = all.filter((f) => accepts(f, accept));
    setRejected(all.length - ok.length);
    if (ok.length === 0) return;
    if (!multiple) {
      onFiles(ok.slice(0, 1));
      return;
    }
    // Photos and clips add up over several rounds instead of replacing.
    const seen = new Set(files.map(fileKey));
    const added = ok.filter((f) => {
      const k = fileKey(f);
      if (seen.has(k)) return false;
      seen.add(k);
      return true;
    });
    if (added.length) onFiles([...files, ...added]);
  }

  function remove(key: string) {
    onFiles(files.filter((f) => fileKey(f) !== key));
  }

  function onDrop(e: DragEvent<HTMLDivElement>) {
    e.preventDefault();
    setOver(false);
    take(e.dataTransfer.files);
  }

  const filled = files.length > 0;
  const cls = ["drop", over ? "drop-over" : "", filled ? "drop-filled" : ""]
    .filter(Boolean)
    .join(" ");

  return (
    <div
      className={cls}
      onDragOver={(e) => {
        e.preventDefault();
        setOver(true);
      }}
      onDragLeave={() => setOver(false)}
      onDrop={onDrop}
    >
      {/* The whole zone takes drops; only this label opens the picker, so the
          remove buttons below never open it. */}
      <label className="drop-pick">
      <input
        className="visually-hidden"
        type="file"
        name={name}
        accept={accept}
        multiple={multiple}
        onChange={(e) => {
          take(e.target.files);
          // Cleared, so picking the same file again after removing it works.
          e.target.value = "";
        }}
      />
      <span className="drop-head">
        <StepMark n={step} />
        <span className="drop-title">{title}</span>
      </span>

      {art === "wave" && (
        <span className="drop-wave" aria-hidden="true">
          {WAVE.map((h, i) => (
            <i key={i} style={{ height: `${h}%` }} />
          ))}
        </span>
      )}
      {art === "photos" && !filled && (
        <span className="drop-polaroids" aria-hidden="true">
          <i />
          <i />
          <i />
        </span>
      )}

      {!filled && <span className="drop-hint">{hint}</span>}

      {filled && !multiple && (
        <span className="drop-file">
          {previews[0]?.url && (
            // eslint-disable-next-line @next/next/no-img-element
            <img className="drop-file-thumb" src={previews[0].url} alt="" />
          )}
          <span className="drop-file-text">
            <span className="drop-file-name">{files[0].name}</span>
            <span className="drop-file-size">{formatSize(files[0].size)}</span>
          </span>
        </span>
      )}

      <span className="drop-action">
        {filled
          ? multiple
            ? "Click or drop to add more"
            : "Click or drop to replace"
          : "Click to browse or drop here"}
      </span>
      </label>

      {filled && !multiple && removable && (
        <p className="drop-count">
          <button type="button" className="drop-clear" aria-label={`Remove ${files[0].name}`} onClick={() => onFiles([])}>
            Remove
          </button>
        </p>
      )}
      {filled && multiple && (
        <div className="drop-picked">
          <ul className="drop-thumbs" aria-label={`${title}: ${files.length} file${files.length === 1 ? "" : "s"}`}>
            {previews.map(({ file, url }) => {
              const key = fileKey(file);
              return (
                <li key={key} className="drop-thumb" title={file.name}>
                  {url ? (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img src={url} alt="" />
                  ) : (
                    <span className="drop-thumb-video">Video</span>
                  )}
                  <button type="button" className="drop-remove" aria-label={`Remove ${file.name}`} onClick={() => remove(key)}>
                    <svg viewBox="0 0 12 12" aria-hidden="true">
                      <path d="M3 3l6 6M9 3l-6 6" />
                    </svg>
                  </button>
                </li>
              );
            })}
          </ul>
          <p className="drop-count">
            {files.length} file{files.length === 1 ? "" : "s"}
            <button type="button" className="drop-clear" onClick={() => onFiles([])}>
              Remove all
            </button>
          </p>
        </div>
      )}
      {rejected > 0 && (
        <span className="drop-error" role="alert">
          {rejected} file{rejected === 1 ? " was" : "s were"} skipped: wrong format.
        </span>
      )}
    </div>
  );
}
