import { Pressable, StyleSheet, Text, View } from "react-native";
import Svg, { Circle, Path } from "react-native-svg";
import { tap } from "../haptics";
import { font, useTheme } from "../theme";

// Logo (four beat bars, the first one tall: a downbeat), an optional back
// button, and the theme switch.
export default function TopBar({ onBack, backLabel = "Back" }: { onBack?: () => void; backLabel?: string }) {
  const { t, toggle } = useTheme();
  const isDark = t.scheme === "dark";
  return (
    <View style={styles.bar}>
      {onBack ? (
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={backLabel}
          onPress={() => {
            tap();
            onBack();
          }}
          hitSlop={8}
          style={[styles.round, { borderColor: t.line }]}
        >
          <Svg width={18} height={18} viewBox="0 0 24 24">
            <Path d="M15 5l-7 7 7 7" fill="none" stroke={t.text} strokeWidth={2.2} strokeLinecap="round" strokeLinejoin="round" />
          </Svg>
        </Pressable>
      ) : (
        <View style={styles.logo} accessibilityRole="header" accessibilityLabel="Off Beat">
          <View style={styles.mark}>
            {[1, 0.45, 0.45, 0.45].map((h, i) => (
              <View key={i} style={[styles.bar4, { height: `${h * 100}%`, backgroundColor: i === 0 ? t.accent : t.muted }]} />
            ))}
          </View>
          <Text style={[styles.logoText, { color: t.text }]}>Off Beat</Text>
        </View>
      )}
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={isDark ? "Switch to light theme" : "Switch to dark theme"}
        onPress={() => {
          tap();
          toggle();
        }}
        hitSlop={8}
        style={[styles.round, { borderColor: t.line }]}
      >
        <Svg width={18} height={18} viewBox="0 0 24 24" fill="none" stroke={t.muted} strokeWidth={2} strokeLinecap="round">
          {isDark ? (
            <>
              <Circle cx="12" cy="12" r="4" />
              <Path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
            </>
          ) : (
            <Path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z" />
          )}
        </Svg>
      </Pressable>
    </View>
  );
}

const styles = StyleSheet.create({
  bar: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    paddingHorizontal: 20,
    paddingVertical: 8,
  },
  logo: { flexDirection: "row", alignItems: "center", gap: 10 },
  mark: { flexDirection: "row", alignItems: "flex-end", gap: 3, height: 20 },
  bar4: { width: 4, borderRadius: 2 },
  logoText: { fontFamily: font.display, fontSize: 20, letterSpacing: -0.4 },
  round: {
    width: 44,
    height: 44,
    borderRadius: 22,
    borderWidth: 1,
    alignItems: "center",
    justifyContent: "center",
  },
});
