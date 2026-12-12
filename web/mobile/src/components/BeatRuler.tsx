import { useEffect, useRef } from "react";
import { Animated, StyleSheet, View } from "react-native";
import { useTheme } from "../theme";

const BEATS = 32;

// A row of beat ticks, tall on each downbeat. While a job runs it fills tick
// by tick and becomes the progress meter; the tick at the head pulses.
export default function BeatRuler({ progress, failed }: { progress: number; failed?: boolean }) {
  const { t, reduceMotion } = useTheme();
  const lit = Math.floor((Math.min(100, Math.max(0, progress)) / 100) * BEATS);
  const pulse = useRef(new Animated.Value(1)).current;

  useEffect(() => {
    if (reduceMotion || failed || lit >= BEATS) return;
    const loop = Animated.loop(
      Animated.sequence([
        Animated.timing(pulse, { toValue: 0.55, duration: 250, useNativeDriver: true }),
        Animated.timing(pulse, { toValue: 1, duration: 250, useNativeDriver: true }),
      ]),
    );
    loop.start();
    return () => loop.stop();
  }, [reduceMotion, failed, lit, pulse]);

  return (
    <View
      style={[styles.row, { backgroundColor: t.bg }]}
      accessibilityRole="progressbar"
      accessibilityLabel="Clip progress"
      accessibilityValue={{ min: 0, max: 100, now: Math.round(progress) }}
    >
      {Array.from({ length: BEATS }, (_, i) => {
        const down = i % 4 === 0;
        const on = i < lit;
        const head = i === lit && !failed;
        const color = failed && on ? t.danger : on ? (down ? t.accent : t.accentText) : head ? t.accent2 : down ? t.muted : t.line;
        return (
          <Animated.View
            key={i}
            style={[
              styles.tick,
              {
                height: down ? "100%" : i % 2 === 0 ? "52%" : "30%",
                backgroundColor: color,
                opacity: down && !on && !head ? 0.55 : 1,
                transform: head ? [{ scaleY: pulse }] : [],
              },
            ]}
          />
        );
      })}
    </View>
  );
}

const styles = StyleSheet.create({
  row: {
    flexDirection: "row",
    alignItems: "flex-end",
    gap: 3,
    height: 52,
    paddingHorizontal: 12,
    paddingVertical: 10,
    borderRadius: 16,
  },
  tick: { flex: 1, borderRadius: 3, transformOrigin: "bottom" },
});
