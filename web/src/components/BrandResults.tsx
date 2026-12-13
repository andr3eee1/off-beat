"use client";

import { useEffect, useRef, useState } from "react";
import { ApiError, apiUrl, getBrandMatch } from "@/lib/api";
import { copyText } from "@/lib/clipboard";
import type { BrandMatch, BrandMatchStage, ParsedBrief, Quote, TrackFlag, TrackMatch } from "@/lib/types";

const POLL_MS = 1000;
const MAX_POLL_ERRORS = 5;
const CUT_LENGTHS = ["30", "15", "6"] as const;
type CutLength = (typeof CUT_LENGTHS)[number];

const STEPS: { stage: BrandMatchStage; label: string; video?: boolean }[] = [
  { stage: "parsing_brief", label: "Reading the brief" },
  { stage: "ranking", label: "Searching the catalogue" },
  { stage: "cutting", label: "Cutting to length" },
  { stage: "syncing", label: "Syncing to your ad", video: true },
  { stage: "quoting", label: "Pricing the licence" },
];

const FINAL: BrandMatchStage[] = ["done", "failed"];

const euros = (n: number, cents = false) =>
  `€${n.toLocaleString("en-GB", { minimumFractionDigits: cents ? 2 : 0, maximumFractionDigits: cents ? 2 : 0 })}`;

const clock = (sec: number) => `${Math.floor(sec / 60)}:${String(Math.floor(sec % 60)).padStart(2, "0")}`;

const KIND: Record<TrackFlag["kind"], string> = { lyrics: "Lyrics", licence: "Licence", genre: "Genre" };

const blocked = (t: TrackMatch) => t.flags.some((f) => f.severity === "block");

interface Props {
  matchId: string;
  hasVideo: boolean;
  onEdit: () => void;
}

