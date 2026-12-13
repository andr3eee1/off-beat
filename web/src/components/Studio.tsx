"use client";

import Link from "next/link";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { ApiError, createJob, getJob } from "@/lib/api";
import { rememberSession } from "@/lib/session";
import { isVideo, videoToWav } from "@/lib/videoAudio";
import type { JobStatus } from "@/lib/types";
import { useAccount } from "./account/AccountProvider";
import LoginGate, { goLogIn } from "./LoginGate";
import BeatRuler, { type RulerState } from "./BeatRuler";
import BrandBrief from "./BrandBrief";
import BrandResults from "./BrandResults";
import ClipGrid from "./ClipGrid";
import DropZone from "./DropZone";
import StepMark from "./StepMark";
import JobProgress from "./JobProgress";
import PostingCalendar from "./PostingCalendar";
import SiteHeader from "./SiteHeader";
import Tabs from "./Tabs";

// A music video works too: its sound is taken out in the browser (videoAudio.ts).
const AUDIO_ACCEPT = ".mp3,.wav,.mp4,.mov,audio/mpeg,audio/wav,video/mp4,video/quicktime";
const POSTER_ACCEPT = ".jpg,.jpeg,.png,.webp,image/jpeg,image/png,image/webp";
const MEDIA_ACCEPT = ".jpg,.jpeg,.png,.mp4,.mov,image/jpeg,image/png,video/mp4,video/quicktime";

type View = "clips" | "plan";
type Mode = "artist" | "brand";

