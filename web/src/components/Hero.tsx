"use client";

import Link from "next/link";
import { useEffect, useRef, useState, type PointerEvent } from "react";
import { LAST_SESSION_KEY, type LastSession } from "@/lib/session";
import s from "./landing.module.css";

// One bar at 120 BPM: the phrase and the front card change on every bar.
const BAR_MS = 2000;

const CARDS: { phrase: string; name: string; look: string }[] = [
  { phrase: "POV lyric clips", name: "POV lyrics", look: "lookPov" },
  { phrase: "karaoke clips", name: "Karaoke", look: "lookKaraoke" },
  { phrase: "drop transitions", name: "Drop transition", look: "lookDrop" },
  { phrase: "beat photo dumps", name: "Beat photo dump", look: "lookDump" },
  { phrase: "behind-the-scenes cuts", name: "Behind the scenes", look: "lookBts" },
];

export default function Hero() {
  const [active, setActive] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [returning, setReturning] = useState<LastSession | null>(null);
  const stage = useRef<HTMLDivElement>(null);

  // Motion starts only if the visitor has not asked for less of it.
  useEffect(() => {
    setPlaying(!window.matchMedia("(prefers-reduced-motion: reduce)").matches);
    try {
      const raw = localStorage.getItem(LAST_SESSION_KEY);
      if (raw) setReturning(JSON.parse(raw) as LastSession);
    } catch {
      // No saved session, or storage is blocked: show the first-visit hero.
    }
  }, []);

  useEffect(() => {
    if (!playing) return;
    const t = setInterval(() => setActive((i) => (i + 1) % CARDS.length), BAR_MS);
    return () => clearInterval(t);
  }, [playing]);

  // A slight tilt toward the pointer gives the card stack depth.
  function tilt(e: PointerEvent<HTMLDivElement>) {
    if (!playing || e.pointerType !== "mouse" || !stage.current) return;
    const r = stage.current.getBoundingClientRect();
    const x = (e.clientX - r.left) / r.width - 0.5;
    const y = (e.clientY - r.top) / r.height - 0.5;
    stage.current.style.setProperty("--ry", `${x * 10}deg`);
    stage.current.style.setProperty("--rx", `${y * -8}deg`);
  }

  function resetTilt() {
    stage.current?.style.setProperty("--ry", "0deg");
    stage.current?.style.setProperty("--rx", "0deg");
  }

  return (
    <section className={s.hero} aria-labelledby="hero-title">
      <div className={s.glow} aria-hidden="true" />
      <div className={s.heroCopy}>
        {returning && (
          <p className={s.welcome}>
            Welcome back{returning.artist ? `, ${returning.artist}` : ""}. Your studio is one click away.
          </p>
        )}
        <h1 id="hero-title" className={s.title}>
          <span className="visually-hidden">Turn one track into ten beat-synced clips.</span>
          <span aria-hidden="true">
            Turn one track into
            <span className={s.kinetic}>
              <span key={active} className={s.kineticWord}>
                {CARDS[active].phrase}
              </span>
            </span>
          </span>
        </h1>
        <p className={s.lede}>
          Drop in your song and a few photos or phone clips. Off Beat finds the beats, the hook and
          the drop, cuts ten 9:16 clips on the downbeats, and writes the captions and two weeks of
          posts.
        </p>
        <div className={s.actions}>
          <Link href="/studio" className="btn btn-primary btn-big">
            {returning ? "Back to your studio" : "Make clips"}
          </Link>
          <a href="#how" className="btn btn-big">
            See how it works
          </a>
        </div>
      </div>

      <div className={s.stageWrap}>
        <p className={s.note}>
          all five looks, every run
          <svg className={s.noteArrow} viewBox="0 0 60 40" aria-hidden="true">
            <path d="M3 6c14-3 30 2 40 14 4 5 6 9 7 14" />
            <path d="M42 28l8 7 4-10" />
          </svg>
        </p>
        <div
          ref={stage}
          className={s.stage}
          onPointerMove={tilt}
          onPointerLeave={resetTilt}
          aria-hidden="true"
        >
          {CARDS.map((card, i) => {
            // Offset from the front card, wrapped so the fan stays balanced.
            let o = i - active;
            if (o > 2) o -= CARDS.length;
            if (o < -2) o += CARDS.length;
            const style = {
              "--o": o,
              "--abs": Math.abs(o),
              zIndex: 10 - Math.abs(o),
            } as React.CSSProperties;
            return (
              <div key={card.name} className={`${s.card} ${o === 0 ? s.cardFront : ""}`} style={style}>
                <div className={`${s.cardArt} ${s[card.look]}`}>
                  <CardArt look={card.look} />
                </div>
                <div className={s.cardMeta}>
                  <span>{card.name}</span>
                  <span className={s.cardBeats}>
                    {Array.from({ length: 8 }, (_, b) => (
                      <i key={b} />
                    ))}
                  </span>
                </div>
              </div>
            );
          })}
        </div>
        <button
          type="button"
          className={s.motionBtn}
          onClick={() => {
            setPlaying((p) => !p);
            resetTilt();
          }}
          aria-pressed={!playing}
        >
          {playing ? "Pause motion" : "Play motion"}
        </button>
      </div>
    </section>
  );
}

function CardArt({ look }: { look: string }) {
  switch (look) {
    case "lookPov":
      return <span className={s.povLine}>pov: you wrote this at 3am</span>;
    case "lookKaraoke":
      return (
        <span className={s.karaokeLine}>
          <b>every word</b> lights up
        </span>
      );
    case "lookDrop":
      return <span className={s.dropCut} />;
    case "lookDump":
      return (
        <>
          <span />
          <span />
          <span />
          <span />
        </>
      );
    default:
      return <span className={s.btsTag}>take 14</span>;
  }
}