// Polls GET /brand/matches/{id} until the match is done or failed, then shows
// the tracks that fit, the ones filtered out and why, the cuts, the quote and
// the licence draft.
export default function BrandResults({ matchId, hasVideo, onEdit }: Props) {
  const [match, setMatch] = useState<BrandMatch | null>(null);
  const [pollError, setPollError] = useState<string | null>(null);
  const [playing, setPlaying] = useState<{ track: string; length: CutLength } | null>(null);
  const audio = useRef<HTMLAudioElement>(null);

  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    let failures = 0;

    async function poll() {
      try {
        const next = await getBrandMatch(matchId, controller.signal);
        failures = 0;
        setPollError(null);
        setMatch(next);
        if (FINAL.includes(next.status)) return;
      } catch (err) {
        if (controller.signal.aborted) return;
        // Not this account's (404) or logged out (401): asking again won't help.
        if (err instanceof ApiError && (err.status === 404 || err.status === 401)) {
          setPollError(err.message);
          return;
        }
        failures += 1;
        const message = err instanceof Error ? err.message : "Lost connection";
        if (failures >= MAX_POLL_ERRORS) {
          setPollError(`${message}. Stopped checking.`);
          return;
        }
        setPollError(`${message}. Retrying.`);
      }
      timer = setTimeout(poll, POLL_MS);
    }

    poll();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [matchId]);

  // One player for every cut, so starting one stops the last.
  function play(track: TrackMatch, length: CutLength) {
    const el = audio.current;
    const url = track.cuts[length];
    if (!el || !url) return;
    if (playing?.track === track.track_id && playing.length === length) {
      el.pause();
      setPlaying(null);
      return;
    }
    el.src = apiUrl(url);
    el.currentTime = 0;
    el.play().then(
      () => setPlaying({ track: track.track_id, length }),
      () => setPlaying(null),
    );
  }

  const status = match?.status ?? "queued";
  const steps = STEPS.filter((s) => !s.video || hasVideo || status === "syncing");
  const current = steps.findIndex((s) => s.stage === status);
  const fits = match?.results.filter((t) => !blocked(t)) ?? [];
  const out = match?.results.filter(blocked) ?? [];
  const asked = match?.parsed_brief?.length;

  return (
    <>
      <div className="desk">
      <audio ref={audio} onEnded={() => setPlaying(null)} hidden />

      <section className="jobbar">
        <div className="progress" aria-live="polite">
          {status === "failed" ? (
            <span className="progress-pct">Stopped</span>
          ) : status === "done" ? (
            <span className="progress-label">
              {fits.length === 0
                ? "No track fits this brief"
                : `${fits.length} track${fits.length === 1 ? "" : "s"} fit${fits.length === 1 ? "s" : ""}`}
              {out.length > 0 && `, ${out.length} filtered out`}
            </span>
          ) : (
            <>
              <span className="progress-pct">{Math.min(100, Math.max(0, match?.progress ?? 0))}%</span>
              {current < 0 && <span className="progress-label">Queued</span>}
              <ol className="steps" aria-label="Steps">
                {steps.map((step, i) => (
                  <li
                    key={step.stage}
                    className={i < current ? "step-done" : i === current ? "step-active" : undefined}
                    aria-current={i === current ? "step" : undefined}
                  >
                    {step.label}
                  </li>
                ))}
              </ol>
            </>
          )}
          {status === "failed" && (
            <p className="error" role="alert">
              {match?.error || "The match stopped before any track was found. Try the brief again."}
            </p>
          )}
          {pollError && <p className="error">{pollError}</p>}
        </div>
        <button
          type="button"
          className="btn"
          onClick={() => {
            audio.current?.pause();
            onEdit();
          }}
        >
          Edit the brief
        </button>
      </section>
      </div>

      <div className="match">

      {match?.parsed_brief && <BriefRead brief={match.parsed_brief} />}

      {status === "done" && fits.length === 0 && (
        <div className="match-empty">
          <p className="match-empty-title">No track in the catalogue fits this brief.</p>
          <p>
            {out.length > 0
              ? "The closest ones are below, with what rules them out. Loosening that part of the brief can bring them back."
              : "Try fewer exclusions, or a wider mood."}
          </p>
        </div>
      )}

      {fits.length > 0 && (
        <ol className="tracks" aria-label="Tracks that fit">
          {fits.map((t) => (
            <li key={t.track_id} className="track">
              <TrackCard
                track={t}
                asked={asked}
                playing={playing?.track === t.track_id ? playing.length : null}
                onPlay={(l) => play(t, l)}
              />
            </li>
          ))}
        </ol>
      )}

      {out.length > 0 && (
        <details className="filtered" open={fits.length === 0}>
          <summary>
            Filtered out <span>{out.length}</span>
          </summary>
          <ul>
            {out.map((t) => (
              <li key={t.track_id}>
                <p className="filtered-name">
                  {t.title} <span>{t.artist}</span>
                </p>
                {t.flags
                  .filter((f) => f.severity === "block")
                  .map((f, i) => (
                    <Flag key={i} flag={f} />
                  ))}
              </li>
            ))}
          </ul>
        </details>
      )}
      </div>
    </>
  );
}

