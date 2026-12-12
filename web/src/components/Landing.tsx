import Link from "next/link";
import BeatSphere from "./BeatSphere";
import InView from "./InView";
import s from "./landing.module.css";
import SiteHeader from "./SiteHeader";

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

const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
// Example plan: which of the 14 days get a post.
const POST_DAYS = new Set([0, 2, 4, 5, 7, 9, 11, 12, 13]);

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

const MARQUEE = ["POV lyrics", "Beat photo dump", "Drop transition", "Karaoke", "Behind the scenes"];

const STATS: { value: string; label: string }[] = [
  { value: "10+", label: "Clips per track" },
  { value: "9:16", label: "TikTok and Reels" },
  { value: "14", label: "Days planned" },
];

export default function Landing() {
  return (
    <>
      <SiteHeader page="home" />
      <main>
      <div className={s.page}>
        <section className={s.hero} aria-labelledby="hero-title">
          <div className={s.sphereWrap}>
            <BeatSphere />
          </div>
          <p className="label">Beat-synced clips for artists</p>
          <h1 id="hero-title" className={s.wordmark}>
            Off Beat
          </h1>
          <div className={s.heroBottom}>
            <div>
              <p className={`headline ${s.tagline}`}>
                One track in.
                <span className="dim">Ten clips out.</span>
              </p>
              <p className={s.sub}>
                Drop in your track and a few photos or phone clips. Off Beat finds the beats, the
                hook and the drop, cuts 9:16 clips for TikTok and Reels, and writes the captions and
                two weeks of posts.
              </p>
              <div className={s.actions}>
                <Link href="/studio" className="btn btn-primary btn-big">
                  Make clips
                </Link>
                <a href="#how" className="btn btn-big">
                  How it works
                </a>
              </div>
            </div>
            <dl className={s.stats}>
              {STATS.map((st) => (
                <div key={st.label}>
                  <dt className="label">{st.label}</dt>
                  <dd>{st.value}</dd>
                </div>
              ))}
            </dl>
          </div>
        </section>
      </div>

      <div className={s.marquee} aria-hidden="true">
        <div className={s.marqueeTrack}>
          {[0, 1].map((copy) => (
            <span key={copy} className={s.marqueeGroup}>
              {MARQUEE.map((name) => (
                <span key={name}>
                  {name}
                  <i>/</i>
                </span>
              ))}
            </span>
          ))}
        </div>
      </div>

      <div className={s.page}>
        <section className={s.block} aria-labelledby="sheet-title">
          <p className="label">01 / The cut</p>
          <h2 id="sheet-title" className={`headline ${s.heading}`}>
            Every cut
            <span className="dim">on a downbeat.</span>
          </h2>
          <InView className={s.sheetWatch}>
            <CutSheet />
          </InView>
        </section>

        <section id="how" className={`${s.block} ${s.split}`} aria-labelledby="how-title">
          <div>
            <p className="label">02 / How it works</p>
            <h2 id="how-title" className={`headline ${s.heading}`}>
              Three steps.
              <span className="dim">One track.</span>
            </h2>
          </div>
          <ol className={s.steps}>
            {STEPS.map((step, i) => (
              <li key={step.title}>
                <span className="label">Step {i + 1}</span>
                <div>
                  <h3>{step.title}</h3>
                  <p>{step.body}</p>
                </div>
              </li>
            ))}
          </ol>
        </section>

        <section id="templates" className={s.block} aria-labelledby="templates-title">
          <p className="label">03 / Templates</p>
          <h2 id="templates-title" className={`headline ${s.heading}`}>
            Five templates.
            <span className="dim">Pick any.</span>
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
      </div>

      <section id="take-home" className={s.light} aria-labelledby="get-title">
        <div className={`${s.page} ${s.getSplit}`}>
          <div>
            <p className="label">04 / What you get</p>
            <h2 id="get-title" className={`headline ${s.heading}`}>
              What you
              <span className="dim">take home.</span>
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
                <dd>Which clip goes out on which day, so the release keeps moving.</dd>
              </div>
            </dl>
          </div>
          <figure className={s.calendar}>
            <div className={s.calGrid} role="img" aria-label="An example two-week plan with nine posting days.">
              {WEEKDAYS.map((d) => (
                <span key={d} className={s.calHead} aria-hidden>
                  {d}
                </span>
              ))}
              {Array.from({ length: 14 }, (_, i) => (
                <span key={i} className={`${s.calDay} ${POST_DAYS.has(i) ? s.calPost : ""}`} aria-hidden>
                  {i + 1}
                </span>
              ))}
            </div>
            <figcaption className={s.sheetCaption}>An example plan. Filled days get a post.</figcaption>
          </figure>
        </div>
      </section>

      <div className={s.page}>
        <section className={s.closing} aria-labelledby="closing-title">
          <h2 id="closing-title" className={`headline ${s.closingTitle}`}>
            Your next release,
            <span className="dim">cut on the beat.</span>
          </h2>
          <Link href="/studio" className="btn btn-primary btn-big">
            Make clips
          </Link>
        </section>
        <footer className={s.footer}>
          <span>Off Beat</span>
          <span>Built at HACKSTAGE 2026, Bucharest</span>
          <Link href="/studio">Open the studio</Link>
        </footer>
      </div>
      </main>
    </>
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
