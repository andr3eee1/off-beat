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
  files,
  onFiles,
}: Props) {
  const [over, setOver] = useState(false);
  const [rejected, setRejected] = useState(0);

  // Thumbnails for images; object URLs are released when the files change.
  const previews = useMemo(
    () =>
      files.slice(0, 8).map((f) => ({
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
    onFiles(multiple ? ok : ok.slice(0, 1));
  }

  function onDrop(e: DragEvent<HTMLLabelElement>) {
    e.preventDefault();
    setOver(false);
    take(e.dataTransfer.files);
  }

  const filled = files.length > 0;
  const cls = ["drop", over ? "drop-over" : "", filled ? "drop-filled" : ""]
    .filter(Boolean)
    .join(" ");

  return (
    <label
      className={cls}
      onDragOver={(e) => {
        e.preventDefault();
        setOver(true);
      }}
      onDragLeave={() => setOver(false)}
      onDrop={onDrop}
    >
      <input
        className="visually-hidden"
        type="file"
        name={name}
        accept={accept}
        multiple={multiple}
        onChange={(e) => take(e.target.files)}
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
          <span className="drop-file-name">{files[0].name}</span>
          <span className="drop-file-size">{formatSize(files[0].size)}</span>
        </span>
      )}

      {filled && multiple && (
        <span className="drop-thumbs">
          {previews.map(({ file, url }) =>
            url ? (
              // eslint-disable-next-line @next/next/no-img-element
              <img key={file.name + file.size} src={url} alt="" />
            ) : (
              <span key={file.name + file.size} className="drop-thumb-video">
                Video
              </span>
            ),
          )}
          {files.length > previews.length && (
            <span className="drop-thumb-more">+{files.length - previews.length}</span>
          )}
        </span>
      )}

      <span className="drop-action">
        {filled
          ? multiple
            ? `${files.length} file${files.length === 1 ? "" : "s"}. Click or drop to replace`
            : "Click or drop to replace"
          : "Click to browse or drop here"}
      </span>
      {rejected > 0 && (
        <span className="drop-error" role="alert">
          {rejected} file{rejected === 1 ? " was" : "s were"} skipped: wrong format.
        </span>
      )}
    </label>
  );
}