function BriefRead({ brief }: { brief: ParsedBrief }) {
  const facts: [string, string][] = [
    ["Mood", brief.moods.join(", ")],
    ["Energy", brief.energy],
    ["Vocals", brief.vocals === "any" ? "any" : brief.vocals],
    ["Length", `${brief.length} s`],
    ["Runs on", brief.media.map((m) => (m === "tv" ? "TV" : m)).join(", ")],
    ["Where", brief.territories.join(", ")],
    ["For", `${brief.months} month${brief.months === 1 ? "" : "s"}${brief.exclusive ? ", exclusive" : ""}`],
  ];
  if (brief.genres_excluded.length) facts.push(["Not", brief.genres_excluded.join(", ")]);
  if (brief.lyric_exclusions.length) facts.push(["Lyrics avoid", brief.lyric_exclusions.join(", ")]);
  return (
    <section className="brief-read" aria-label="What we read from the brief">
      <p className="brief-read-title">What we read from the brief</p>
      <dl>
        {facts.map(([k, v]) => (
          <div key={k}>
            <dt>{k}</dt>
            <dd>{v}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

function Flag({ flag }: { flag: TrackFlag }) {
  return (
    <p className={`flag flag-${flag.severity}`}>
      <span className="flag-kind">
        {KIND[flag.kind]}
        {flag.at_sec !== undefined && ` at ${clock(flag.at_sec)}`}
      </span>
      {flag.detail}
    </p>
  );
}

interface CardProps {
  track: TrackMatch;
  asked?: number;
  playing: CutLength | null;
  onPlay: (length: CutLength) => void;
}

function TrackCard({ track, asked, playing, onPlay }: CardProps) {
  const warns = track.flags.filter((f) => f.severity === "warn");
  return (
    <article className="track-card">
      <header className="track-head">
        <span className="track-rank" aria-label={`Rank ${track.rank}`}>
          {track.rank}
        </span>
        <div className="track-name">
          <h3>{track.title}</h3>
          <p>{track.artist}</p>
        </div>
        {track.quote && <p className="track-fee">{euros(track.quote.fee_eur)}</p>}
      </header>

      <ul className="track-reasons">
        {track.reasons.map((r) => (
          <li key={r}>{r}</li>
        ))}
      </ul>

      {warns.length > 0 && (
        <div className="track-flags">
          {warns.map((f, i) => (
            <Flag key={i} flag={f} />
          ))}
        </div>
      )}

      <div className="track-body">
        <div className="track-listen">
          <p className="track-label">Cuts</p>
          <div className="cuts">
            {CUT_LENGTHS.filter((l) => track.cuts[l]).map((l) => (
              <button
                key={l}
                type="button"
                className={`cut${playing === l ? " cut-on" : ""}${String(asked) === l ? " cut-asked" : ""}`}
                aria-pressed={playing === l}
                aria-label={`${playing === l ? "Stop" : "Play"} the ${l} second cut of ${track.title}`}
                onClick={() => onPlay(l)}
              >
                <svg viewBox="0 0 16 16" aria-hidden="true">
                  {playing === l ? <path d="M4 3h3v10H4zM9 3h3v10H9z" /> : <path d="M4 2.5v11l9.5-5.5z" />}
                </svg>
                {l} s
              </button>
            ))}
          </div>
          {track.synced_video_url && (
            <>
              <p className="track-label">Your ad with this track</p>
              <video className="track-video" src={apiUrl(track.synced_video_url)} controls playsInline preload="metadata" />
            </>
          )}
        </div>

        {track.quote && <QuoteBox quote={track.quote} />}
      </div>

      {track.licence_text && <Licence text={track.licence_text} title={track.title} />}
    </article>
  );
}

function QuoteBox({ quote }: { quote: Quote }) {
  const b = quote.breakdown;
  const factors: [string, number][] = [
    ["territory", b.territory],
    ["media", b.media],
    ["term", b.term],
    ["length", b.length],
    ["exclusive", b.exclusive],
  ];
  return (
    <div className="quote">
      <p className="track-label">Quote</p>
      <p className="quote-fee">{euros(quote.fee_eur)}</p>
      <p className="quote-math">
        {euros(b.base_eur)} base
        {factors
          .filter(([, v]) => v !== 1)
          .map(([k, v]) => (
            <span key={k}>
              {" "}
              × {v} {k}
            </span>
          ))}
      </p>
      <table className="splits">
        <caption className="visually-hidden">Who gets what</caption>
        <thead>
          <tr>
            <th scope="col">Party</th>
            <th scope="col">Role</th>
            <th scope="col">Share</th>
            <th scope="col">Amount</th>
          </tr>
        </thead>
        <tbody>
          {quote.splits.map((s, i) => (
            <tr key={i}>
              <td>{s.party}</td>
              <td>{s.role}</td>
              <td>{s.percent}%</td>
              <td>{euros(s.amount_eur, true)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Licence({ text, title }: { text: string; title: string }) {
  const [copied, setCopied] = useState<boolean | null>(null);
  useEffect(() => {
    if (copied === null) return;
    const t = setTimeout(() => setCopied(null), 2000);
    return () => clearTimeout(t);
  }, [copied]);
  return (
    <div className="licence">
      <details>
        <summary>Licence draft</summary>
        <pre>{text}</pre>
      </details>
      <button
        type="button"
        className={`btn licence-copy${copied ? " licence-copied" : ""}`}
        aria-label={`Copy the licence draft for ${title}`}
        onClick={async () => setCopied(await copyText(text))}
      >
        {copied ? "Copied" : copied === false ? "Copy failed, select the text" : "Copy"}
      </button>
      <span className="visually-hidden" aria-live="polite">
        {copied ? "Licence copied" : ""}
      </span>
    </div>
  );
}
