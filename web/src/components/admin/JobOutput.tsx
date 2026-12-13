"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AdminError,
  adminFetch,
  bytes,
  errorText,
  outputText,
  outputUrl,
  when,
  type OutputFile,
  type OutputKind,
} from "@/lib/admin";
import { Empty, Failed, Loading } from "./ui";

// Everything a job made and was given (contracts/api.md, "Job output"), so an
// admin can find out what went wrong without logging into the server.

const TAIL = 200;
const FOLLOW_MS = 3000;
// Past this many lines the view shows the end only; Download has all of it.
const MAX_LINES = 20000;

const GROUPS: { kind: OutputKind; title: string }[] = [
  { kind: "log", title: "Logs" },
  { kind: "output", title: "What the stages answered" },
  { kind: "record", title: "The job as saved" },
  { kind: "media", title: "Uploads and crops" },
];

const NICE: Record<string, string> = {
  "api.log": "API log",
  "audio.log": "Audio log",
  "render.log": "Render log",
  "audio.out": "Audio output",
  "render.out": "Render output",
  "analysis.json": "Track analysis",
  "media_tags.json": "Photo and clip tags",
  "job.json": "Job record",
  "match.json": "Match record",
};

// "attempt_2/render.log" reads as "Render log, try 2".
function label(name: string): string {
  const m = name.match(/^attempt_(\d+)\/(.+)$/);
  const rest = m ? m[2] : name;
  const nice = NICE[rest] ?? rest;
  return m ? `${nice}, try ${m[1]}` : nice;
}

const isJson = (name: string) => name.endsWith(".json");
const mediaType = (name: string) =>
  /\.(mp4|mov|webm|m4v)$/i.test(name)
    ? "video"
    : /\.(mp3|wav|m4a|aac|ogg|flac)$/i.test(name)
      ? "audio"
      : /\.(png|jpe?g|webp|gif|avif)$/i.test(name)
        ? "image"
        : "other";

// The file to open first: the API log when there is one, it has every stage.
function firstPick(files: OutputFile[]): string | null {
  const logs = files.filter((f) => f.kind === "log");
  return (logs.find((f) => f.name.endsWith("api.log")) ?? logs[0] ?? files[0])?.name ?? null;
}

export default function JobOutput({ id, running }: { id: string; running: boolean }) {
  const [files, setFiles] = useState<OutputFile[] | null>(null);
  const [listError, setListError] = useState<string | null>(null);
  const [picked, setPicked] = useState<string | null>(null);

  const loadList = useCallback(async () => {
    try {
      const { files: next } = await adminFetch<{ files: OutputFile[] }>(`/admin/jobs/${encodeURIComponent(id)}/output`);
      setFiles(next);
      setListError(null);
      setPicked((cur) => {
        if (cur && next.some((f) => f.name === cur)) return cur;
        const fromUrl = new URLSearchParams(window.location.search).get("file");
        if (!cur && fromUrl && next.some((f) => f.name === fromUrl)) return fromUrl;
        return firstPick(next);
      });
    } catch (err) {
      setListError(errorText(err));
    }
  }, [id]);

  useEffect(() => {
    void loadList();
  }, [loadList]);

  // New files appear while the job runs.
  useEffect(() => {
    if (!running) return;
    const t = window.setInterval(loadList, FOLLOW_MS);
    return () => window.clearInterval(t);
  }, [running, loadList]);

  // The open file is in the address, so a link to it can be shared.
  function pick(name: string) {
    setPicked(name);
    const url = new URL(window.location.href);
    url.searchParams.set("file", name);
    window.history.replaceState(null, "", url);
  }

  const file = files?.find((f) => f.name === picked) ?? null;

  return (
    <section className="admin-card output" aria-labelledby="output-h">
      <div className="admin-card-head">
        <h2 id="output-h">Output</h2>
        {files && <p className="admin-meta">{files.length} files</p>}
      </div>
      {listError && !files ? (
        <Failed message={listError} onRetry={loadList} />
      ) : !files ? (
        <Loading what="the job's files" />
      ) : files.length === 0 ? (
        <Empty>No output yet. Files show up here as soon as the job starts working.</Empty>
      ) : (
        <div className="output-grid">
          {/* Phones: a dropdown instead of the list. */}
          <label className="output-pick">
            <span className="output-group-t">File</span>
            <select value={picked ?? ""} onChange={(e) => pick(e.target.value)}>
              {GROUPS.map(({ kind, title }) => {
                const group = files.filter((f) => f.kind === kind);
                return group.length ? (
                  <optgroup key={kind} label={title}>
                    {group.map((f) => (
                      <option key={f.name} value={f.name}>
                        {label(f.name)} ({bytes(f.size_bytes)})
                      </option>
                    ))}
                  </optgroup>
                ) : null;
              })}
            </select>
          </label>
          <nav className="output-files" aria-label="Files of the job">
            {GROUPS.map(({ kind, title }) => {
              const group = files.filter((f) => f.kind === kind);
              if (!group.length) return null;
              return (
                <div key={kind} className="output-group">
                  <p className="output-group-t">{title}</p>
                  <ul>
                    {group.map((f) => (
                      <li key={f.name}>
                        <button
                          type="button"
                          className="output-file"
                          aria-current={f.name === picked ? "true" : undefined}
                          onClick={() => pick(f.name)}
                        >
                          <span className="output-file-n">{label(f.name)}</span>
                          <span className="output-file-m">
                            {label(f.name) === f.name ? "" : `${f.name} · `}
                            {bytes(f.size_bytes)} · {when(f.modified_at)}
                          </span>
                        </button>
                      </li>
                    ))}
                  </ul>
                </div>
              );
            })}
          </nav>
          {file && (file.kind === "media" ? <MediaView key={file.name} id={id} file={file} /> : <TextView key={file.name} id={id} file={file} running={running} />)}
        </div>
      )}
    </section>
  );
}

