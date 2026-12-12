"use client";

import { useEffect, useRef } from "react";

const POINTS = 1100;
const BPM = 120;
const BEAT_MS = 60_000 / BPM;
const SPIN = 0.00012; // radians per ms

// Points spread evenly over a sphere (Fibonacci lattice).
function lattice(n: number): [number, number, number][] {
  const pts: [number, number, number][] = [];
  const golden = Math.PI * (3 - Math.sqrt(5));
  for (let i = 0; i < n; i++) {
    const y = 1 - (i / (n - 1)) * 2;
    const r = Math.sqrt(1 - y * y);
    const t = golden * i;
    pts.push([Math.cos(t) * r, y, Math.sin(t) * r]);
  }
  return pts;
}

// A sphere of dots that turns slowly and kicks outward on every beat at
// 120 BPM, harder on each downbeat. Static when reduced motion is on.
export default function BeatSphere() {
  const canvas = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const el = canvas.current;
    const ctx = el?.getContext("2d");
    if (!el || !ctx) return;

    const pts = lattice(POINTS);
    // A few dots catch the beat in yellow.
    const accent = pts.map((_, i) => i % 19 === 0);
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    let raf = 0;
    let visible = true;
    let size = 0;
    const start = performance.now();

    function resize() {
      if (!el || !ctx) return;
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      size = el.clientWidth;
      el.width = size * dpr;
      el.height = size * dpr;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }

    function draw(now: number) {
      if (!ctx) return;
      const t = now - start;
      const beat = Math.floor(t / BEAT_MS);
      const since = (t % BEAT_MS) / BEAT_MS;
      const strength = beat % 4 === 0 ? 0.09 : 0.04;
      const kick = reduce ? 0 : strength * Math.exp(-since * 7);
      const angle = reduce ? 0.6 : t * SPIN;
      const cos = Math.cos(angle);
      const sin = Math.sin(angle);
      const tilt = 0.35;
      const ct = Math.cos(tilt);
      const st = Math.sin(tilt);
      const c = size / 2;
      const radius = size * 0.42 * (1 + kick);

      ctx.clearRect(0, 0, size, size);
      for (let i = 0; i < pts.length; i++) {
        const [x0, y0, z0] = pts[i];
        const x1 = x0 * cos - z0 * sin;
        const z1 = x0 * sin + z0 * cos;
        const y2 = y0 * ct - z1 * st;
        const z2 = y0 * st + z1 * ct;
        const depth = (z2 + 1) / 2; // 0 back, 1 front
        const lit = accent[i] && kick > 0.03;
        ctx.globalAlpha = 0.12 + depth * 0.78;
        ctx.fillStyle = lit ? "#ffd400" : "#ffffff";
        const r = 0.5 + depth * 1.3;
        ctx.beginPath();
        ctx.arc(c + x1 * radius, c + y2 * radius, r, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.globalAlpha = 1;
      if (!reduce && visible) raf = requestAnimationFrame(draw);
    }

    resize();
    const ro = new ResizeObserver(() => {
      resize();
      if (reduce) draw(performance.now());
    });
    ro.observe(el);

    // Only animate while the hero is on screen.
    const io = new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting;
      cancelAnimationFrame(raf);
      if (visible || reduce) raf = requestAnimationFrame(draw);
    });
    io.observe(el);

    return () => {
      cancelAnimationFrame(raf);
      ro.disconnect();
      io.disconnect();
    };
  }, []);

  return <canvas ref={canvas} className="sphere" aria-hidden="true" />;
}
