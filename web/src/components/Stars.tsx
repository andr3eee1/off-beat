// A field of small hand-drawn sparkles behind every page. They "boil" like
// hand-animated line work (a jump every few frames, not a smooth tween), and
// a few of them pulse on the beat. Positions come from a fixed seed, so the
// server and the browser draw the same sky.

const COUNT = 46;

function rng(seed: number) {
  return () => {
    seed = (seed * 16807) % 2147483647;
    return (seed - 1) / 2147483646;
  };
}

// Slightly lopsided four-point star, like one drawn with a pen.
const SPARKLE = "M12 1.5c.6 4.6 2.4 8 9.8 10.3-7.1 1.6-9 5-9.6 10.7-.9-5.6-3-9-10.2-10.4 7.3-2 9.3-5.8 10-10.6z";

const TONES = ["var(--star-a)", "var(--star-b)", "var(--star-c)"];

const stars = (() => {
  const r = rng(20261212);
  return Array.from({ length: COUNT }, (_, i) => {
    const size = 6 + Math.round(r() * r() * 14);
    return {
      left: `${(r() * 100).toFixed(2)}%`,
      top: `${(r() * 100).toFixed(2)}%`,
      size,
      tone: TONES[i % 3 === 0 ? 1 : i % 5 === 0 ? 2 : 0],
      tilt: Math.round(r() * 40 - 20),
      boil: (0.32 + r() * 0.3).toFixed(2),
      delay: (-r() * 3).toFixed(2),
      // Every seventh star pulses on the beat; the rest twinkle on their own.
      beat: i % 7 === 0,
      twinkle: (2.4 + r() * 3.2).toFixed(2),
      dot: i % 4 === 3,
    };
  });
})();

export default function Stars() {
  return (
    <div className="stars" aria-hidden="true">
      {stars.map((s, i) => (
        <span
          key={i}
          className={`star ${s.beat ? "star-beat" : ""}`}
          style={
            {
              left: s.left,
              top: s.top,
              "--size": `${s.dot ? Math.max(3, s.size / 3) : s.size}px`,
              "--tone": s.tone,
              "--tilt": `${s.tilt}deg`,
              "--boil": `${s.boil}s`,
              "--twinkle": `${s.twinkle}s`,
              "--delay": `${s.delay}s`,
            } as React.CSSProperties
          }
        >
          {s.dot ? (
            <i className="star-dot" />
          ) : (
            <svg viewBox="0 0 24 24">
              <path d={SPARKLE} />
            </svg>
          )}
        </span>
      ))}
    </div>
  );
}
