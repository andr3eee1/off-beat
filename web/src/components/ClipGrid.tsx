"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { apiUrl, clipSrc } from "@/lib/api";
import { TEMPLATE_LABELS } from "@/lib/labels";
import type { Clip } from "@/lib/types";
import ClipCopy from "./ClipCopy";
import ClipViewer from "./ClipViewer";

// Start everything together once all clips can play, but never wait longer
// than this for a slow one: the grid should come alive right away on stage.
const READY_TIMEOUT_MS = 4000;

interface Props {
  clips: Clip[];
  // `export_zip_url` from the job; the button only shows once the API sets it.
  exportUrl?: string | null;
  jobId?: string;
}

export default function ClipGrid({ clips, exportUrl, jobId }: Props) {
  const videos = useRef<(HTMLVideoElement | null)[]>([]);
  // True while one clip is open big: the grid then stays paused.
  const bigOpen = useRef(false);
  // Whether the grid was playing when the big view opened, to carry on after.
  const resume = useRef(false);
  const [playing, setPlaying] = useState(false);
  const [soundOn, setSoundOn] = useState<string | null>(null);
  const [broken, setBroken] = useState<Set<string>>(new Set());
  const [big, setBig] = useState<number | null>(null);
  const frames = useRef<(HTMLButtonElement | null)[]>([]);

  const playable = useCallback(
    () => videos.current.filter((v): v is HTMLVideoElement => v !== null && !v.error),
    [],
  );

  const playAll = useCallback(
    (fromStart: boolean) => {
      const list = playable();
      if (bigOpen.current) {
        // Started while a clip is open big (the first sync start can land
        // late): play once it closes instead.
        resume.current = true;
        if (fromStart) for (const v of list) v.currentTime = 0;
        return;
      }
      if (fromStart) for (const v of list) v.currentTime = 0;
      // Muted autoplay is always allowed; a clip with sound can be refused
      // by the browser, so fall back to muted instead of leaving it paused.
      for (const v of list) {
        v.play().catch(() => {
          v.muted = true;
          v.play().catch(() => {});
        });
      }
      setPlaying(list.length > 0);
    },
    [playable],
  );

  const pauseAll = useCallback(() => {
    for (const v of playable()) v.pause();
    setPlaying(false);
  }, [playable]);

  // Kick off playback in sync once every clip has buffered enough.
  useEffect(() => {
    const list = videos.current.slice(0, clips.length).filter((v): v is HTMLVideoElement => !!v);
    let started = false;
    const start = () => {
      if (started) return;
      started = true;
      playAll(true);
    };
    const check = () => {
      if (list.every((v) => v.readyState >= HTMLMediaElement.HAVE_FUTURE_DATA || v.error)) start();
    };
    for (const v of list) {
      v.addEventListener("canplay", check);
      v.addEventListener("error", check);
    }
    const timer = setTimeout(start, READY_TIMEOUT_MS);
    check();
    return () => {
      clearTimeout(timer);
      for (const v of list) {
        v.removeEventListener("canplay", check);
        v.removeEventListener("error", check);
      }
    };
  }, [clips, playAll]);

  function toggleSound(clip: Clip, index: number) {
    const next = soundOn === clip.id ? null : clip.id;
    videos.current.forEach((v, i) => {
      if (v) v.muted = !(next !== null && i === index);
    });
    setSoundOn(next);
    const v = videos.current[index];
    if (next && v?.paused) v.play().catch(() => {});
  }

  // The big view: the grid pauses underneath (no sound on top of sound, and
  // the projector's machine only decodes one video), then carries on.
  function openBig(index: number) {
    resume.current = playing;
    bigOpen.current = true;
    for (const v of playable()) v.pause();
    setBig(index);
  }

  function closeBig() {
    if (big === null) return;
    const last = big;
    bigOpen.current = false;
    setBig(null);
    if (resume.current) playAll(false);
    // Back on the tile of the clip that was showing last.
    requestAnimationFrame(() => frames.current[last]?.focus());
  }

  if (clips.length === 0) return null;

  return (
    <div className="clip-grid-wrap">
      <div className="toolbar">
        <p className="toolbar-note">Click a clip to watch it big. The speaker button plays one with sound in the grid.</p>
        <div className="toolbar-actions">
          <button
            type="button"
            className="btn"
            onClick={() => (playing ? pauseAll() : playAll(false))}
          >
            {playing ? "Pause all" : "Play all"}
          </button>
          <button type="button" className="btn" onClick={() => playAll(true)}>
            Restart together
          </button>
          {exportUrl && (
            // A plain link lets the browser stream the zip straight to disk;
            // the API's Content-Disposition names the file cross-origin.
            <a
              className="btn btn-primary"
              href={apiUrl(exportUrl)}
              download={`off-beat-${jobId ?? "clips"}.zip`}
            >
              Export .zip
            </a>
          )}
        </div>
      </div>
      <ul className="clip-grid">
        {clips.map((clip, i) => {
          const isBroken = broken.has(clip.id);
          const hasSound = soundOn === clip.id;
          return (
            <li key={clip.id} className={`clip-tile${hasSound ? " clip-tile-sound" : ""}`}>
              <div className="clip-stage">
                <button
                  ref={(el) => {
                    frames.current[i] = el;
                  }}
                  type="button"
                  className="clip-frame"
                  onClick={() => openBig(i)}
                  disabled={isBroken}
                  aria-label={`${TEMPLATE_LABELS[clip.template]}: watch big`}
                >
                  {isBroken ? (
                    <span className="clip-missing">
                      <span className="clip-missing-name">{TEMPLATE_LABELS[clip.template]}</span>
                      <span className="clip-missing-beats" aria-hidden="true">
                        {Array.from({ length: 8 }, (_, b) => (
                          <i key={b} />
                        ))}
                      </span>
                      <span className="clip-missing-note">Preview unavailable</span>
                    </span>
                  ) : (
                    <video
                      ref={(el) => {
                        videos.current[i] = el;
                      }}
                      src={clipSrc(clip.url)}
                      muted
                      loop
                      playsInline
                      preload="auto"
                      onError={() => setBroken((prev) => new Set(prev).add(clip.id))}
                    />
                  )}
                  {!isBroken && <span className="clip-badge">{TEMPLATE_LABELS[clip.template]}</span>}
                  <span className="clip-duration">{clip.duration_sec.toFixed(1)}s</span>
                  {!isBroken && (
                    <span className="clip-expand" aria-hidden="true">
                      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
                        <path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7" />
                      </svg>
                    </span>
                  )}
                </button>
                {!isBroken && (
                  <button
                    type="button"
                    className="clip-sound"
                    onClick={() => toggleSound(clip, i)}
                    aria-pressed={hasSound}
                    aria-label={`${TEMPLATE_LABELS[clip.template]}: sound in the grid`}
                  >
                    {hasSound ? (
                      <span className="eq" aria-hidden="true">
                        <i />
                        <i />
                        <i />
                      </span>
                    ) : (
                      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                        <path d="M11 5L6 9H2v6h4l5 4V5z" />
                        <path d="M23 9l-6 6M17 9l6 6" />
                      </svg>
                    )}
                    {hasSound ? "Sound on" : "Muted"}
                  </button>
                )}
              </div>
              <ClipCopy clip={clip} />
            </li>
          );
        })}
      </ul>
      <ClipViewer clips={clips} index={big} onIndex={setBig} onClose={closeBig} />
    </div>
  );
}
