import Link from "next/link";
import Hero from "./Hero";
import InView from "./InView";
import s from "./landing.module.css";
import SiteHeader from "./SiteHeader";

// The cut sheet maps one example song: its sections, its beats, and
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

export default function Landing() {
  return (
    <>
      <SiteHeader page="home" />
      <main>
        <div className={s.page}>
          <Hero />
        </div>

        <div className={s.curve} aria-hidden="true" />

        <div className={s.band}>
          <div className={s.page}>
            <section className={s.block} aria-labelledby="sheet-title">
              <div className={s.blockHead}>
                <h2 id="sheet-title" className={s.heading}>
                  Every cut lands on a downbeat
                </h2>
                <p className={s.blockLede}>
                  Off Beat maps the song first, then cuts. This is what it sees in a typical track.
                </p>
              </div>
              <div className={s.sheetWrap}>
                <p className={`${s.note} ${s.noteDrop}`}>
                  this cut lands right on the drop
                  <svg className={s.noteArrow} viewBox="0 0 60 40" aria-hidden="true">
                    <path d="M3 6c14-3 30 2 40 14 4 5 6 9 7 14" />
                    <path d="M42 28l8 7 4-10" />
                  </svg>
                </p>
                <InView className={`${s.sheetWatch} ${s.panel}`}>
                  <CutSheet />
                </InView>
              </div>
            </section>

            <section id="how" className={s.block} aria-labelledby="how-title">
              <div className={s.blockHead}>
                <h2 id="how-title" className={s.heading}>
                  How it works
                </h2>
              </div>
              <ol className={s.steps}>
                {STEPS.map((step, i) => (
                  <li key={step.title}>
                    <span className={s.stepNum} aria-hidden="true">
                      <svg viewBox="0 0 48 48">
                        <path d="M25 4c11 .5 19 8.6 18.6 19.8C43 35 34.5 43.4 23.4 43 12 42.6 4.4 34 5 23 5.6 12.4 13.7 4.6 26.5 5.8c3 .3 5.6 1 7.6 2.1" />
                      </svg>
                      {i + 1}
                    </span>
                    <h3>{step.title}</h3>
                    <p>{step.body}</p>
                  </li>
                ))}
              </ol>
            </section>

            <section id="templates" className={s.block} aria-labelledby="templates-title">
              <div className={s.blockHead}>
                <h2 id="templates-title" className={s.heading}>
                  Five ways to cut a song
                </h2>
                <p className={s.blockLede}>Every run makes clips in all five, so you can see what your audience likes.</p>
              </div>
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

            <section id="take-home" className={`${s.block} ${s.getSplit}`} aria-labelledby="get-title">
              <div>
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
                    <dd>Which clip goes out on which day, so the release keeps moving.</dd>
                  </div>
                </dl>
              </div>
              <figure className={`${s.calendar} ${s.panel}`}>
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
            </section>

            <section className={s.closing} aria-labelledby="closing-title">
              <h2 id="closing-title" className={s.closingTitle}>
                Your next release, cut on the beat.
              </h2>
              <Link href="/studio" className="btn btn-primary btn-big">
                Make clips
              </Link>
            </section>
          </div>
        </div>
      </main>
      <footer className={s.footer}>
        <div className={s.page}>
          <span>Off Beat</span>
          <span>Made at HACKSTAGE 2026 in Bucharest</span>
          <Link href="/studio">Open the studio</Link>
        </div>
      </footer>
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
