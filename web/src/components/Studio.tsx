"use client";

import { useState, type FormEvent } from "react";
import { createJob } from "@/lib/api";
import type { JobStatus } from "@/lib/types";
import BeatRuler, { type RulerState } from "./BeatRuler";
import ClipGrid from "./ClipGrid";
import DropZone from "./DropZone";
import JobProgress from "./JobProgress";
import PostingCalendar from "./PostingCalendar";

const AUDIO_ACCEPT = ".mp3,.wav,audio/mpeg,audio/wav";
const MEDIA_ACCEPT = ".jpg,.jpeg,.png,.mp4,.mov,image/jpeg,image/png,video/mp4,video/quicktime";

const TEMPLATES: { name: string; what: string }[] = [
  { name: "POV lyrics", what: "Your lyric lines over your footage." },
  { name: "Beat photo dump", what: "A new photo on every beat." },
  { name: "Drop transition", what: "The cut lands right on the drop." },
  { name: "Karaoke", what: "Words light up as they are sung." },
  { name: "Behind the scenes", what: "Phone clips, cut to the bar." },
];

export default function Studio() {
  const [audio, setAudio] = useState<File[]>([]);
  const [media, setMedia] = useState<File[]>([]);
  const [artistName, setArtistName] = useState("");
  const [trackTitle, setTrackTitle] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [job, setJob] = useState<JobStatus | null>(null);
  const [latest, setLatest] = useState<JobStatus | null>(null);

  const current = latest ?? job;
  const running = current !== null && current.status !== "done" && current.status !== "failed";
  const canSubmit = audio.length > 0 && media.length > 0 && !submitting && !running;

  let rulerState: RulerState = "idle";
  if (current) {
    rulerState =
      current.status === "done" ? "done" : current.status === "failed" ? "failed" : "running";
  }

  async function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!canSubmit) return;
    setSubmitting(true);
    setError(null);
    setJob(null);
    setLatest(null);
    try {
      const created = await createJob({
        audio: audio[0],
        media,
        artistName: artistName.trim() || undefined,
        trackTitle: trackTitle.trim() || undefined,
      });
      setJob(created);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed. Check the API and try again.");
    } finally {
      setSubmitting(false);
    }
  }

  const done = latest?.status === "done" ? latest : null;

  return (
    <main className="studio">
      <header className="masthead">
        <h1 className="wordmark">
          Off <span className="wordmark-off">Beat</span>
        </h1>
        <p className="tagline">One track in. Ten clips out, every cut on a downbeat.</p>
      </header>

      <BeatRuler state={rulerState} progress={current?.progress} />

      <div className={`deck${job ? "" : " deck-idle"}`}>
        <aside className="deck-side">
          {job ? (
            <JobProgress key={job.id} initial={job} onUpdate={setLatest} />
          ) : (
            <>
              <p className="intro">
                Drop your track and a handful of photos or phone clips. Off Beat finds the beats,
                the hook and the drop, cuts vertical clips for TikTok and Reels, writes the
                captions and plans two weeks of posts.
              </p>
              <h2 className="side-heading">Five ways to cut it</h2>
              <dl className="templates">
                {TEMPLATES.map((t) => (
                  <div key={t.name}>
                    <dt>{t.name}</dt>
                    <dd>{t.what}</dd>
                  </div>
                ))}
              </dl>
            </>
          )}
        </aside>

        <form className="upload" onSubmit={onSubmit}>
          <div className="drops">
            <DropZone
              name="audio"
              title="Track"
              hint="MP3 or WAV, the full song"
              accept={AUDIO_ACCEPT}
              files={audio}
              onFiles={setAudio}
              disabled={running}
            />
            <DropZone
              name="media"
              title="Photos and clips"
              hint="JPG, PNG, MP4 or MOV. Ten or more works best"
              accept={MEDIA_ACCEPT}
              multiple
              files={media}
              onFiles={setMedia}
              disabled={running}
            />
          </div>

          <div className="fields">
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
          </div>

          <div className="submit-row">
            <button type="submit" className="btn btn-primary btn-big" disabled={!canSubmit}>
              {submitting ? "Uploading" : running ? "Making clips" : done ? "Make new clips" : "Make clips"}
            </button>
            {!canSubmit && !submitting && !running && (
              <span className="submit-hint">
                {audio.length === 0 && media.length === 0
                  ? "Add a track and some photos to start."
                  : audio.length === 0
                    ? "Add the track."
                    : "Add at least one photo or clip."}
              </span>
            )}
          </div>

          {error && (
            <p className="error" role="alert">
              {error}
            </p>
          )}
        </form>
      </div>

      {done && (
        <>
          <ClipGrid key={done.id} clips={done.clips} exportUrl={done.export_zip_url} jobId={done.id} />
          <PostingCalendar calendar={done.calendar ?? []} clips={done.clips} />
        </>
      )}
    </main>
  );
}
