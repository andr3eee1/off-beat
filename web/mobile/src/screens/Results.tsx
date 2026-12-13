import * as Clipboard from "expo-clipboard";
import { useEvent } from "expo";
import { File, Paths } from "expo-file-system";
import * as Sharing from "expo-sharing";
import { useVideoPlayer, VideoView } from "expo-video";
import { useEffect, useRef, useState } from "react";
import { FlatList, Pressable, StyleSheet, Text, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import Svg, { Path, Rect } from "react-native-svg";
import { apiUrl, sessionHeaders } from "../api";
import Button from "../components/Button";
import { handCorners } from "../components/Hand";
import TemplateArt from "../components/TemplateArt";
import TopBar from "../components/TopBar";
import { fail, success, tap } from "../haptics";
import { font, useTheme } from "../theme";
import { PLATFORM_LABELS, TEMPLATE_LABELS, type Clip, type JobStatus } from "../types";

type Tab = "clips" | "plan";

export default function Results({ job, onStartOver }: { job: JobStatus; onStartOver: () => void }) {
  const { t } = useTheme();
  const insets = useSafeAreaInsets();
  const [tab, setTab] = useState<Tab>("clips");
  const [sound, setSound] = useState<string | null>(null);
  const [visible, setVisible] = useState<Set<string>>(new Set());
  const [exporting, setExporting] = useState(false);
  const [exportMsg, setExportMsg] = useState<string | null>(null);

  // Only clips on screen play, so ten videos don't drain the phone.
  const onViewable = useRef(({ viewableItems }: { viewableItems: { item: Clip }[] }) => {
    setVisible(new Set(viewableItems.map((v) => v.item.id)));
  }).current;

  async function exportZip() {
    if (!job.export_zip_url) return;
    setExporting(true);
    setExportMsg(null);
    try {
      const dest = new File(Paths.cache, `off-beat-${job.id}.zip`);
      if (dest.exists) dest.delete();
      const out = await File.downloadFileAsync(apiUrl(job.export_zip_url), dest, { headers: sessionHeaders() });
      if (await Sharing.isAvailableAsync()) {
        success();
        await Sharing.shareAsync(out.uri, { mimeType: "application/zip", dialogTitle: "Save or send your clips" });
      } else {
        setExportMsg("Saved, but this phone has no share sheet.");
      }
    } catch {
      fail();
      setExportMsg("Couldn't download the zip. Check the connection and try again.");
    } finally {
      setExporting(false);
    }
  }

  return (
    <View style={{ flex: 1 }}>
      <TopBar />
      <View style={styles.head}>
        <Text style={[styles.title, { color: t.text }]} accessibilityRole="header">
          Your clips
        </Text>
        <View style={[styles.tabs, { backgroundColor: t.surface, borderColor: t.line }]} accessibilityRole="tablist">
          {(
            [
              ["clips", `${job.clips.length} clips`],
              ["plan", "Posting plan"],
            ] as [Tab, string][]
          ).map(([id, label]) => {
            const on = tab === id;
            return (
              <Pressable
                key={id}
                accessibilityRole="tab"
                accessibilityState={{ selected: on }}
                onPress={() => {
                  tap();
                  setTab(id);
                }}
                style={[styles.tab, on && { backgroundColor: t.accent }]}
              >
                <Text style={{ fontFamily: font.bodyBold, fontSize: 15, color: on ? t.onAccent : t.muted }}>{label}</Text>
              </Pressable>
            );
          })}
        </View>
      </View>

      {tab === "clips" ? (
        <FlatList
          data={job.clips}
          keyExtractor={(c) => c.id}
          numColumns={2}
          columnWrapperStyle={{ gap: 12 }}
          contentContainerStyle={styles.grid}
          onViewableItemsChanged={onViewable}
          viewabilityConfig={{ itemVisiblePercentThreshold: 40 }}
          ListHeaderComponent={
            <Text style={[styles.note, { color: t.muted }]}>Tap a clip to hear it. The rest stay muted.</Text>
          }
          renderItem={({ item }) => (
            <ClipTile
              clip={item}
              playing={visible.has(item.id)}
              withSound={sound === item.id}
              onToggleSound={() => setSound((s) => (s === item.id ? null : item.id))}
            />
          )}
        />
      ) : (
        <Plan job={job} />
      )}

      <View style={[styles.bottom, { paddingBottom: Math.max(insets.bottom, 16), backgroundColor: t.bg, borderColor: t.line }]}>
        {exportMsg && <Text style={[styles.exportMsg, { color: t.danger }]}>{exportMsg}</Text>}
        <View style={{ flexDirection: "row", gap: 10 }}>
          <Button label="Start over" onPress={onStartOver} style={{ flex: 1 }} />
          {job.export_zip_url ? (
            <Button
              label={exporting ? "Preparing" : "Export .zip"}
              kind="primary"
              disabled={exporting}
              onPress={exportZip}
              style={{ flex: 1.3 }}
            />
          ) : null}
        </View>
      </View>
    </View>
  );
}

function ClipTile({
  clip,
  playing,
  withSound,
  onToggleSound,
}: {
  clip: Clip;
  playing: boolean;
  withSound: boolean;
  onToggleSound: () => void;
}) {
  const { t } = useTheme();
  const player = useVideoPlayer({ uri: apiUrl(clip.url), headers: sessionHeaders() }, (p) => {
    p.loop = true;
    p.muted = true;
  });
  const { status } = useEvent(player, "statusChange", { status: player.status });
  const broken = status === "error";

  useEffect(() => {
    player.muted = !withSound;
  }, [withSound, player]);

  useEffect(() => {
    if (broken) return;
    if (playing) player.play();
    else player.pause();
  }, [playing, broken, player]);

  const [copied, setCopied] = useState(false);
  async function copy() {
    await Clipboard.setStringAsync(`${clip.caption}\n\n${clip.hashtags.map((h) => `#${h.replace(/^#/, "")}`).join(" ")}`);
    success();
    setCopied(true);
    setTimeout(() => setCopied(false), 1600);
  }

  const name = TEMPLATE_LABELS[clip.template] ?? clip.template;

  return (
    <View style={styles.tile}>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={`${name}, ${clip.duration_sec.toFixed(0)} seconds. ${withSound ? "Mute" : "Play with sound"}`}
        disabled={broken}
        onPress={() => {
          tap();
          onToggleSound();
        }}
        style={[styles.frame, withSound && { borderColor: t.accent, borderWidth: 3 }]}
      >
        {broken ? (
          <View style={StyleSheet.absoluteFill}>
            <TemplateArt template={clip.template} />
            <View style={styles.missing}>
              <Text style={styles.missingName}>{name}</Text>
              <Text style={styles.missingNote}>Preview unavailable</Text>
            </View>
          </View>
        ) : (
          <VideoView player={player} style={StyleSheet.absoluteFill} contentFit="cover" nativeControls={false} />
        )}
        <View style={[styles.badge, { top: 8, right: 8 }]}>
          <Text style={styles.badgeText}>{clip.duration_sec.toFixed(1)}s</Text>
        </View>
        {!broken && (
          <View style={[styles.badge, { bottom: 8, left: 8 }, withSound && { backgroundColor: t.accent }]}>
            <Text style={[styles.badgeText, withSound && { color: t.onAccent }]}>{withSound ? "Sound on" : "Muted"}</Text>
          </View>
        )}
      </Pressable>
      <View style={styles.copyRow}>
        <View style={{ flex: 1 }}>
          <Text style={[styles.caption, { color: t.text }]} numberOfLines={2}>
            {clip.caption}
          </Text>
          <Text style={[styles.tags, { color: t.accentText }]} numberOfLines={1}>
            {clip.hashtags.map((h) => `#${h.replace(/^#/, "")}`).join(" ")}
          </Text>
        </View>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={copied ? "Copied" : "Copy caption and hashtags"}
          onPress={copy}
          hitSlop={6}
          style={[
            styles.copyBtn,
            { borderColor: copied ? t.accent : t.line, backgroundColor: copied ? t.accent : t.surface },
          ]}
        >
          <Svg width={16} height={16} viewBox="0 0 24 24" fill="none" stroke={copied ? t.onAccent : t.muted} strokeWidth={2.2} strokeLinecap="round" strokeLinejoin="round">
            {copied ? (
              <Path d="M5 12.5l4.5 4.5L19 7.5" />
            ) : (
              <>
                <Rect x="8" y="8" width="12" height="12" rx="3" />
                <Path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2" />
              </>
            )}
          </Svg>
        </Pressable>
      </View>
    </View>
  );
}

function Plan({ job }: { job: JobStatus }) {
  const { t } = useTheme();
  const byId = new Map(job.clips.map((c) => [c.id, c]));
  const days = Array.from({ length: 14 }, (_, i) => i + 1).map((day) => ({
    day,
    posts: (job.calendar ?? []).filter((e) => e.day === day),
  }));
  const count = (job.calendar ?? []).length;
  return (
    <FlatList
      data={days}
      keyExtractor={(d) => String(d.day)}
      contentContainerStyle={styles.grid}
      ListHeaderComponent={
        <Text style={[styles.note, { color: t.muted }]}>{count} posts over two weeks.</Text>
      }
      renderItem={({ item }) => (
        <View
          style={[
            styles.day,
            handCorners,
            item.posts.length
              ? { backgroundColor: t.surface, borderColor: t.line }
              : { borderColor: t.line, borderStyle: "dashed" },
          ]}
        >
          <Text style={[styles.dayNum, { color: t.muted }]}>Day {item.day}</Text>
          {item.posts.length === 0 ? (
            <Text style={{ color: t.muted, fontFamily: font.body, fontSize: 14 }}>Rest day</Text>
          ) : (
            item.posts.map((p) => {
              const clip = byId.get(p.clip_id);
              const tone = p.platform === "tiktok" ? t.tiktok : t.reels;
              return (
                <View key={`${p.day}-${p.clip_id}-${p.platform}`} style={styles.post}>
                  <Text style={[styles.postClip, { color: t.text }]} numberOfLines={1}>
                    {clip ? TEMPLATE_LABELS[clip.template] : p.clip_id}
                  </Text>
                  <View style={styles.postMeta}>
                    <Text style={[styles.platform, { color: tone, borderColor: tone }]}>{PLATFORM_LABELS[p.platform]}</Text>
                    <Text style={{ color: t.muted, fontFamily: font.body, fontSize: 13 }}>{p.best_time}</Text>
                  </View>
                </View>
              );
            })
          )}
        </View>
      )}
    />
  );
}

const styles = StyleSheet.create({
  head: { paddingHorizontal: 20, gap: 14, paddingBottom: 6 },
  title: { fontFamily: font.display, fontSize: 36, letterSpacing: -1 },
  tabs: { flexDirection: "row", alignSelf: "flex-start", padding: 4, gap: 4, borderRadius: 999, borderWidth: 1 },
  tab: { minHeight: 44, paddingHorizontal: 18, borderRadius: 999, justifyContent: "center" },
  grid: { paddingHorizontal: 20, paddingBottom: 24, gap: 18 },
  note: { fontFamily: font.body, fontSize: 14, marginTop: 8, marginBottom: 2 },
  tile: { flex: 1, gap: 8 },
  frame: { aspectRatio: 9 / 16, borderRadius: 20, overflow: "hidden", backgroundColor: "#16161c" },
  missing: { position: "absolute", left: 12, right: 12, bottom: 34, gap: 6 },
  missingName: { color: "#f4f4f7", fontFamily: font.display, fontSize: 20, lineHeight: 21, letterSpacing: -0.5 },
  missingNote: { color: "rgba(244,244,247,0.75)", fontFamily: font.body, fontSize: 11 },
  badge: {
    position: "absolute",
    paddingHorizontal: 8,
    paddingVertical: 3,
    borderRadius: 999,
    backgroundColor: "rgba(15,15,19,0.72)",
  },
  badgeText: { color: "#f4f4f7", fontFamily: font.bodyBold, fontSize: 11 },
  copyRow: { flexDirection: "row", gap: 6, alignItems: "flex-start" },
  caption: { fontFamily: font.body, fontSize: 13, lineHeight: 18 },
  tags: { fontFamily: font.body, fontSize: 12, marginTop: 2 },
  copyBtn: { width: 40, height: 40, borderRadius: 20, borderWidth: 1, alignItems: "center", justifyContent: "center" },
  day: { padding: 14, gap: 10, borderWidth: 1 },
  dayNum: { fontFamily: font.bodyBold, fontSize: 13 },
  post: { gap: 6 },
  postClip: { fontFamily: font.displayMedium, fontSize: 17 },
  postMeta: { flexDirection: "row", alignItems: "center", gap: 10 },
  platform: {
    fontFamily: font.bodyBold,
    fontSize: 12,
    paddingHorizontal: 9,
    paddingVertical: 2,
    borderRadius: 999,
    borderWidth: 1,
    overflow: "hidden",
  },
  bottom: { paddingHorizontal: 20, paddingTop: 12, gap: 8, borderTopWidth: StyleSheet.hairlineWidth },
  exportMsg: { fontFamily: font.body, fontSize: 13 },
});
