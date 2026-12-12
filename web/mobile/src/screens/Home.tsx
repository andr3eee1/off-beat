import { useEffect, useRef, useState } from "react";
import { Animated, Easing, Pressable, StyleSheet, Text, View, useWindowDimensions } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import Svg, { Path, Rect } from "react-native-svg";
import Button from "../components/Button";
import { HandNote } from "../components/Hand";
import TemplateArt from "../components/TemplateArt";
import TopBar from "../components/TopBar";
import { font, useTheme } from "../theme";
import type { ClipTemplate } from "../types";

// One bar at 120 BPM: the phrase and the front card change on every bar.
const BAR_MS = 2000;

const CARDS: { phrase: string; name: string; template: ClipTemplate }[] = [
  { phrase: "POV lyric clips", name: "POV lyrics", template: "pov_lyrics" },
  { phrase: "karaoke clips", name: "Karaoke", template: "karaoke" },
  { phrase: "drop transitions", name: "Drop transition", template: "drop_transition" },
  { phrase: "beat photo dumps", name: "Beat photo dump", template: "photo_dump" },
  { phrase: "backstage cuts", name: "Behind the scenes", template: "behind_the_scenes" },
];

export default function Home({ artist, onStart }: { artist?: string; onStart: () => void }) {
  const { t, reduceMotion } = useTheme();
  const insets = useSafeAreaInsets();
  const { width } = useWindowDimensions();
  const [active, setActive] = useState(0);
  const [paused, setPaused] = useState(false);
  const word = useRef(new Animated.Value(1)).current;
  const still = reduceMotion || paused;

  useEffect(() => {
    if (still) return;
    const id = setInterval(() => setActive((i) => (i + 1) % CARDS.length), BAR_MS);
    return () => clearInterval(id);
  }, [still]);

  // The new phrase slides up into its marker highlight.
  useEffect(() => {
    if (reduceMotion) return;
    word.setValue(0);
    Animated.timing(word, { toValue: 1, duration: 550, easing: Easing.out(Easing.cubic), useNativeDriver: true }).start();
  }, [active, word, reduceMotion]);

  const cardW = Math.min(170, width * 0.38);

  return (
    <View style={{ flex: 1 }}>
      <TopBar />
      <View style={styles.copy}>
        {artist ? (
          <View style={[styles.welcome, { backgroundColor: t.surface, borderColor: t.line }]}>
            <Text style={[styles.welcomeText, { color: t.muted }]}>Welcome back, {artist}.</Text>
          </View>
        ) : null}
        <Text style={[styles.title, { color: t.text }]} accessibilityRole="header">
          Turn one track into
        </Text>
        <View style={[styles.marker, { backgroundColor: t.accentSoft }]}>
          <Animated.Text
            style={[
              styles.title,
              styles.phrase,
              {
                color: t.accentText,
                opacity: word,
                transform: [{ translateY: word.interpolate({ inputRange: [0, 1], outputRange: [24, 0] }) }],
              },
            ]}
          >
            {CARDS[active].phrase}
          </Animated.Text>
        </View>
        <Text style={[styles.lede, { color: t.muted }]}>
          Add your song and a few photos or phone clips. Off Beat cuts ten 9:16 clips on the downbeats and
          writes the captions and two weeks of posts.
        </Text>
      </View>

      <View style={styles.stage} accessible={false} importantForAccessibility="no-hide-descendants">
        <HandNote style={styles.note}>all five looks, every run</HandNote>
        {CARDS.map((card, i) => {
          let o = i - active;
          if (o > 2) o -= CARDS.length;
          if (o < -2) o += CARDS.length;
          return (
            <FanCard key={card.name} offset={o} width={cardW} still={reduceMotion} name={card.name} template={card.template} />
          );
        })}
      </View>

      <View style={[styles.bottom, { paddingBottom: Math.max(insets.bottom, 16) }]}>
        <Button label={artist ? "Back to your studio" : "Make clips"} kind="primary" big onPress={onStart} style={{ flex: 1 }} />
        {!reduceMotion && (
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={paused ? "Play motion" : "Pause motion"}
            onPress={() => setPaused((p) => !p)}
            style={[styles.pause, { borderColor: t.line, backgroundColor: t.surface }]}
          >
            <Svg width={18} height={18} viewBox="0 0 24 24">
              {paused ? (
                <Path d="M8 5.5v13l10.5-6.5z" fill={t.muted} />
              ) : (
                <>
                  <Rect x="6" y="5" width="4" height="14" rx="1.5" fill={t.muted} />
                  <Rect x="14" y="5" width="4" height="14" rx="1.5" fill={t.muted} />
                </>
              )}
            </Svg>
          </Pressable>
        )}
      </View>
    </View>
  );
}

