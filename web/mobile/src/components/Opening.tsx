import { useEffect, useRef, useState } from "react";
import { Animated, Easing, StyleSheet, Text, View, useWindowDimensions } from "react-native";
import Svg, { Defs, Path, RadialGradient, Rect, Stop } from "react-native-svg";
import { tap } from "../haptics";
import { dark, font } from "../theme";

// The opening screen, shown on every launch while the app gets ready. It is
// always dark, so it continues the dark splash without a flash.

const TIPS = [
  "Every cut lands on a downbeat.",
  "Ten photos or more give the best photo dumps.",
  "The drop gets its own transition clip.",
  "Lyrics are timed to the word for karaoke clips.",
  "Your posting plan covers two weeks.",
];

const BEAT_MS = 500; // 120 BPM
const RAYS = 18;
const MIN_MS = 1600; // long enough to read, short enough not to be in the way

export default function Opening({
  ready,
  reduceMotion,
  onDone,
}: {
  ready: boolean;
  reduceMotion: boolean;
  onDone: () => void;
}) {
  const { width, height } = useWindowDimensions();
  const progress = useRef(new Animated.Value(0)).current;
  const logo = useRef(new Animated.Value(0)).current;
  const spin = useRef(new Animated.Value(0)).current;
  const beat = useRef(new Animated.Value(0)).current;
  const [pct, setPct] = useState(0);
  const [tip, setTip] = useState(0);
  const [minDone, setMinDone] = useState(false);
  const finished = useRef(false);

  useEffect(() => {
    const id = progress.addListener(({ value }) => setPct(Math.round(value * 100)));
    return () => progress.removeListener(id);
  }, [progress]);

  // The bar runs ahead to 80% on its own and waits there for the real work.
  useEffect(() => {
    Animated.timing(progress, {
      toValue: 0.8,
      duration: reduceMotion ? 300 : MIN_MS - 300,
      easing: Easing.out(Easing.quad),
      useNativeDriver: false,
    }).start();
    const id = setTimeout(() => setMinDone(true), reduceMotion ? 400 : MIN_MS);
    return () => clearTimeout(id);
  }, [progress, reduceMotion]);

  useEffect(() => {
    if (!ready || !minDone || finished.current) return;
    finished.current = true;
    Animated.timing(progress, { toValue: 1, duration: 350, easing: Easing.out(Easing.cubic), useNativeDriver: false }).start(
      () => {
        tap();
        setTimeout(onDone, 250);
      },
    );
  }, [ready, minDone, progress, onDone]);

  // The logo pops in once the fonts are there, so it never swaps typeface.
  useEffect(() => {
    if (!ready) return;
    if (reduceMotion) logo.setValue(1);
    else Animated.spring(logo, { toValue: 1, friction: 5, tension: 120, useNativeDriver: true }).start();
  }, [ready, reduceMotion, logo]);

  useEffect(() => {
    if (reduceMotion) return;
    const rays = Animated.loop(
      Animated.timing(spin, { toValue: 1, duration: 24000, easing: Easing.linear, useNativeDriver: true }),
    );
    const bars = Animated.loop(
      Animated.sequence([
        Animated.timing(beat, { toValue: 1, duration: 90, easing: Easing.out(Easing.quad), useNativeDriver: true }),
        Animated.timing(beat, { toValue: 0, duration: BEAT_MS - 90, easing: Easing.in(Easing.quad), useNativeDriver: true }),
      ]),
    );
    rays.start();
    bars.start();
    return () => {
      rays.stop();
      bars.stop();
    };
  }, [reduceMotion, spin, beat]);

  useEffect(() => {
    const id = setInterval(() => setTip((i) => (i + 1) % TIPS.length), 2200);
    return () => clearInterval(id);
  }, []);

  const rayBox = Math.max(width, height) * 1.6;
  const wedge = (Math.PI * 2) / RAYS / 2;
  const r = rayBox / 2;

  return (
    <View style={[StyleSheet.absoluteFill, styles.root]} accessibilityLabel={`Off Beat is loading, ${pct} percent`}>
      {/* Glow: violet behind the logo, a coral warmth from below. */}
      <Svg style={StyleSheet.absoluteFill} width={width} height={height}>
        <Defs>
          <RadialGradient id="glow" cx="50%" cy="40%" r="60%">
            <Stop offset="0" stopColor={dark.accent} stopOpacity="0.45" />
            <Stop offset="1" stopColor={dark.bg} stopOpacity="0" />
          </RadialGradient>
          <RadialGradient id="warm" cx="50%" cy="110%" r="60%">
            <Stop offset="0" stopColor={dark.accent2} stopOpacity="0.3" />
            <Stop offset="1" stopColor={dark.bg} stopOpacity="0" />
          </RadialGradient>
        </Defs>
        <Rect width="100%" height="100%" fill="url(#warm)" />
        <Rect width="100%" height="100%" fill="url(#glow)" />
      </Svg>

      <Animated.View
        pointerEvents="none"
        style={{
          position: "absolute",
          width: rayBox,
          height: rayBox,
          left: width / 2 - r,
          top: height * 0.4 - r,
          transform: [{ rotate: spin.interpolate({ inputRange: [0, 1], outputRange: ["0deg", "360deg"] }) }],
        }}
      >
        <Svg width={rayBox} height={rayBox}>
          {Array.from({ length: RAYS }, (_, i) => {
            const a = (i / RAYS) * Math.PI * 2;
            const d = `M${r},${r} L${r + r * Math.cos(a - wedge / 2)},${r + r * Math.sin(a - wedge / 2)} L${
              r + r * Math.cos(a + wedge / 2)
            },${r + r * Math.sin(a + wedge / 2)} Z`;
            return <Path key={i} d={d} fill="#ffffff" opacity={0.035} />;
          })}
        </Svg>
      </Animated.View>

      <View style={[styles.center, { top: height * 0.4 - 110 }]}>
        <View style={styles.bars}>
          {[1, 0.55, 0.75, 0.45].map((h, i) => (
            <Animated.View
              key={i}
              style={[
                styles.bar,
                {
                  height: 84 * h,
                  backgroundColor: i === 0 ? dark.accent : i === 2 ? dark.accent2 : "#f3f1ff",
                  transform: [
                    {
                      scaleY: beat.interpolate({
                        inputRange: [0, 1],
                        outputRange: [1, i === 0 ? 1.12 : 1.25 + i * 0.08],
                      }),
                    },
                  ],
                },
              ]}
            />
          ))}
        </View>

        <Animated.View
          style={{
            opacity: logo,
            transform: [{ scale: logo.interpolate({ inputRange: [0, 1], outputRange: [0.5, 1] }) }, { rotate: "-4deg" }],
          }}
        >
          {/* Chunky title: a dark extrusion under the white face. */}
          <Text style={[styles.title, styles.extrude]}>Off Beat</Text>
          <Text style={[styles.title, styles.face]}>Off Beat</Text>
        </Animated.View>
      </View>

      <View style={styles.foot}>
        <Text style={styles.tip} numberOfLines={2}>
          {TIPS[tip]}
        </Text>
        <View style={styles.track} accessibilityRole="progressbar" accessibilityValue={{ min: 0, max: 100, now: pct }}>
          <Animated.View
            style={[styles.fill, { width: progress.interpolate({ inputRange: [0, 1], outputRange: ["0%", "100%"] }) }]}
          >
            <View style={styles.shine} />
          </Animated.View>
          <Text style={styles.pct}>{pct}%</Text>
        </View>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  root: { backgroundColor: dark.bg, zIndex: 100, elevation: 100 },
  center: { position: "absolute", left: 0, right: 0, alignItems: "center", gap: 18 },
  bars: { flexDirection: "row", alignItems: "flex-end", gap: 10, height: 110 },
  bar: { width: 22, borderRadius: 11, transformOrigin: "bottom" },
  title: { fontFamily: font.display, fontSize: 64, lineHeight: 70, letterSpacing: -2, textAlign: "center" },
  extrude: { position: "absolute", top: 6, left: 0, right: 0, color: "#2a1f6b" },
  face: { color: "#ffffff" },
  foot: { position: "absolute", left: 28, right: 28, bottom: 56, gap: 14 },
  tip: { color: "#c9c6dc", fontFamily: font.bodyMedium, fontSize: 15, lineHeight: 21, textAlign: "center", minHeight: 42 },
  track: {
    height: 34,
    borderRadius: 17,
    borderWidth: 3,
    borderColor: "#05050a",
    backgroundColor: "#1c1b26",
    overflow: "hidden",
    justifyContent: "center",
  },
  fill: { position: "absolute", left: 0, top: 0, bottom: 0, borderRadius: 14, backgroundColor: dark.accent },
  shine: {
    position: "absolute",
    left: 6,
    right: 6,
    top: 3,
    height: 8,
    borderRadius: 4,
    backgroundColor: "rgba(255,255,255,0.32)",
  },
  pct: {
    textAlign: "center",
    color: "#ffffff",
    fontFamily: font.display,
    fontSize: 16,
    textShadowColor: "#05050a",
    textShadowOffset: { width: 0, height: 2 },
    textShadowRadius: 0,
  },
});
