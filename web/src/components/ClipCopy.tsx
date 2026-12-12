"use client";

// The copy button's icon swap is adapted from Watermelon UI "copy-confirm"
// (https://ui.watermelon.sh, MIT License, Copyright (c) 2025-present Watermelon Contributors).

import { AnimatePresence, m } from "motion/react";
import { useEffect, useState } from "react";
import type { Clip } from "@/lib/types";

const COPIED_MS = 1600;

function postText(clip: Clip): string {
  return [clip.caption, clip.hashtags.join(" ")].filter(Boolean).join("\n\n");
}

const ICON = { width: 16, height: 16, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: 2, strokeLinecap: "round", strokeLinejoin: "round" } as const;

// Caption and hashtags under a clip, with one button that copies both.
export default function ClipCopy({ clip }: { clip: Clip }) {
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (!copied) return;
    const t = setTimeout(() => setCopied(false), COPIED_MS);
    return () => clearTimeout(t);
  }, [copied]);

  async function copy() {
    try {
      await navigator.clipboard.writeText(postText(clip));
      setCopied(true);
    } catch {
      // Clipboard can be blocked (e.g. plain http); the text stays selectable.
    }
  }

  return (
    <div className="clip-copy">
      <div className="clip-copy-text">
        <p className="clip-caption">{clip.caption}</p>
        {clip.hashtags.length > 0 && <p className="clip-tags">{clip.hashtags.join(" ")}</p>}
      </div>
      <button
        type="button"
        className={`copy-btn${copied ? " copy-btn-done" : ""}`}
        onClick={copy}
        aria-label={copied ? "Copied caption and hashtags" : "Copy caption and hashtags"}
        title="Copy caption and hashtags"
      >
        <AnimatePresence mode="popLayout" initial={false}>
          <m.svg
            key={copied ? "check" : "copy"}
            {...ICON}
            initial={{ opacity: 0, scale: 0.25, filter: "blur(4px)" }}
            animate={{ opacity: 1, scale: 1, filter: "blur(0px)" }}
            exit={{ opacity: 0, scale: 0.25, filter: "blur(4px)" }}
            transition={{ type: "spring", duration: 0.3, bounce: 0 }}
            aria-hidden="true"
          >
            {copied ? (
              <path d="M20 6 9 17l-5-5" />
            ) : (
              <>
                <rect x="9" y="9" width="13" height="13" rx="2" />
                <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" />
              </>
            )}
          </m.svg>
        </AnimatePresence>
      </button>
    </div>
  );
}
