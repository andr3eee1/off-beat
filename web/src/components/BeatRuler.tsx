const BEATS_PER_BAR = 4;
const BARS = 16;
const TICKS = BEATS_PER_BAR * BARS;

export type RulerState = "idle" | "running" | "done" | "failed";

interface Props {
  state: RulerState;
  // 0-100; ignored while idle.
  progress?: number;
}

// A row of beat ticks, tall on each downbeat. Idle it is the page's rule;
// once a job runs it fills tick by tick and becomes the progress meter.
export default function BeatRuler({ state, progress = 0 }: Props) {
  const pct = Math.min(100, Math.max(0, progress));
  const lit = state === "idle" ? 0 : state === "done" ? TICKS : Math.floor((pct / 100) * TICKS);
  const meter = state !== "idle";

  return (
    <div
      className={`ruler ruler-${state}`}
      {...(meter
        ? {
            role: "progressbar",
            "aria-label": "Clip progress",
            "aria-valuemin": 0,
            "aria-valuemax": 100,
            "aria-valuenow": pct,
          }
        : { "aria-hidden": true })}
    >
      {Array.from({ length: TICKS }, (_, i) => {
        const beat = i % BEATS_PER_BAR;
        const kind = beat === 0 ? "down" : beat === 2 ? "half" : "beat";
        const cls = [
          "tick",
          `tick-${kind}`,
          i < lit ? "tick-lit" : "",
          state === "running" && i === lit ? "tick-head" : "",
        ]
          .filter(Boolean)
          .join(" ");
        return <span key={i} className={cls} style={{ "--i": i } as React.CSSProperties} />;
      })}
    </div>
  );
}
