import { useEffect, useRef } from "react";
import { Animated, Easing, StyleSheet, View, useWindowDimensions } from "react-native";
import Svg, { Defs, RadialGradient, Rect, Stop } from "react-native-svg";
import { dark, font } from "../theme";

// The opening screen, shown on every launch. Nothing to read and nothing to
// wait on: the glow comes up, the beat bars rise one by one, the name fades
// in, and the screen dissolves into the studio. Always dark, so it carries
// on from the dark splash without a flash.

const BARS = [1, 0.55, 0.75, 0.45];
const BAR_COLORS = [dark.accent, "#f3f1ff", dark.accent2, "#f3f1ff"];
const HOLD_MS = 700; // the finished logo stays this long before the dissolve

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
  const glow = useRef(new Animated.Value(0)).current;
  const bars = useRef(BARS.map(() => new Animated.Value(0))).current;
  const name = useRef(new Animated.Value(0)).current;
  const started = useRef(false);

  // Waits for the fonts, so the name never swaps typeface while showing.
  useEffect(() => {
    if (!ready || started.current) return;
    started.current = true;
    if (reduceMotion) {
      glow.setValue(1);
      bars.forEach((b) => b.setValue(1));
      name.setValue(1);
      const id = setTimeout(onDone, 900);
      return () => clearTimeout(id);
    }
    const ease = Easing.out(Easing.cubic);
    Animated.sequence([
      Animated.timing(glow, { toValue: 1, duration: 900, easing: Easing.inOut(Easing.quad), useNativeDriver: true }),
      Animated.stagger(
        160,
        bars.map((b) => Animated.timing(b, { toValue: 1, duration: 700, easing: ease, useNativeDriver: true })),
      ),
      Animated.timing(name, { toValue: 1, duration: 1000, easing: ease, useNativeDriver: true }),
      Animated.delay(HOLD_MS),
    ]).start(({ finished }) => finished && onDone());
  }, [ready, reduceMotion, glow, bars, name, onDone]);

  return (
    <View style={[StyleSheet.absoluteFill, styles.root]} accessibilityLabel="Off Beat">
      <Animated.View style={[StyleSheet.absoluteFill, { opacity: glow }]}>
        <Svg width={width} height={height}>
          <Defs>
            <RadialGradient id="glow" gradientUnits="userSpaceOnUse" cx={width / 2} cy={height * 0.46} r={width * 0.85}>
              <Stop offset="0" stopColor={dark.accent} stopOpacity="0.32" />
              <Stop offset="1" stopColor={dark.bg} stopOpacity="0" />
            </RadialGradient>
          </Defs>
          <Rect width="100%" height="100%" fill="url(#glow)" />
        </Svg>
      </Animated.View>

      <View style={styles.center}>
        <View style={styles.bars}>
          {BARS.map((h, i) => (
            <Animated.View
              key={i}
              style={[
                styles.bar,
                {
                  height: 64 * h,
                  backgroundColor: BAR_COLORS[i],
                  opacity: bars[i],
                  transform: [{ translateY: bars[i].interpolate({ inputRange: [0, 1], outputRange: [16, 0] }) }],
                },
              ]}
            />
          ))}
        </View>
        <Animated.Text
          style={[
            styles.name,
            {
              opacity: name,
              transform: [{ translateY: name.interpolate({ inputRange: [0, 1], outputRange: [10, 0] }) }],
            },
          ]}
        >
          Off Beat
        </Animated.Text>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  root: { backgroundColor: dark.bg, zIndex: 100, elevation: 100 },
  center: { flex: 1, alignItems: "center", justifyContent: "center", gap: 22, paddingBottom: 40 },
  bars: { flexDirection: "row", alignItems: "flex-end", gap: 8, height: 64 },
  bar: { width: 16, borderRadius: 8 },
  name: { fontFamily: font.display, fontSize: 44, letterSpacing: -1.2, color: "#ffffff" },
});
