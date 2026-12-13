"use client";

import { useEffect, useRef } from "react";
import { clipSrc } from "@/lib/api";
import { TEMPLATE_LABELS } from "@/lib/labels";
import type { Clip } from "@/lib/types";
import ClipCopy from "./ClipCopy";

interface Props {
  clips: Clip[];
  // The clip shown, or null when the viewer is closed.
  index: number | null;
  onIndex: (index: number) => void;
  onClose: () => void;
}

// One clip big, almost fullscreen, to judge the cuts, the lyrics and the
// poster (on a projector too). A real <dialog>: focus moves in, Esc closes,
// the page behind is inert.
export default function ClipViewer({ clips, index, onIndex, onClose }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const video = useRef<HTMLVideoElement>(null);
  const open = index !== null;
  const clip = open ? clips[index] : null;

  useEffect(() => {
    const d = dialog.current;
    if (!d) return;
    if (open && !d.open) {
      d.showModal();
      document.documentElement.classList.add("viewer-open");
    }
    if (!open && d.open) d.close();
    if (!open) document.documentElement.classList.remove("viewer-open");
  }, [open]);

  useEffect(() => () => document.documentElement.classList.remove("viewer-open"), []);

  // Each clip starts from the top with sound. Opening follows a click, so the
  // browser allows sound; if it still refuses, play muted rather than not at all.
  useEffect(() => {
    const v = video.current;
    if (!v || !clip) return;
    v.currentTime = 0;
    v.muted = false;
    v.play().catch(() => {
      v.muted = true;
      v.play().catch(() => {});
    });
  }, [clip]);

  const step = (by: number) => {
    if (index === null) return;
    onIndex((index + by + clips.length) % clips.length);
  };

  function onKeyDown(e: React.KeyboardEvent) {
    // Arrows on the video's own controls seek; elsewhere they change the clip.
    if (e.target instanceof HTMLVideoElement) return;
    if (e.key === "ArrowRight") {
      e.preventDefault();
      step(1);
    } else if (e.key === "ArrowLeft") {
      e.preventDefault();
      step(-1);
    }
  }

  const name = clip ? TEMPLATE_LABELS[clip.template] : "";

  return (
    <dialog
      ref={dialog}
      className="viewer"
      aria-label={clip ? `${name}, clip ${index! + 1} of ${clips.length}` : "Clip"}
      onClose={onClose}
      onKeyDown={onKeyDown}
      // A click on the dark area around the clip closes it.
      onClick={(e) => {
        if (e.target === e.currentTarget || (e.target as HTMLElement).classList.contains("viewer-stage")) onClose();
      }}
    >
      {clip && (
        <div className="viewer-stage">
          <button type="button" className="viewer-close" onClick={onClose} aria-label="Close">
            <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" aria-hidden="true">
              <path d="M6 6l12 12M18 6L6 18" />
            </svg>
          </button>
          {clips.length > 1 && (
            <button type="button" className="viewer-step viewer-prev" onClick={() => step(-1)} aria-label="Previous clip">
              <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <path d="M15 5l-7 7 7 7" />
              </svg>
            </button>
          )}
          <div className="viewer-body">
            <video
              ref={video}
              key={clip.id}
              className="viewer-video"
              src={clipSrc(clip.url)}
              controls
              loop
              playsInline
              preload="auto"
            />
            <div className="viewer-side">
              <p className="viewer-title">
                {name}
                <span>
                  {index! + 1} of {clips.length}, {clip.duration_sec.toFixed(1)} s
                </span>
              </p>
              <ClipCopy clip={clip} />
              {clips.length > 1 && <p className="viewer-keys">← → for the other clips, Esc to close</p>}
            </div>
          </div>
          {clips.length > 1 && (
            <button type="button" className="viewer-step viewer-next" onClick={() => step(1)} aria-label="Next clip">
              <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <path d="M9 5l7 7-7 7" />
              </svg>
            </button>
          )}
        </div>
      )}
    </dialog>
  );
}
