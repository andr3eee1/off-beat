// A step number with a pen circle drawn round it, open where the pen lifted.
// Each number turns the circle a little, so no two look stamped.
export default function StepMark({ n }: { n: number }) {
  return (
    <span className="step-mark" aria-hidden="true">
      <svg viewBox="0 0 48 48" style={{ transform: `rotate(${n * 110}deg)` }}>
        <path d="M25 4c11 .5 19 8.6 18.6 19.8C43 35 34.5 43.4 23.4 43 12 42.6 4.4 34 5 23 5.6 12.4 13.7 4.6 26.5 5.8c3 .3 5.6 1 7.6 2.1" />
      </svg>
      {n}
    </span>
  );
}
