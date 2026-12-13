"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";
import { ApiError, createBrandMatch } from "@/lib/api";
import type { BrandLength } from "@/lib/types";
import DropZone from "./DropZone";
import StepMark from "./StepMark";
import { useAccount } from "./account/AccountProvider";
import LoginGate, { goLogIn } from "./LoginGate";

const VIDEO_ACCEPT = ".mp4,.mov,video/mp4,video/quicktime";
const LENGTHS: BrandLength[] = [30, 15, 6];

// One click fills the brief, and the length it asks for.
const EXAMPLES: { label: string; length: BrandLength; brief: string }[] = [
  {
    label: "Beer at the beach",
    length: 30,
    brief:
      "30s TV + online spot for a beer brand, friends at the beach at sunset, upbeat, not EDM, female vocal, nothing about alcohol or drugs in the lyrics, Romania + Moldova, 6 months",
  },
  {
    label: "Running shoes",
    length: 15,
    brief:
      "15s Instagram and TikTok ad for a running shoe launch, city streets at night, high energy, hip hop or drill welcome, no explicit lyrics, worldwide online, 3 months",
  },
  {
    label: "Banking app",
    length: 6,
    brief:
      "6s YouTube bumper for a mobile banking app, calm and confident, instrumental only, nothing sad, Romania, 12 months",
  },
  {
    label: "Summer festival",
    length: 30,
    brief:
      "30s online film for a summer music festival, crowd, lights and confetti, euphoric, electronic is fine, vocals in English, EU, 2 months",
  },
];

interface Props {
  // The match the API started; the results screen picks it up from here.
  onStarted: (matchId: string, hasVideo: boolean) => void;
}

export default function BrandBrief({ onStarted }: Props) {
  const { user, ready } = useAccount();
  // A brand match needs a login too.
  const locked = !ready || !user;
  const [brief, setBrief] = useState("");
  const [length, setLength] = useState<BrandLength>(30);
  const [adVideo, setAdVideo] = useState<File[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const canSubmit = brief.trim().length > 0 && !submitting && !locked;

  async function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!canSubmit) return;
    setSubmitting(true);
    setError(null);
    try {
      const { match_id } = await createBrandMatch({ brief: brief.trim(), length, adVideo: adVideo[0] });
      onStarted(match_id, adVideo.length > 0);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        goLogIn();
        return;
      }
      setError(err instanceof Error ? err.message : "Sending the brief failed. Check the API and try again.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <>
    {ready && !user && <LoginGate what="match tracks to a brief" />}
    <form className={`upload brief${locked ? " is-locked" : ""}`} onSubmit={onSubmit} inert={locked}>
      <div className="brief-main">
        <label className="desk-step" htmlFor="brief-text">
          <StepMark n={1} />
          <span className="drop-title">The brief</span>
        </label>
        <textarea
          id="brief-text"
          name="brief"
          className="brief-text"
          value={brief}
          onChange={(e) => setBrief(e.target.value)}
          placeholder="What the ad is for, the mood, what the lyrics must not mention, where it runs and for how long"
          rows={5}
          maxLength={2000}
        />
        <div className="brief-examples">
          <span className="brief-examples-label" id="brief-examples-label">
            Or start from an example
          </span>
          <ul className="chips" aria-labelledby="brief-examples-label">
            {EXAMPLES.map((ex) => (
              <li key={ex.label}>
                <button
                  type="button"
                  className="chip"
                  aria-pressed={brief === ex.brief}
                  onClick={() => {
                    setBrief(ex.brief);
                    setLength(ex.length);
                  }}
                >
                  {ex.label}
                </button>
              </li>
            ))}
          </ul>
        </div>
      </div>

      <div className="brief-side">
        <fieldset className="lengths">
          <legend className="desk-step">
            <StepMark n={2} />
            <span className="drop-title">Length</span>
          </legend>
          <div className="lengths-row">
            {LENGTHS.map((l) => (
              <label key={l} className={`length${length === l ? " length-on" : ""}`}>
                <input
                  type="radio"
                  name="length"
                  value={l}
                  checked={length === l}
                  onChange={() => setLength(l)}
                />
                <span>{l} s</span>
              </label>
            ))}
          </div>
        </fieldset>

        <DropZone
          name="ad_video"
          step={3}
          art="photos"
          title="Ad video"
          hint="Optional. MP4 or MOV, the cut gets synced to it"
          accept={VIDEO_ACCEPT}
          removable
          files={adVideo}
          onFiles={setAdVideo}
        />
      </div>

      <div className="brief-submit">
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        {user && (
          <p className="saved-note">
            This match will be saved to <Link href="/account">your account</Link>.
          </p>
        )}
        <button type="submit" className="btn btn-primary btn-big" disabled={!canSubmit}>
          {submitting ? "Sending" : "Find tracks"}
        </button>
      </div>
    </form>
    </>
  );
}