// One template card in the fan. The front card lifts out; the rest fan
// back and to the sides.
function FanCard({
  offset,
  width,
  still,
  name,
  template,
}: {
  offset: number;
  width: number;
  still: boolean;
  name: string;
  template: ClipTemplate;
}) {
  const { t } = useTheme();
  const o = useRef(new Animated.Value(offset)).current;

  useEffect(() => {
    if (still) {
      o.setValue(offset);
      return;
    }
    Animated.spring(o, { toValue: offset, useNativeDriver: true, friction: 8, tension: 50 }).start();
  }, [offset, still, o]);

  const front = offset === 0;
  return (
    <Animated.View
      style={[
        styles.card,
        {
          width,
          height: width * (16 / 9),
          marginLeft: -width / 2,
          zIndex: 10 - Math.abs(offset),
          elevation: 10 - Math.abs(offset),
          borderColor: front ? t.accent : "rgba(255,255,255,0.12)",
          borderWidth: front ? 2 : 1,
          opacity: o.interpolate({ inputRange: [-2, 0, 2], outputRange: [0.75, 1, 0.75] }),
          transform: [
            { translateX: o.interpolate({ inputRange: [-2, 2], outputRange: [-width * 0.95, width * 0.95] }) },
            { translateY: o.interpolate({ inputRange: [-2, -1, 0, 1, 2], outputRange: [26, 12, -6, 12, 26] }) },
            { rotate: o.interpolate({ inputRange: [-2, 2], outputRange: ["-9deg", "9deg"] }) },
            { scale: o.interpolate({ inputRange: [-2, -1, 0, 1, 2], outputRange: [0.8, 0.9, 1.04, 0.9, 0.8] }) },
          ],
        },
      ]}
    >
      <View style={{ flex: 1 }}>
        <TemplateArt template={template} scale={width / 170} />
      </View>
      <View style={styles.cardMeta}>
        <Text style={styles.cardName} numberOfLines={1}>
          {name}
        </Text>
        <View style={styles.beats}>
          {Array.from({ length: 8 }, (_, b) => (
            <View
              key={b}
              style={[styles.beat, b % 4 === 0 && { height: "100%", backgroundColor: "#b9adff" }]}
            />
          ))}
        </View>
      </View>
    </Animated.View>
  );
}

const styles = StyleSheet.create({
  copy: { paddingHorizontal: 20, paddingTop: 12 },
  welcome: {
    alignSelf: "flex-start",
    marginBottom: 14,
    paddingHorizontal: 14,
    paddingVertical: 7,
    borderRadius: 999,
    borderWidth: 1,
  },
  welcomeText: { fontFamily: font.body, fontSize: 14 },
  title: { fontFamily: font.display, fontSize: 40, lineHeight: 42, letterSpacing: -1.2 },
  marker: {
    alignSelf: "flex-start",
    marginTop: 6,
    paddingHorizontal: 12,
    paddingBottom: 4,
    overflow: "hidden",
    borderTopLeftRadius: 18,
    borderTopRightRadius: 9,
    borderBottomRightRadius: 20,
    borderBottomLeftRadius: 11,
    transform: [{ rotate: "-1.2deg" }],
  },
  phrase: {},
  lede: { marginTop: 16, fontFamily: font.body, fontSize: 16, lineHeight: 24 },
  stage: { flex: 1, minHeight: 260, justifyContent: "center", alignItems: "center" },
  note: { position: "absolute", top: 4, left: 24, zIndex: 20 },
  card: {
    position: "absolute",
    left: "50%",
    overflow: "hidden",
    borderRadius: 22,
    backgroundColor: "#16161c",
  },
  cardMeta: { padding: 10, gap: 7, backgroundColor: "#101015" },
  cardName: { color: "#f4f4f7", fontFamily: font.bodyBold, fontSize: 12 },
  beats: { flexDirection: "row", alignItems: "flex-end", gap: 3, height: 12 },
  beat: { flex: 1, height: "40%", borderRadius: 2, backgroundColor: "rgba(255,255,255,0.22)" },
  bottom: { flexDirection: "row", gap: 10, paddingHorizontal: 20, paddingTop: 12 },
  pause: {
    width: 58,
    height: 58,
    borderRadius: 29,
    borderWidth: 1,
    alignItems: "center",
    justifyContent: "center",
  },
});
