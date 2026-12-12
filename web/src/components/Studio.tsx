"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { createJob } from "@/lib/api";
import { rememberSession } from "@/lib/session";
import type { JobStatus } from "@/lib/types";
import BeatRuler, { type RulerState } from "./BeatRuler";
import BrandBrief from "./BrandBrief";
import ClipGrid from "./ClipGrid";
import DropZone from "./DropZone";
import StepMark from "./StepMark";
import JobProgress from "./JobProgress";
import PostingCalendar from "./PostingCalendar";
import SiteHeader from "./SiteHeader";
import Tabs from "./Tabs";

const AUDIO_ACCEPT = ".mp3,.wav,audio/mpeg,audio/wav";
const MEDIA_ACCEPT = ".jpg,.jpeg,.png,.mp4,.mov,image/jpeg,image/png,video/mp4,video/quicktime";

type View = "clips" | "plan";
type Mode = "artist" | "brand";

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
  const [mode, setMode] = useState<Mode>("artist");
  const [matchId, setMatchId] = useState<string | null>(null);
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
      rememberSession(artistName.trim());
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
    <>
    <SiteHeader page="studio" />
    <main className="studio">
      <div className="studio-head">
        <h1 className="studio-title">{mode === "artist" ? "Make your clips" : "Find a track for an ad"}</h1>
        <p className="studio-lede">
          {mode === "artist"
            ? "A track and a few photos or phone clips. Ten beat-synced clips come back."
            : "Describe the ad. Tracks that fit come back, cut to length and checked for lyrics and rights."}
        </p>
        <Tabs
          label="What to make"
          group="mode"
          active={mode}
          onChange={(id) => setMode(id as Mode)}
          tabs={[
            { id: "artist", label: "Artist clips" },
            { id: "brand", label: "Brand match" },
          ]}
        />
      </div>

      <div className="desk" role="tabpanel" id="panel-brand" aria-labelledby="tab-brand" hidden={mode !== "brand"}>
          {matchId && (
            <section className="jobbar">
              <p className="jobbar-files">
                Finding tracks for your brief
                <span>Match {matchId}</span>
              </p>
              <button type="button" className="btn" onClick={() => setMatchId(null)}>
                Edit the brief
              </button>
            </section>
          )}
          {/* stays mounted, so "Edit the brief" comes back to what was typed */}
          <div hidden={matchId !== null}>
            <BrandBrief onStarted={setMatchId} />
          </div>
      </div>

      <div role="tabpanel" id="panel-artist" aria-labelledby="tab-artist" hidden={mode !== "artist"}>
      <div className="desk">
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
              step={1}
              art="wave"
              title="Track"
              hint="MP3 or WAV, the full song"
              accept={AUDIO_ACCEPT}
              files={audio}
              onFiles={setAudio}
            />
            <DropZone
              name="media"
              step={2}
              art="photos"
              title="Photos and clips"
              hint="JPG, PNG, MP4 or MOV. Ten or more works best"
              accept={MEDIA_ACCEPT}
              multiple
              files={media}
              onFiles={setMedia}
            />
          </div>
          <p className="desk-step">
            <StepMark n={3} />
            <span className="drop-title">Details</span>
          </p>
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
            <div className="submit-wrap">
              <p className="hand-note" aria-hidden="true">
                ten clips, all on the beat
                <svg viewBox="0 0 40 34">
                  <path d="M4 4c12 1 22 8 26 22" />
                  <path d="M23 21l7 7 5-9" />
                </svg>
              </p>
              <button type="submit" className="btn btn-primary btn-big" disabled={!canSubmit}>
                {submitting ? "Uploading" : "Make clips"}
              </button>
            </div>
          </div>
          {error && (
            <p className="error" role="alert">
              {error}
            </p>
          )}
        </form>
      )}
      </div>

      {done && (
        <section ref={results} className="results">
          <Tabs
            label="Results"
            group="results"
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
      </div>
    </main>
    </>
  );
}
