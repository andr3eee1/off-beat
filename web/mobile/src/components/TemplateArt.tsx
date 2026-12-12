import { StyleSheet, Text, View } from "react-native";
import Svg, { Defs, LinearGradient, Polygon, RadialGradient, Rect, Stop } from "react-native-svg";
import type { ClipTemplate } from "../types";
import { font } from "../theme";

// The look of each clip template, drawn the same way as on the website.
// Fills its parent; the parent sets the 9:16 frame.
export default function TemplateArt({ template, scale = 1 }: { template: ClipTemplate; scale?: number }) {
  const fs = 15 * scale;
  switch (template) {
    case "pov_lyrics":
      return (
        <View style={StyleSheet.absoluteFill}>
          <Gradient id="pov" from="#5b47e8" to="#1a1530" />
          <Text style={[styles.pov, { fontSize: fs }]}>pov: you wrote this at 3am</Text>
        </View>
      );
    case "karaoke":
      return (
        <View style={StyleSheet.absoluteFill}>
          <Svg style={StyleSheet.absoluteFill} viewBox="0 0 90 160" preserveAspectRatio="none">
            <Defs>
              <RadialGradient id="k" cx="50%" cy="30%" r="70%">
                <Stop offset="0" stopColor="#2d2650" />
                <Stop offset="1" stopColor="#121218" />
              </RadialGradient>
            </Defs>
            <Rect width="90" height="160" fill="url(#k)" />
          </Svg>
          <Text style={[styles.karaoke, { fontSize: fs }]}>
            <Text style={{ color: "#ffd166" }}>every word</Text> lights up
          </Text>
        </View>
      );
    case "drop_transition":
      return (
        <Svg style={StyleSheet.absoluteFill} viewBox="0 0 90 160" preserveAspectRatio="none">
          <Rect width="90" height="160" fill="#25203f" />
          <Polygon points="0,108 90,62 90,160 0,160" fill="#6b2f2a" />
          <Polygon points="0,100 90,54 90,64 0,110" fill="#ff7a59" />
        </Svg>
      );
    case "photo_dump":
      return (
        <View style={[StyleSheet.absoluteFill, styles.dump]}>
          {["#8b7bff", "#2a2a35", "#2a2a35", "#ff9a7a"].map((c, i) => (
            <View key={i} style={[styles.dumpCell, { backgroundColor: c }]} />
          ))}
        </View>
      );
    default:
      return (
        <View style={StyleSheet.absoluteFill}>
          <Gradient id="bts" from="#3b3329" to="#15141a" />
          <View style={styles.btsTag}>
            <Text style={[styles.btsText, { fontSize: 11 * scale }]}>take 14</Text>
          </View>
        </View>
      );
  }
}

function Gradient({ id, from, to }: { id: string; from: string; to: string }) {
  return (
    <Svg style={StyleSheet.absoluteFill} viewBox="0 0 90 160" preserveAspectRatio="none">
      <Defs>
        <LinearGradient id={id} x1="0.3" y1="0" x2="0.6" y2="1">
          <Stop offset="0" stopColor={from} />
          <Stop offset="0.7" stopColor={to} />
        </LinearGradient>
      </Defs>
      <Rect width="90" height="160" fill={`url(#${id})`} />
    </Svg>
  );
}

const styles = StyleSheet.create({
  pov: { position: "absolute", top: "36%", left: "12%", right: "12%", color: "#fff", fontFamily: font.bodyBold },
  karaoke: {
    position: "absolute",
    bottom: "18%",
    left: "8%",
    right: "8%",
    color: "rgba(255,255,255,0.6)",
    fontFamily: font.bodyBold,
    textAlign: "center",
  },
  dump: { flexDirection: "row", flexWrap: "wrap", padding: 3, gap: 3, backgroundColor: "#121218" },
  dumpCell: { width: "48%", flexGrow: 1, height: "49%", borderRadius: 10 },
  btsTag: {
    position: "absolute",
    bottom: "12%",
    left: "12%",
    paddingHorizontal: 9,
    paddingVertical: 2,
    borderRadius: 999,
    backgroundColor: "#fff",
  },
  btsText: { color: "#111", fontFamily: font.bodyBold },
});
