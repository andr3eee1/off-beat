import Link from "next/link";
import type { CalendarEntry, Clip, ClipTemplate } from "@/lib/types";
import PostingCalendar from "./PostingCalendar";
import s from "./landing.module.css";

// The hero is a cut sheet for one example song: its sections, its beats, and
// the clips Off Beat cuts from it. Every clip starts and ends on a downbeat.
const BARS = 32;
const BEATS_PER_BAR = 4;

const SECTIONS: { name: string; start: number; end: number; tone?: "hook" | "drop" }[] = [
  { name: "Intro", start: 0, end: 4 },
  { name: "Verse", start: 4, end: 12 },
  { name: "Pre-chorus", start: 12, end: 14 },
  { name: "Hook", start: 14, end: 22, tone: "hook" },
  { name: "Bridge", start: 22, end: 24 },
  { name: "Drop", start: 24, end: 32, tone: "drop" },
];

// At 120 BPM one bar is 2 seconds.
const CLIPS: { name: string; start: number; end: number; row: 0 | 1 }[] = [
  { name: "POV lyrics", start: 4, end: 10, row: 0 },
  { name: "Photo dump", start: 10, end: 14, row: 0 },
  { name: "Karaoke", start: 14, end: 22, row: 0 },
  { name: "Behind the scenes", start: 18, end: 24, row: 1 },
  { name: "Drop transition", start: 24, end: 30, row: 0 },
];

const STEPS: { title: string; body: string }[] = [
  {
    title: "Add your track and footage",
    body: "An MP3 or WAV of the full song, plus ten or so photos or phone clips.",
  },
  {
    title: "Off Beat listens",
    body: "It maps every beat and downbeat, finds the hook, the drop and each section, and times the lyrics word by word.",
  },
  {
    title: "Get clips and a plan",
    body: "Ten or more vertical clips, 7 to 20 seconds each, with captions, hashtags and two weeks of posts. Download it all as one zip.",
  },
];

const TEMPLATES: { name: string; what: string; look: string }[] = [
  { name: "POV lyrics", what: "Your lyric lines over your footage.", look: "lookPov" },
  { name: "Beat photo dump", what: "A new photo on every beat.", look: "lookDump" },
  { name: "Drop transition", what: "The cut lands right on the drop.", look: "lookDrop" },
  { name: "Karaoke", what: "Words light up as they are sung.", look: "lookKaraoke" },
  { name: "Behind the scenes", what: "Phone clips, cut to the bar.", look: "lookBts" },
];

// Example two-week plan, shown with the studio's own calendar component.
const PLAN: [day: number, template: ClipTemplate, platform: CalendarEntry["platform"], time: string][] = [
  [1, "pov_lyrics", "tiktok", "19:00"],
  [2, "photo_dump", "instagram_reels", "18:30"],
  [4, "karaoke", "tiktok", "20:00"],
  [6, "drop_transition", "tiktok", "21:00"],
  [7, "behind_the_scenes", "instagram_reels", "12:00"],
  [9, "karaoke", "instagram_reels", "18:30"],
  [11, "pov_lyrics", "tiktok", "19:30"],
  [13, "drop_transition", "instagram_reels", "20:00"],
  [14, "photo_dump", "tiktok", "17:00"],
];
const EXAMPLE_CLIPS: Clip[] = PLAN.map(([day, template]) => ({
  id: `example_${day}`,
  template,
  url: "",
  duration_sec: 12,
  caption: "",
  hashtags: [],
}));
const EXAMPLE_CALENDAR: CalendarEntry[] = PLAN.map(([day, , platform, time]) => ({
  day,
  clip_id: `example_${day}`,
  platform,
  best_time: time,
}));

const pct = (bar: number) => `${(bar / BARS) * 100}%`;