function Download({ id, file }: { id: string; file: OutputFile }) {
  return (
    <a className="btn btn-small" href={outputUrl(id, file.name)} download={file.name.split("/").pop()}>
      Download
    </a>
  );
}

function MediaView({ id, file }: { id: string; file: OutputFile }) {
  const [broken, setBroken] = useState(false);
  const src = outputUrl(id, file.name);
  const type = mediaType(file.name);
  return (
    <div className="output-view">
      <div className="output-bar">
        <p className="output-title">
          {label(file.name)} <span className="admin-meta">{bytes(file.size_bytes)}</span>
        </p>
        <div className="output-tools">
          <Download id={id} file={file} />
        </div>
      </div>
      <div className="output-media">
        {broken || type === "other" ? (
          <Empty>{broken ? "This file can't be played here. Download it instead." : "No preview for this kind of file. Download it."}</Empty>
        ) : type === "video" ? (
          <video src={src} controls preload="metadata" playsInline onError={() => setBroken(true)} aria-label={label(file.name)} />
        ) : type === "audio" ? (
          <audio src={src} controls preload="metadata" onError={() => setBroken(true)} aria-label={label(file.name)} />
        ) : (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={src} alt={label(file.name)} onError={() => setBroken(true)} />
        )}
      </div>
    </div>
  );
}

// Lines that need a look: errors and whole tracebacks (up to and with their
// "SomeError: ..." line) in red, warnings in amber.
function lineClasses(lines: string[]): (string | undefined)[] {
  let inTrace = false;
  return lines.map((line) => {
    if (/Traceback \(most recent call last\)/.test(line)) {
      inTrace = true;
      return "log-err";
    }
    if (inTrace) {
      // Indented lines are frames; the first one that isn't ends it.
      if (!line || /^\s/.test(line)) return "log-err";
      inTrace = false;
      return "log-err";
    }
    if (/\b(ERROR|CRITICAL|Exception)\b|\w+Error:|\bfailed\b/i.test(line)) return "log-err";
    if (/\bWARN(ING)?\b/i.test(line)) return "log-warn";
    return undefined;
  });
}

