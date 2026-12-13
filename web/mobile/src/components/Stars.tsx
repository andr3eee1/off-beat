import { useEffect, useMemo, useRef } from "react";
import { Animated, Easing, StyleSheet, View } from "react-native";
import Svg, { Path } from "react-native-svg";
import { useTheme } from "../theme";

// Hand-drawn sparkles behind every screen, as on the website. They "boil"
// like hand animation: three poses swapped in jumps, not a smooth tween.
// A few pulse on a beat (0.6s, a relaxed 100 BPM). All of it stops under reduced
// motion.

const COUNT = 30;
const SPARKLE = "M12 1.5c.6 4.6 2.4 8 9.8 10.3-7.1 1.6-9 5-9.6 10.7-.9-5.6-3-9-10.2-10.4 7.3-2 9.3-5.8 10-10.6z";

function rng(seed: number) {
  return () => {
    seed = (seed * 16807) % 2147483647;
    return (seed - 1) / 2147483646;
  };
}

const LAYOUT = (() => {
  const r = rng(20261212);
  return Array.from({ length: COUNT }, (_, i) => ({
    left: r() * 100,
    top: r() * 100,
    size: 6 + Math.round(r() * r() * 12),
    tone: i % 3 === 0 ? 1 : i % 5 === 0 ? 2 : 0,
    tilt: Math.round(r() * 40 - 20),
    boil: 320 + Math.round(r() * 300),
    twinkle: 2400 + Math.round(r() * 3000),
    beat: i % 7 === 0,
    dot: i % 4 === 3,
  }));
})();

function Star({ s, color, still }: { s: (typeof LAYOUT)[number]; color: string; still: boolean }) {
  const pose = useRef(new Animated.Value(0)).current;
  const glow = useRef(new Animated.Value(1)).current;

  useEffect(() => {
    if (still) return;
    const jump = (to: number) =>
      Animated.sequence([
        Animated.timing(pose, { toValue: to, duration: 0, useNativeDriver: true }),
        Animated.delay(s.boil),
      ]);
    const boil = Animated.loop(Animated.sequence([jump(1), jump(2), jump(0)]));
    const pulse = s.beat
      ? Animated.loop(
          Animated.sequence([
            Animated.timing(glow, { toValue: 1.35, duration: 0, useNativeDriver: true }),
            Animated.timing(glow, { toValue: 1, duration: 600, easing: Easing.out(Easing.quad), useNativeDriver: true }),
          ]),
        )
      : Animated.loop(
          Animated.sequence([
            Animated.timing(glow, { toValue: 0.3, duration: s.twinkle / 2, useNativeDriver: true }),
            Animated.timing(glow, { toValue: 1, duration: s.twinkle / 2, useNativeDriver: true }),
          ]),
        );
    boil.start();
    pulse.start();
    return () => {
      boil.stop();
      pulse.stop();
    };
  }, [still, pose, glow, s]);

  const rotate = pose.interpolate({
    inputRange: [0, 1, 2],
    outputRange: [`${s.tilt}deg`, `${s.tilt + 7}deg`, `${s.tilt - 5}deg`],
  });
  const tx = pose.interpolate({ inputRange: [0, 1, 2], outputRange: [0, 0.6, -0.7] });
  const ty = pose.interpolate({ inputRange: [0, 1, 2], outputRange: [0, -0.8, 0.5] });
  const size = s.dot ? Math.max(3, s.size / 3) : s.size;

  return (
    <Animated.View
      style={{
        position: "absolute",
        left: `${s.left}%`,
        top: `${s.top}%`,
        width: size,
        height: size,
        opacity: s.beat ? 0.9 : glow,
        transform: [{ translateX: tx }, { translateY: ty }, { rotate }, { scale: s.beat ? glow : 1 }],
      }}
    >
      {s.dot ? (
        <View style={{ flex: 1, borderRadius: size, backgroundColor: color }} />
      ) : (
        <Svg width={size} height={size} viewBox="0 0 24 24">
          <Path d={SPARKLE} fill={color} />
        </Svg>
      )}
    </Animated.View>
  );
}

export default function Stars() {
  const { t, reduceMotion } = useTheme();
  const stars = useMemo(() => LAYOUT, []);
  return (
    <View style={StyleSheet.absoluteFill} pointerEvents="none">
      {stars.map((s, i) => (
        <Star key={i} s={s} color={t.stars[s.tone]} still={reduceMotion} />
      ))}
    </View>
  );
}