function CutSheet() {
  const ticks = Array.from({ length: BARS * BEATS_PER_BAR }, (_, i) => i);
  return (
    <figure className={s.sheet}>
      <div
        className={s.lanes}
        role="img"
        aria-label="An example song mapped into intro, verse, pre-chorus, hook, bridge and drop, with five clips that each start and end on a downbeat."
      >
        <div className={s.sectionLane} aria-hidden>
          {SECTIONS.map((sec) => (
            <span
              key={sec.name}
              className={`${s.section} ${sec.tone ? s[sec.tone] : ""}`}
              style={{ left: pct(sec.start), width: pct(sec.end - sec.start) }}
            >
              {sec.name}
            </span>
          ))}
        </div>

        <div className={s.beatLane} aria-hidden>
          {ticks.map((i) => (
            <span
              key={i}
              className={i % BEATS_PER_BAR === 0 ? s.downbeat : s.beat}
              style={{ left: pct(i / BEATS_PER_BAR) }}
            />
          ))}
        </div>

        <div className={s.clipLane} aria-hidden>
          {CLIPS.map((c) => (
            <span
              key={c.name}
              className={`${s.clip} ${c.row ? s.rowB : ""}`}
              style={
                {
                  left: pct(c.start),
                  width: pct(c.end - c.start),
                  "--at": c.start / BARS,
                } as React.CSSProperties
              }
            >
              <span className={s.clipName}>{c.name}</span>
              <span className={s.clipLen}>{(c.end - c.start) * 2}s</span>
            </span>
          ))}
        </div>

        <span className={s.playhead} aria-hidden />
      </div>
      <figcaption className={s.sheetCaption}>
        An example song at 120 BPM. Tall marks are downbeats, and every cut sits on one.
      </figcaption>
    </figure>
  );
}

export default function Landing() {
  return (
    <main className={s.page}>
      <header className="masthead">
        <p className="wordmark">
          Off <span className="wordmark-off">Beat</span>
        </p>
        <p className="tagline">One track in. Ten clips out, every cut on a downbeat.</p>
      </header>

      <section className={s.hero} aria-labelledby="hero-title">
        <div className={s.heroTop}>
          <h1 id="hero-title" className={s.headline}>
            Your track, cut into clips for TikTok and Reels.
          </h1>
          <div className={s.heroCopy}>
            <p className={s.sub}>
              Drop in your track and a few photos or phone clips. Off Beat finds the beats, the
              hook and the drop, cuts 9:16 clips on the downbeats, and writes the captions and two
              weeks of posts.
            </p>
            <div className={s.actions}>
              <Link href="/studio" className="btn btn-primary btn-big">
                Make clips
              </Link>
              <a href="#how" className={s.quiet}>
                How it works
              </a>
            </div>
          </div>
        </div>
        <CutSheet />
      </section>

      <section id="how" className={s.block} aria-labelledby="how-title">
        <h2 id="how-title" className={s.heading}>
          How it works
        </h2>
        <ol className={s.steps}>
          {STEPS.map((step) => (
            <li key={step.title}>
              <h3>{step.title}</h3>
              <p>{step.body}</p>
            </li>
          ))}
        </ol>
      </section>

      <section className={s.block} aria-labelledby="templates-title">
        <h2 id="templates-title" className={s.heading}>
          Five ways to cut it
        </h2>
        <ul className={s.templates}>
          {TEMPLATES.map((t) => (
            <li key={t.name}>
              <div className={`${s.phone} ${s[t.look]}`} aria-hidden>
                <TemplateLook look={t.look} />
              </div>
              <h3>{t.name}</h3>
              <p>{t.what}</p>
            </li>
          ))}
        </ul>
      </section>

      <section className={s.block} aria-labelledby="get-title">
        <h2 id="get-title" className={s.heading}>
          What you take home
        </h2>
        <dl className={s.gets}>
          <div>
            <dt>Clips</dt>
            <dd>1080 by 1920 MP4s, 7 to 20 seconds, ready to post.</dd>
          </div>
          <div>
            <dt>Captions and hashtags</dt>
            <dd>Written for each clip, from the song’s lyrics and mood.</dd>
          </div>
          <div>
            <dt>A two-week calendar</dt>
            <dd>Which clip goes out where and when, so the release keeps moving.</dd>
          </div>
        </dl>
        <figure className={s.planFigure}>
          <PostingCalendar calendar={EXAMPLE_CALENDAR} clips={EXAMPLE_CLIPS} />
          <figcaption className={s.sheetCaption}>An example plan, as the studio shows it.</figcaption>
        </figure>
      </section>

      <section className={s.closing} aria-labelledby="closing-title">
        <h2 id="closing-title" className={s.closingTitle}>
          Your next release, cut on the beat.
        </h2>
        <Link href="/studio" className="btn btn-primary btn-big">
          Make clips
        </Link>
      </section>
    </main>
  );
}

function TemplateLook({ look }: { look: string }) {
  switch (look) {
    case "lookPov":
      return <span className={s.povLine}>pov: you wrote this at 3am</span>;
    case "lookDump":
      return (
        <>
          <span />
          <span />
          <span />
          <span />
        </>
      );
    case "lookDrop":
      return <span className={s.dropCut} />;
    case "lookKaraoke":
      return (
        <span className={s.karaokeLine}>
          <b>every word</b> lights up
        </span>
      );
    default:
      return <span className={s.btsTag}>take 14</span>;
  }
}
