"use client";

import { useEffect, useState } from "react";
import type { Clip } from "@/lib/types";

const COPIED_MS = 1500;

function postText(clip: Clip): string {
  return [clip.caption, clip.hashtags.join(" ")].filter(Boolean).join("\n\n");
}

interface Props {
  clip: Clip;
}

// Caption and hashtags under a clip, with one button to copy both ready to paste.
export default function ClipCopy({ clip }: Props) {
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
      <p className="clip-caption">{clip.caption}</p>
      {clip.hashtags.length > 0 && (
        <ul className="clip-tags">
          {clip.hashtags.map((tag) => (
            <li key={tag}>{tag}</li>
          ))}
        </ul>
      )}
      <button type="button" className="clip-copy-btn" onClick={copy}>
        {copied ? "Copied" : "Copy caption"}
      </button>
    </div>
  );
}
