"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { apiUrl, clipSrc } from "@/lib/api";
import { TEMPLATE_LABELS } from "@/lib/labels";
import type { Clip } from "@/lib/types";
import ClipCopy from "./ClipCopy";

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
  const [playing, setPlaying] = useState(false);
  const [soundOn, setSoundOn] = useState<string | null>(null);
  const [broken, setBroken] = useState<Set<string>>(new Set());
  const section = useRef<HTMLElement>(null);

  // Bring the finished clips into view; they appear below the upload form.
  useEffect(() => {
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    section.current?.scrollIntoView({ behavior: reduce ? "auto" : "smooth", block: "start" });
  }, []);

  const playable = useCallback(
    () => videos.current.filter((v): v is HTMLVideoElement => v !== null && !v.error),
    [],
  );

  const playAll = useCallback(
    (fromStart: boolean) => {
      const list = playable();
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

  if (clips.length === 0) return null;

  return (
    <section ref={section} className="clip-grid-wrap" aria-labelledby="clips-heading">
      <div className="section-head">
        <div>
          <h2 id="clips-heading" className="section-title">
            {clips.length} clip{clips.length === 1 ? "" : "s"}
          </h2>
          <p className="section-note">Click a clip to hear it. The rest stay muted and in sync.</p>
        </div>
        <div className="clip-grid-actions">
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
              <button
                type="button"
                className="clip-frame"
                onClick={() => toggleSound(clip, i)}
                disabled={isBroken}
                aria-label={`${TEMPLATE_LABELS[clip.template]}: ${hasSound ? "mute" : "play with sound"}`}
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
                  <span className="clip-sound">
                    {hasSound && (
                      <span className="eq" aria-hidden="true">
                        <i />
                        <i />
                        <i />
                      </span>
                    )}
                    {hasSound ? "Sound on" : "Muted"}
                  </span>
                )}
              </button>
              <ClipCopy clip={clip} />
            </li>
          );
        })}
      </ul>
    </section>
  );
}