export default function Studio() {
  const [audio, setAudio] = useState<File[]>([]);
  const [media, setMedia] = useState<File[]>([]);
  const [poster, setPoster] = useState<File[]>([]);
  const [artistName, setArtistName] = useState("");
  const [trackTitle, setTrackTitle] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [extracting, setExtracting] = useState(false);
  const [videoAsFootage, setVideoAsFootage] = useState(true);
  const [subtitles, setSubtitles] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [job, setJob] = useState<JobStatus | null>(null);
  const [latest, setLatest] = useState<JobStatus | null>(null);
  const [view, setView] = useState<View>("clips");
  const [mode, setMode] = useState<Mode>("artist");
  const [match, setMatch] = useState<{ id: string; hasVideo: boolean } | null>(null);
  const results = useRef<HTMLElement>(null);
  const { user, ready } = useAccount();
  // A job or match opened from the account page (?job= / ?match=), with no
  // files picked here.
  const [opened, setOpened] = useState(false);
  const [openError, setOpenError] = useState<string | null>(null);

  const current = latest ?? job;
  const finished = current?.status === "done" || current?.status === "failed";
  const done = latest?.status === "done" ? latest : null;
  const trackIsVideo = audio.length > 0 && isVideo(audio[0]);
  // The music video given as the track can also be the footage: render lines
  // it up with the song, so the singer stays in sync.
  const footage =
    trackIsVideo && videoAsFootage && !media.some((m) => m.name === audio[0].name && m.size === audio[0].size)
      ? [audio[0], ...media]
      : media;
  // Making clips needs a login; until the session check answers, the form waits.
  const locked = !ready || !user;
  const canSubmit = audio.length > 0 && footage.length > 0 && !submitting && !locked;

  let rulerState: RulerState = "idle";
  if (current) rulerState = current.status === "done" ? "done" : current.status === "failed" ? "failed" : "running";

  // Open a saved job or match from its link, once the session is known (a
  // logged-in user's jobs are read through their account's API).
  useEffect(() => {
    if (!ready) return;
    const q = new URLSearchParams(window.location.search);
    const jobId = q.get("job");
    const matchId = q.get("match");
    if (matchId) {
      setMode("brand");
      setMatch({ id: matchId, hasVideo: false });
      return;
    }
    if (!jobId) return;
    const ctl = new AbortController();
    getJob(jobId, ctl.signal).then(
      (j) => {
        setOpened(true);
        setOpenError(null);
        setJob(j);
        setLatest(j.status === "done" || j.status === "failed" ? j : null);
      },
      (err) => {
        if (ctl.signal.aborted) return;
        setOpenError(
          err instanceof ApiError && err.status === 404
            ? err.message
            : `Couldn't open that job. ${err instanceof Error ? err.message : ""}`.trim(),
        );
      },
    );
    return () => ctl.abort();
  }, [ready]);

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
      let track = audio[0];
      if (isVideo(track)) {
        setExtracting(true);
        try {
          track = await videoToWav(track);
        } finally {
          setExtracting(false);
        }
      }
      const created = await createJob({
        audio: track,
        media: footage,
        artistName: artistName.trim() || undefined,
        trackTitle: trackTitle.trim() || undefined,
        poster: poster[0],
        subtitles,
      });
      setLatest(null);
      setView("clips");
      setOpened(false);
      setJob(created);
      rememberSession(artistName.trim());
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        // The session ran out: nothing was made. Log in, then come back.
        goLogIn();
        return;
      }
      setError(err instanceof Error ? err.message : "Upload failed. Check the API and try again.");
    } finally {
      setSubmitting(false);
    }
  }

  function startOver() {
    setJob(null);
    setLatest(null);
    if (opened) {
      setOpened(false);
      window.history.replaceState(null, "", "/studio");
    }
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

      <div role="tabpanel" id="panel-brand" aria-labelledby="tab-brand" hidden={mode !== "brand"}>
        {match && (
          <BrandResults
            key={match.id}
            matchId={match.id}
            hasVideo={match.hasVideo}
            onEdit={() => {
              setMatch(null);
              if (new URLSearchParams(window.location.search).has("match")) window.history.replaceState(null, "", "/studio");
            }}
          />
        )}
        {/* stays mounted, so "Edit the brief" comes back to what was typed */}
        <div className="desk" hidden={match !== null}>
          <BrandBrief onStarted={(id, hasVideo) => setMatch({ id, hasVideo })} />
        </div>
      </div>

      <div role="tabpanel" id="panel-artist" aria-labelledby="tab-artist" hidden={mode !== "artist"}>
      <div className="desk">
      <BeatRuler state={rulerState} progress={current?.progress} />

      {job ? (
        <section className="jobbar">
          {opened ? (
            <p className="jobbar-files">
              Saved job
              <span>
                {job.id}
                {user && (
                  <>
                    , from <Link href="/account">your account</Link>
                  </>
                )}
              </span>
            </p>
          ) : (
            <p className="jobbar-files">
              {trackTitle.trim() || audio[0]?.name}
              <span>
                {footage.length} photo{footage.length === 1 ? "" : "s"} and clip{footage.length === 1 ? "" : "s"}
                {poster.length > 0 && ", ending on your poster"}
                {!subtitles && ", no subtitles"}
              </span>
            </p>
          )}
          <JobProgress key={job.id} initial={job} onUpdate={setLatest} />
          {finished && (
            <button type="button" className="btn" onClick={startOver}>
              Start over
            </button>
          )}
        </section>
      ) : (
        <>
        {ready && !user && <LoginGate what="make clips" />}
        <form className={`upload${locked ? " is-locked" : ""}`} onSubmit={onSubmit} inert={locked}>
          {openError && (
            <p className="error" role="alert">
              {openError}
            </p>
          )}
          <div className="drops">
            <DropZone
              name="audio"
              step={1}
              art="wave"
              title="Track"
              hint="MP3 or WAV of the full song, or its music video (MP4, MOV)"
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
            <div className="drop-wide">
              <DropZone
                name="poster"
                step={3}
                art="photos"
                title="Poster"
                hint="Optional. Shown at the end of every clip. Vertical 9:16 looks best; other sizes are shown whole over a blurred background."
                accept={POSTER_ACCEPT}
                removable
                files={poster}
                onFiles={setPoster}
              />
            </div>
          </div>
          {trackIsVideo && (
            <label className="check">
              <input
                type="checkbox"
                checked={videoAsFootage}
                onChange={(e) => setVideoAsFootage(e.target.checked)}
              />
              <span>
                Also use this video as footage
                <small>Its sound becomes the track. As footage it stays in sync with the song, so the singer lip-syncs.</small>
              </span>
            </label>
          )}
          <p className="desk-step">
            <StepMark n={4} />
            <span className="drop-title">Details</span>
          </p>
          <div className="switch-row">
            <button
              type="button"
              role="switch"
              id="subtitles-switch"
              className="switch"
              aria-checked={subtitles}
              aria-describedby="subtitles-hint"
              onClick={() => setSubtitles((on) => !on)}
            >
              <span className="switch-track" aria-hidden="true">
                <span className="switch-thumb" />
              </span>
              <span className="switch-label">Subtitles</span>
              <span className="switch-state" aria-hidden="true">
                {subtitles ? "On" : "Off"}
              </span>
            </button>
            <p id="subtitles-hint" className="switch-hint">
              {subtitles
                ? "The lyrics show on the clips that use them."
                : "No lyrics on any clip, and the job is faster. Karaoke clips become photo dumps."}
            </p>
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
            <div className="submit-wrap">
              <p className="hand-note" aria-hidden="true">
                ten clips, all on the beat
                <svg viewBox="0 0 40 34">
                  <path d="M4 4c12 1 22 8 26 22" />
                  <path d="M23 21l7 7 5-9" />
                </svg>
              </p>
              <button type="submit" className="btn btn-primary btn-big" disabled={!canSubmit}>
                {extracting ? "Taking the sound out of the video…" : submitting ? "Uploading" : "Make clips"}
              </button>
            </div>
          </div>
          {user && (
            <p className="saved-note">
              This job will be saved to <Link href="/account">your account</Link>.
            </p>
          )}
          {error && (
            <p className="error" role="alert">
              {error}
            </p>
          )}
        </form>
        </>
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
