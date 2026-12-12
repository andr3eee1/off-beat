"use client";

import { LazyMotion, MotionConfig } from "motion/react";

// Animation features load after first paint, and every animation follows the
// system's reduced-motion setting.
const loadFeatures = () => import("@/lib/motion-features").then((mod) => mod.default);

export default function MotionProvider({ children }: { children: React.ReactNode }) {
  return (
    <LazyMotion features={loadFeatures} strict>
      <MotionConfig reducedMotion="user">{children}</MotionConfig>
    </LazyMotion>
  );
}
