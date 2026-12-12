"use client";

import { useState, type FormEvent } from "react";
import { createJob } from "@/lib/api";
import type { JobStatus } from "@/lib/types";
import ClipGrid from "./ClipGrid";
import JobProgress from "./JobProgress";
import PostingCalendar from "./PostingCalendar";

const AUDIO_ACCEPT = ".mp3,.wav,audio/mpeg,audio/wav";
const MEDIA_ACCEPT = ".jpg,.jpeg,.png,.mp4,.mov,image/jpeg,image/png,video/mp4,video/quicktime";

export default function UploadForm() {
  const [audio, setAudio] = useState<File | null>(null);
  const [media, setMedia] = useState<File[]>([]);
  const [artistName, setArtistName] = useState("");
  const [trackTitle, setTrackTitle] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [job, setJob] = useState<JobStatus | null>(null);
  const [result, setResult] = useState<JobStatus | null>(null);

  const canSubmit = audio !== null && media.length > 0 && !submitting;

  async function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!audio || media.length === 0) return;
    setSubmitting(true);
    setError(null);
    setJob(null);
    setResult(null);
    try {
      const created = await createJob({
        audio,
        media,
        artistName: artistName.trim() || undefined,
        trackTitle: trackTitle.trim() || undefined,
      });
      setJob(created);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <>
      <form className="upload" onSubmit={onSubmit}>
        <label className="field">
          <span>Track (.mp3 / .wav)</span>
          <input
            type="file"
            name="audio"
            accept={AUDIO_ACCEPT}
            required
            onChange={(e) => setAudio(e.target.files?.[0] ?? null)}
          />
        </label>

        <label className="field">
          <span>Photos and clips</span>
          <input
            type="file"
            name="media"
            accept={MEDIA_ACCEPT}
            multiple
            required
            onChange={(e) => setMedia(Array.from(e.target.files ?? []))}
          />
          {media.length > 0 && (
            <small>
              {media.length} file{media.length === 1 ? "" : "s"} selected
            </small>
          )}
        </label>

        <div className="row">
          <label className="field">
            <span>Artist name</span>
            <input
              type="text"
              name="artist_name"
              value={artistName}
              onChange={(e) => setArtistName(e.target.value)}
              placeholder="Optional"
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
            />
          </label>
        </div>

        <button type="submit" disabled={!canSubmit}>
          {submitting ? "Uploading..." : "Make clips"}
        </button>

        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        {job && <JobProgress key={job.id} initial={job} onUpdate={setResult} />}
      </form>
      {result?.status === "done" && (
        <>
          <ClipGrid
            key={result.id}
            clips={result.clips}
            exportUrl={result.export_zip_url}
            jobId={result.id}
          />
          <PostingCalendar calendar={result.calendar ?? []} clips={result.clips} />
        </>
      )}
    </>
  );
}