function TextView({ id, file, running }: { id: string; file: OutputFile; running: boolean }) {
  // JSON and the short stage answers open whole; logs open on their end.
  const [all, setAll] = useState(file.kind !== "log");
  const [text, setText] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [follow, setFollow] = useState(running && file.kind === "log");
  const [query, setQuery] = useState("");
  const [hit, setHit] = useState(0);
  const [copied, setCopied] = useState(false);
  const pre = useRef<HTMLPreElement>(null);

  const load = useCallback(
    async (signal?: AbortSignal) => {
      try {
        const next = await outputText(id, file.name, all ? undefined : TAIL, signal);
        setText(next);
        setError(null);
      } catch (err) {
        if (err instanceof DOMException && err.name === "AbortError") return;
        setError(err instanceof AdminError && err.code === "not_found" ? "This file is gone: the job was deleted or tried again." : errorText(err));
      }
    },
    [id, file.name, all],
  );

  useEffect(() => {
    const ctl = new AbortController();
    void load(ctl.signal);
    return () => ctl.abort();
  }, [load]);

  const following = follow && running;
  useEffect(() => {
    if (!following) return;
    const t = window.setInterval(() => void load(), FOLLOW_MS);
    return () => window.clearInterval(t);
  }, [following, load]);

  // While following, stay at the bottom as lines come in.
  useEffect(() => {
    if (following && pre.current) pre.current.scrollTop = pre.current.scrollHeight;
  }, [text, following]);

  const { lines, truncated, cut, classes } = useMemo(() => {
    let body = text ?? "";
    let truncated: string | null = null;
    if (body.startsWith("[truncated")) {
      const nl = body.indexOf("\n");
      truncated = nl < 0 ? body : body.slice(0, nl);
      body = nl < 0 ? "" : body.slice(nl + 1);
    }
    if (isJson(file.name) && all) {
      try {
        body = JSON.stringify(JSON.parse(body), null, 2);
      } catch {
        // Not whole JSON (cut short or still being written): show it as it is.
      }
    }
    let lines = body.replace(/\n$/, "").split("\n");
    const cut = lines.length > MAX_LINES;
    if (cut) lines = lines.slice(-MAX_LINES);
    return { lines, truncated, cut, classes: lineClasses(lines) };
  }, [text, file.name, all]);

  const q = query.trim().toLowerCase();
  const matches = useMemo(() => {
    if (!q) return [] as number[];
    const out: number[] = [];
    lines.forEach((l, i) => l.toLowerCase().includes(q) && out.push(i));
    return out;
  }, [lines, q]);

  useEffect(() => setHit(0), [q]);

  // Bring the current match into view.
  useEffect(() => {
    if (!matches.length || !pre.current) return;
    const el = pre.current.querySelector<HTMLElement>(`[data-line="${matches[hit % matches.length]}"]`);
    // Scroll the text box only, not the page.
    if (el) pre.current.scrollTop = el.offsetTop - pre.current.offsetTop - pre.current.clientHeight / 2;
  }, [hit, matches]);

  async function copy() {
    try {
      await navigator.clipboard.writeText(lines.join("\n"));
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1600);
    } catch {
      setCopied(false);
    }
  }

  function mark(line: string) {
    if (!q) return line;
    const lower = line.toLowerCase();
    const parts: React.ReactNode[] = [];
    let at = 0;
    for (let i = lower.indexOf(q); i >= 0; i = lower.indexOf(q, i + q.length)) {
      parts.push(line.slice(at, i), <mark key={i}>{line.slice(i, i + q.length)}</mark>);
      at = i + q.length;
    }
    parts.push(line.slice(at));
    return parts;
  }

  const current = matches.length ? matches[hit % matches.length] : -1;
  const empty = text !== null && lines.length === 1 && lines[0] === "";

  return (
    <div className="output-view">
      <div className="output-bar">
        <p className="output-title">
          {label(file.name)}{" "}
          <span className="admin-meta">
            {all || (text !== null && lines.length < TAIL)
              ? `all of it, ${bytes(file.size_bytes)}`
              : `last ${TAIL} lines of ${bytes(file.size_bytes)}`}
          </span>
        </p>
        <div className="output-tools">
          <button type="button" className="btn btn-small" onClick={() => setAll((v) => !v)} aria-pressed={all}>
            {all ? `Last ${TAIL} lines` : "Show all"}
          </button>
          {running && file.kind === "log" && (
            <button type="button" className="btn btn-small" onClick={() => setFollow((v) => !v)} aria-pressed={follow}>
              {follow ? "Following" : "Follow"}
            </button>
          )}
          <button type="button" className="btn btn-small" onClick={copy} disabled={!text}>
            {copied ? "Copied" : "Copy"}
          </button>
          <Download id={id} file={file} />
        </div>
      </div>
      <div className="output-search">
        <input
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && matches.length) {
              e.preventDefault();
              setHit((h) => (e.shiftKey ? (h - 1 + matches.length) % matches.length : (h + 1) % matches.length));
            }
          }}
          placeholder="Search this file"
          aria-label="Search this file"
        />
        {q && (
          <span className="admin-meta" aria-live="polite">
            {matches.length ? `${(hit % matches.length) + 1} of ${matches.length}, Enter for the next` : "No matches"}
          </span>
        )}
      </div>
      {truncated && <p className="output-note">{truncated} Download it for the whole file.</p>}
      {cut && <p className="output-note">Showing the last {MAX_LINES.toLocaleString("en")} lines. Download it for the whole file.</p>}
      {error && text === null ? (
        <Failed message={error} onRetry={() => void load()} />
      ) : text === null ? (
        <Loading what="the file" />
      ) : empty ? (
        <Empty>This file is empty.</Empty>
      ) : (
        <>
          {error && <p className="output-note output-note-err">{error} Showing what loaded last.</p>}
          <pre ref={pre} className="log output-text" tabIndex={0} aria-label={`${label(file.name)}, text`}>
            {lines.map((line, i) => (
              <span key={i} data-line={i} className={[classes[i], i === current ? "log-hit" : ""].filter(Boolean).join(" ") || undefined}>
                {mark(line)}
                {"\n"}
              </span>
            ))}
          </pre>
        </>
      )}
    </div>
  );
}
