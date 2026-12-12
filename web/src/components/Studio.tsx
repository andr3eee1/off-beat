"use client";

import Link from "next/link";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { createJob } from "@/lib/api";
import type { JobStatus } from "@/lib/types";
import BeatRuler, { type RulerState } from "./BeatRuler";
import ClipGrid from "./ClipGrid";
import DropZone from "./DropZone";
import JobProgress from "./JobProgress";
import PostingCalendar from "./PostingCalendar";
import Tabs from "./Tabs";

const AUDIO_ACCEPT = ".mp3,.wav,audio/mpeg,audio/wav";
const MEDIA_ACCEPT = ".jpg,.jpeg,.png,.mp4,.mov,image/jpeg,image/png,video/mp4,video/quicktime";

type View = "clips" | "plan";

export default function Studio() {
  const [audio, setAudio] = useState<File[]>([]);
  const [media, setMedia] = useState<File[]>([]);
  const [artistName, setArtistName] = useState("");
  const [trackTitle, setTrackTitle] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [job, setJob] = useState<JobStatus | null>(null);
  const [latest, setLatest] = useState<JobStatus | null>(null);
  const [view, setView] = useState<View>("clips");
  const results = useRef<HTMLElement>(null);

  const current = latest ?? job;
  const finished = current?.status === "done" || current?.status === "failed";
  const done = latest?.status === "done" ? latest : null;
  const canSubmit = audio.length > 0 && media.length > 0 && !submitting;

  let rulerState: RulerState = "idle";
  if (current) rulerState = current.status === "done" ? "done" : current.status === "failed" ? "failed" : "running";

  // Bring the finished clips into view once, when they arrive.
  useEffect(() => {
    if (!done) return;
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    results.current?.scrollIntoView({ behavior: reduce ? "auto" : "smooth", block: "start" });
  }, [done]);

  async function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!canSubmit) return;
    setSubmitting(true);
    setError(null);
    try {
      const created = await createJob({
        audio: audio[0],
        media,
        artistName: artistName.trim() || undefined,
        trackTitle: trackTitle.trim() || undefined,
      });
      setLatest(null);
      setView("clips");
      setJob(created);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed. Check the API and try again.");
    } finally {
      setSubmitting(false);
    }
  }

  function startOver() {
    setJob(null);
    setLatest(null);
  }

  return (
    <main className="studio">
      <header className="masthead">
        <h1 className="wordmark">
          <Link href="/" className="wordmark-link">
            Off <span className="wordmark-off">Beat</span>
          </Link>
        </h1>
        <p className="tagline">One track in. Ten clips out, every cut on a downbeat.</p>
      </header>

      <BeatRuler state={rulerState} progress={current?.progress} />

      {job ? (
        <section className="jobbar">
          <p className="jobbar-files">
            {trackTitle.trim() || audio[0]?.name}
            <span>
              {media.length} photo{media.length === 1 ? "" : "s"} and clip{media.length === 1 ? "" : "s"}
            </span>
          </p>
          <JobProgress key={job.id} initial={job} onUpdate={setLatest} />
          {finished && (
            <button type="button" className="btn" onClick={startOver}>
              Start over
            </button>
          )}
        </section>
      ) : (
        <form className="upload" onSubmit={onSubmit}>
          <div className="drops">
            <DropZone
              name="audio"
              title="Track"
              hint="MP3 or WAV, the full song"
              accept={AUDIO_ACCEPT}
              files={audio}
              onFiles={setAudio}
            />
            <DropZone
              name="media"
              title="Photos and clips"
              hint="JPG, PNG, MP4 or MOV. Ten or more works best"
              accept={MEDIA_ACCEPT}
              multiple
              files={media}
              onFiles={setMedia}
            />
          </div>
          <div className="upload-row">
            <label className="field">
              <span>Artist name</span>
              <input
                type="text"
                name="artist_name"
                value={artistName}
                onChange={(e) => setArtistName(e.target.value)}
                placeholder="Optional"
                autoComplete="off"
              />
            </label>
            <label className="field">
              <span>Track title</span>
              <input
                type="text"
                name="track_title"
                value={trackTitle}
                onChange={(e) => setTrackTitle(e.target.value)}
                placeholder="Optional"
                autoComplete="off"
              />
            </label>
            <button type="submit" className="btn btn-primary btn-big" disabled={!canSubmit}>
              {submitting ? "Uploading" : "Make clips"}
            </button>
          </div>
          {error && (
            <p className="error" role="alert">
              {error}
            </p>
          )}
        </form>
      )}

      {done && (
        <section ref={results} className="results">
          <Tabs
            label="Results"
            active={view}
            onChange={(id) => setView(id as View)}
            tabs={[
              { id: "clips", label: `${done.clips.length} clips` },
              { id: "plan", label: "Posting plan" },
            ]}
          />
          <div role="tabpanel" id={`panel-${view}`} aria-labelledby={`tab-${view}`}>
            {view === "clips" ? (
              <ClipGrid key={done.id} clips={done.clips} exportUrl={done.export_zip_url} jobId={done.id} />
            ) : (
              <PostingCalendar calendar={done.calendar ?? []} clips={done.clips} />
            )}
          </div>
        </section>
      )}
    </main>
  );
}
