import * as DocumentPicker from "expo-document-picker";
import * as ImagePicker from "expo-image-picker";
import { useEffect, useRef, useState } from "react";
import {
  Animated,
  Easing,
  Image,
  KeyboardAvoidingView,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import type { PickedFile } from "../api";
import Button from "../components/Button";
import { StepMark, handCorners } from "../components/Hand";
import TemplateArt from "../components/TemplateArt";
import TopBar from "../components/TopBar";
import { fail, tap } from "../haptics";
import { font, useTheme } from "../theme";
import type { ClipTemplate } from "../types";

export interface StudioInput {
  audio: PickedFile | null;
  media: PickedFile[];
  poster: PickedFile | null;
  artist: string;
  title: string;
}

interface Props {
  value: StudioInput;
  onChange: (v: StudioInput) => void;
  onSubmit: () => void;
  submitting: boolean;
  error: string | null;
  returningArtist?: string;
  // Who is logged in, with a way out.
  accountName?: string;
  onLogout?: () => void;
}

// One bar at 120 BPM: the phrase and the highlighted template change on
// every bar, until the artist taps a template.
const BAR_MS = 2000;

const LOOKS: { phrase: string; name: string; template: ClipTemplate }[] = [
  { phrase: "POV lyric clips", name: "POV", template: "pov_lyrics" },
  { phrase: "karaoke clips", name: "Karaoke", template: "karaoke" },
  { phrase: "drop transitions", name: "Drop", template: "drop_transition" },
  { phrase: "beat photo dumps", name: "Photos", template: "photo_dump" },
  { phrase: "backstage cuts", name: "Backstage", template: "behind_the_scenes" },
];

// Bar heights for the track's waveform drawing: fixed, so it never jumps.
const WAVE = Array.from({ length: 22 }, (_, i) =>
  Math.round(18 + 82 * Math.abs(Math.sin(i * 0.71) * Math.cos(i * 0.19 + 0.4))),
);

// The same photo picked in two rounds counts once. The picker hands out a new
// cache copy each time, so the uri alone can't tell; name and size can.
function mediaKey(m: PickedFile): string {
  return m.size ? `${m.name}:${m.size}` : m.uri;
}

function addMedia(current: PickedFile[], picked: PickedFile[]): PickedFile[] {
  const seen = new Set(current.map(mediaKey));
  const added = picked.filter((m) => {
    const k = mediaKey(m);
    if (seen.has(k)) return false;
    seen.add(k);
    return true;
  });
  return [...current, ...added];
}

// What render can put at the end of a clip; the API takes nothing else.
const POSTER_TYPES: Record<string, string> = { "image/jpeg": "jpg", "image/png": "png", "image/webp": "webp" };

function formatSize(bytes?: number) {
  if (!bytes) return "";
  return bytes >= 1_000_000 ? `${(bytes / 1_000_000).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1000))} KB`;
}

// The one screen the app opens on: what Off Beat makes (the kinetic title
// and the five looks) above the three steps to make it.
export default function Studio({
  value,
  onChange,
  onSubmit,
  submitting,
  error,
  returningArtist,
  accountName,
  onLogout,
}: Props) {
  const { t, reduceMotion } = useTheme();
  const insets = useSafeAreaInsets();
  const [pickError, setPickError] = useState<string | null>(null);
  const [active, setActive] = useState(0);
  const [picked, setPicked] = useState(false);
  const word = useRef(new Animated.Value(1)).current;
  const canSubmit = !!value.audio && value.media.length > 0 && !submitting;

  useEffect(() => {
    if (reduceMotion || picked) return;
    const id = setInterval(() => setActive((i) => (i + 1) % LOOKS.length), BAR_MS);
    return () => clearInterval(id);
  }, [reduceMotion, picked]);

  useEffect(() => {
    if (reduceMotion) return;
    word.setValue(0);
    Animated.timing(word, { toValue: 1, duration: 500, easing: Easing.out(Easing.cubic), useNativeDriver: true }).start();
  }, [active, word, reduceMotion]);

  async function pickTrack() {
    tap();
    const res = await DocumentPicker.getDocumentAsync({ type: "audio/*", copyToCacheDirectory: true });
    if (res.canceled || !res.assets?.[0]) return;
    const a = res.assets[0];
    setPickError(null);
    onChange({ ...value, audio: { uri: a.uri, name: a.name, type: a.mimeType ?? "audio/mpeg", size: a.size } });
  }

  async function pickMedia() {
    tap();
    try {
      const res = await ImagePicker.launchImageLibraryAsync({
        mediaTypes: ["images", "videos"],
        allowsMultipleSelection: true,
        selectionLimit: 0,
        quality: 0.9,
      });
      if (res.canceled || !res.assets?.length) return;
      setPickError(null);
      const n = value.media.length;
      // Each pick adds to what is already there instead of replacing it.
      onChange({
        ...value,
        media: addMedia(
          value.media,
          res.assets.map((a, i) => ({
            uri: a.uri,
            name: a.fileName ?? `media-${n + i + 1}.${a.type === "video" ? "mp4" : "jpg"}`,
            type: a.mimeType ?? (a.type === "video" ? "video/mp4" : "image/jpeg"),
            size: a.fileSize,
          })),
        ),
      });
    } catch {
      fail();
      setPickError("Couldn't open your gallery. Check that Off Beat may access photos, then try again.");
    }
  }

  // Videos saved from the web often sit in Downloads, outside the gallery.
  async function pickMediaFiles() {
    tap();
    const res = await DocumentPicker.getDocumentAsync({
      type: ["image/*", "video/*"],
      multiple: true,
      copyToCacheDirectory: true,
    });
    if (res.canceled || !res.assets?.length) return;
    setPickError(null);
    onChange({
      ...value,
      media: addMedia(
        value.media,
        res.assets.map((a) => ({
          uri: a.uri,
          name: a.name,
          type: a.mimeType ?? (a.name.toLowerCase().endsWith(".mp4") ? "video/mp4" : "image/jpeg"),
          size: a.size,
        })),
      ),
    });
  }

  async function pickPoster() {
    tap();
    try {
      const res = await ImagePicker.launchImageLibraryAsync({
        mediaTypes: ["images"],
        quality: 1,
        // iPhone photos are often HEIC: ask for a JPEG copy instead.
        preferredAssetRepresentationMode: ImagePicker.UIImagePickerPreferredAssetRepresentationMode.Compatible,
      });
      if (res.canceled || !res.assets?.[0]) return;
      const a = res.assets[0];
      const type = (a.mimeType ?? "image/jpeg").toLowerCase();
      const ext = POSTER_TYPES[type];
      if (!ext) {
        fail();
        setPickError("The poster needs to be a JPG, PNG or WEBP image.");
        return;
      }
      setPickError(null);
      const base = (a.fileName ?? "poster").replace(/\.[^.]+$/, "");
      onChange({ ...value, poster: { uri: a.uri, name: `${base}.${ext}`, type, size: a.fileSize } });
    } catch {
      fail();
      setPickError("Couldn't open your gallery. Check that Off Beat may access photos, then try again.");
    }
  }

  function removeMedia(key: string) {
    tap();
    onChange({ ...value, media: value.media.filter((m) => mediaKey(m) !== key) });
  }

  const hasTrack = !!value.audio;
  const hasMedia = value.media.length > 0;
  const well = [styles.well, handCorners, { backgroundColor: t.surface, borderColor: t.line }];

  return (
    <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === "ios" ? "padding" : undefined}>
      <TopBar />
      <ScrollView contentContainerStyle={styles.scroll} keyboardShouldPersistTaps="handled">
        {accountName ? (
          <View style={styles.account}>
            <Text style={[styles.accountText, { color: t.muted }]} numberOfLines={1}>
              Logged in as {accountName}
            </Text>
            {onLogout && (
              <Pressable accessibilityRole="button" onPress={onLogout} hitSlop={10}>
                <Text style={[styles.accountText, styles.logout, { color: t.accentText }]}>Log out</Text>
              </Pressable>
            )}
          </View>
        ) : null}
        {returningArtist ? (
          <Text style={[styles.welcome, { color: t.muted }]}>Welcome back, {returningArtist}.</Text>
        ) : null}
        <Text style={[styles.title, { color: t.text }]} accessibilityRole="header">
          Turn one track into
        </Text>
        <View style={[styles.marker, { backgroundColor: t.accentSoft }]}>
          <Animated.Text
            style={[
              styles.title,
              {
                color: t.accentText,
                opacity: word,
                transform: [{ translateY: word.interpolate({ inputRange: [0, 1], outputRange: [18, 0] }) }],
              },
            ]}
          >
            {LOOKS[active].phrase}
          </Animated.Text>
        </View>

        {/* The five looks every run makes. Tapping one shows it in the title. */}
        <View style={styles.strip} accessibilityRole="tablist" accessibilityLabel="The five clip looks">
          {LOOKS.map((look, i) => {
            const on = i === active;
            return (
              <Pressable
                key={look.template}
                accessibilityRole="tab"
                accessibilityState={{ selected: on }}
                accessibilityLabel={look.phrase}
                onPress={() => {
                  tap();
                  setPicked(true);
                  setActive(i);
                }}
                style={styles.look}
              >
                <View
                  style={[
                    styles.lookFrame,
                    { borderColor: on ? t.accent : "transparent", transform: [{ translateY: on ? -4 : 0 }] },
                  ]}
                >
                  <TemplateArt template={look.template} scale={0.42} />
                </View>
                <Text
                  style={[styles.lookName, { color: on ? t.text : t.muted, fontFamily: on ? font.bodyBold : font.body }]}
                  numberOfLines={1}
                >
                  {look.name}
                </Text>
              </Pressable>
            );
          })}
        </View>

        {/* 1 and 2 side by side: the two things only the artist can bring. */}
        <View style={styles.pair}>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={hasTrack ? `Track: ${value.audio?.name}. Tap to replace` : "Add your track"}
            onPress={pickTrack}
            style={({ pressed }) => [well, hasTrack && styles.filled, pressed && { borderColor: t.accent }]}
          >
            <View style={styles.head}>
              <StepMark n={1} size={34} done={hasTrack} />
              <Text style={[styles.stepTitle, { color: t.text }]}>Track</Text>
            </View>
            <View style={styles.wave}>
              {WAVE.map((h, i) => (
                <View
                  key={i}
                  style={{
                    flex: 1,
                    height: `${h}%`,
                    borderRadius: 2,
                    backgroundColor: hasTrack ? (i % 4 === 0 ? t.accent2 : t.accent) : t.line,
                  }}
                />
              ))}
            </View>
            <Text style={[styles.hint, { color: hasTrack ? t.text : t.muted }]} numberOfLines={1}>
              {hasTrack ? value.audio?.name : "MP3 or WAV"}
            </Text>
            <Text style={[styles.small, { color: t.muted }]} numberOfLines={1}>
              {hasTrack ? formatSize(value.audio?.size) : "The full song"}
            </Text>
          </Pressable>

          <Pressable
            accessibilityRole="button"
            accessibilityLabel={hasMedia ? `${value.media.length} photos and clips. Tap to add more` : "Add photos and clips"}
            onPress={pickMedia}
            style={({ pressed }) => [well, hasMedia && styles.filled, pressed && { borderColor: t.accent }]}
          >
            <View style={styles.head}>
              <StepMark n={2} size={34} done={hasMedia} />
              <Text style={[styles.stepTitle, { color: t.text }]}>Photos</Text>
            </View>
            {hasMedia ? (
              <View style={styles.thumbs}>
                {value.media.slice(0, 3).map((m, i) =>
                  m.type.startsWith("image/") ? (
                    <Image
                      key={m.uri}
                      source={{ uri: m.uri }}
                      style={[styles.thumb, { transform: [{ rotate: i % 2 ? "3deg" : "-4deg" }] }]}
                    />
                  ) : (
                    <View key={m.uri} style={[styles.thumb, styles.thumbVideo, { backgroundColor: t.surface2 }]}>
                      <Text style={{ color: t.muted, fontFamily: font.bodyBold, fontSize: 10 }}>Video</Text>
                    </View>
                  ),
                )}
              </View>
            ) : (
              <View style={styles.polaroids}>
                {[-8, 4, -2].map((r, i) => (
                  <View
                    key={i}
                    style={[
                      styles.polaroid,
                      { left: i * 26, backgroundColor: t.surface, borderColor: t.line, transform: [{ rotate: `${r}deg` }] },
                    ]}
                  >
                    <View style={{ flex: 1, borderRadius: 2, backgroundColor: i === 1 ? t.accent2 : t.accent, opacity: 0.75 }} />
                  </View>
                ))}
              </View>
            )}
            <Text style={[styles.hint, { color: hasMedia ? t.text : t.muted }]} numberOfLines={1}>
              {hasMedia ? `${value.media.length} file${value.media.length === 1 ? "" : "s"}` : "Photos and clips"}
            </Text>
            <Text style={[styles.small, { color: t.muted }]} numberOfLines={1}>
              {hasMedia ? "Tap to add more" : "Ten or more is best"}
            </Text>
          </Pressable>
        </View>
        {/* Every picked file on its own, each removable. */}
        {hasMedia ? (
          <View style={styles.picked}>
            <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.pickedRow}>
              {value.media.map((m) => {
                const key = mediaKey(m);
                return (
                  <View key={key} style={styles.pickedItem}>
                    {m.type.startsWith("image/") ? (
                      <Image source={{ uri: m.uri }} style={styles.pickedThumb} />
                    ) : (
                      <View style={[styles.pickedThumb, styles.thumbVideo, { backgroundColor: t.surface2 }]}>
                        <Text style={{ color: t.muted, fontFamily: font.bodyBold, fontSize: 11 }}>Video</Text>
                      </View>
                    )}
                    <Pressable
                      accessibilityRole="button"
                      accessibilityLabel={`Remove ${m.name}`}
                      onPress={() => removeMedia(key)}
                      hitSlop={8}
                      style={[styles.remove, { backgroundColor: t.text, borderColor: t.bg }]}
                    >
                      <Text style={[styles.removeX, { color: t.bg }]}>×</Text>
                    </Pressable>
                  </View>
                );
              })}
              <Pressable
                accessibilityRole="button"
                accessibilityLabel="Add more photos and clips"
                onPress={pickMedia}
                style={[styles.pickedThumb, styles.addTile, { borderColor: t.line }]}
              >
                <Text style={[styles.addPlus, { color: t.muted }]}>+</Text>
              </Pressable>
            </ScrollView>
            <View style={styles.pickedBar}>
              <Pressable accessibilityRole="button" onPress={pickMediaFiles} hitSlop={8}>
                <Text style={[styles.link, { color: t.text }]}>Add from files</Text>
              </Pressable>
              <Pressable
                accessibilityRole="button"
                onPress={() => {
                  tap();
                  onChange({ ...value, media: [] });
                }}
                hitSlop={8}
              >
                <Text style={[styles.link, { color: t.muted }]}>Remove all</Text>
              </Pressable>
            </View>
          </View>
        ) : (
          <Pressable accessibilityRole="button" onPress={pickMediaFiles} hitSlop={8} style={styles.fromFiles}>
            <Text style={[styles.link, { color: t.muted }]}>Videos in Downloads? Add from files</Text>
          </Pressable>
        )}
        {/* 3. Poster, optional: every clip ends on it. */}
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={value.poster ? `Poster: ${value.poster.name}. Tap to replace` : "Add a poster, optional"}
          onPress={pickPoster}
          style={({ pressed }) => [
            well,
            styles.posterWell,
            value.poster && styles.filled,
            pressed && { borderColor: t.accent },
          ]}
        >
          {value.poster ? (
            <Image
              source={{ uri: value.poster.uri }}
              resizeMode="contain"
              style={[styles.posterThumb, { backgroundColor: t.bg, borderColor: t.line }]}
            />
          ) : (
            <View style={[styles.posterThumb, styles.posterEmpty, { borderColor: t.line }]}>
              <Text style={[styles.addPlus, { color: t.muted }]}>+</Text>
            </View>
          )}
          <View style={styles.posterText}>
            <View style={styles.head}>
              <StepMark n={3} size={34} done={!!value.poster} />
              <Text style={[styles.stepTitle, { color: t.text }]}>Poster</Text>
              <Text style={[styles.small, { color: t.muted }]}>optional</Text>
            </View>
            {value.poster ? (
              <>
                <Text style={[styles.hint, { color: t.text }]} numberOfLines={1}>
                  {value.poster.name}
                </Text>
                <Text style={[styles.small, { color: t.muted }]}>Every clip ends on it. Tap to replace</Text>
              </>
            ) : (
              <Text style={[styles.small, { color: t.muted }]}>
                Shown at the end of every clip. Vertical 9:16 looks best; other sizes are shown whole over a blurred
                background.
              </Text>
            )}
          </View>
        </Pressable>
        {value.poster ? (
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={`Remove ${value.poster.name}`}
            onPress={() => {
              tap();
              onChange({ ...value, poster: null });
            }}
            hitSlop={8}
            style={styles.fromFiles}
          >
            <Text style={[styles.link, { color: t.muted }]}>Remove poster</Text>
          </Pressable>
        ) : null}
        {pickError && <Text style={[styles.error, { color: t.danger }]}>{pickError}</Text>}

        {/* 4. Details, both optional. */}
        <View style={[styles.head, { marginTop: 18 }]}>
          <StepMark n={4} size={34} done={!!(value.artist.trim() || value.title.trim())} />
          <Text style={[styles.stepTitle, { color: t.text }]}>Details</Text>
          <Text style={[styles.small, { color: t.muted }]}>optional</Text>
        </View>
        <View style={styles.fields}>
          <Field label="Artist name" value={value.artist} onChangeText={(artist) => onChange({ ...value, artist })} />
          <Field label="Track title" value={value.title} onChangeText={(title) => onChange({ ...value, title })} />
        </View>
        {error && (
          <Text style={[styles.error, { color: t.danger }]} accessibilityRole="alert">
            {error}
          </Text>
        )}
      </ScrollView>

      <View style={[styles.bottom, { paddingBottom: Math.max(insets.bottom, 14), backgroundColor: t.bg, borderColor: t.line }]}>
        <Button
          label={submitting ? "Uploading" : canSubmit ? "Make ten clips" : "Make clips"}
          kind="primary"
          big
          disabled={!canSubmit}
          onPress={onSubmit}
        />
        {!canSubmit && !submitting ? (
          <Text style={[styles.need, { color: t.muted }]}>
            {!hasTrack && !hasMedia
              ? "Add a track and some photos to start."
              : !hasTrack
                ? "Add a track to start."
                : "Add some photos or clips to start."}
          </Text>
        ) : null}
      </View>
    </KeyboardAvoidingView>
  );
}

function Field({ label, value, onChangeText }: { label: string; value: string; onChangeText: (v: string) => void }) {
  const { t } = useTheme();
  const [focus, setFocus] = useState(false);
  return (
    <TextInput
      value={value}
      onChangeText={onChangeText}
      placeholder={label}
      placeholderTextColor={t.muted}
      accessibilityLabel={label}
      onFocus={() => setFocus(true)}
      onBlur={() => setFocus(false)}
      autoCorrect={false}
      style={[styles.input, { color: t.text, backgroundColor: t.surface, borderColor: focus ? t.accent : t.line }]}
    />
  );
}

const styles = StyleSheet.create({
  scroll: { paddingHorizontal: 20, paddingBottom: 24 },
  welcome: { fontFamily: font.body, fontSize: 14, marginBottom: 6 },
  account: { flexDirection: "row", alignItems: "center", gap: 12, marginBottom: 6 },
  accountText: { fontFamily: font.body, fontSize: 14, flexShrink: 1 },
  logout: { fontFamily: font.bodyMedium, textDecorationLine: "underline" },
  title: { fontFamily: font.display, fontSize: 30, lineHeight: 33, letterSpacing: -0.9 },
  marker: {
    alignSelf: "flex-start",
    marginTop: 4,
    paddingHorizontal: 10,
    paddingBottom: 3,
    overflow: "hidden",
    borderTopLeftRadius: 16,
    borderTopRightRadius: 8,
    borderBottomRightRadius: 18,
    borderBottomLeftRadius: 10,
    transform: [{ rotate: "-1.2deg" }],
  },
  strip: { flexDirection: "row", gap: 8, marginTop: 20 },
  look: { flex: 1, alignItems: "center", gap: 6 },
  lookFrame: {
    width: "100%",
    aspectRatio: 9 / 16,
    borderRadius: 12,
    borderWidth: 2,
    overflow: "hidden",
    backgroundColor: "#16161c",
  },
  lookName: { fontSize: 12 },
  pair: { flexDirection: "row", gap: 12, marginTop: 22 },
  well: { flex: 1, padding: 14, gap: 10, borderWidth: 2, borderStyle: "dashed" },
  filled: { borderStyle: "solid" },
  head: { flexDirection: "row", alignItems: "center", gap: 8 },
  stepTitle: { fontFamily: font.display, fontSize: 19, letterSpacing: -0.3 },
  wave: { flexDirection: "row", alignItems: "center", gap: 2, height: 40 },
  hint: { fontFamily: font.bodyBold, fontSize: 14 },
  small: { fontFamily: font.body, fontSize: 12 },
  thumbs: { flexDirection: "row", gap: 4, height: 40, alignItems: "center" },
  thumb: { width: 38, height: 38, borderRadius: 7 },
  thumbVideo: { alignItems: "center", justifyContent: "center" },
  polaroids: { height: 40 },
  polaroid: {
    position: "absolute",
    top: 0,
    width: 34,
    height: 40,
    padding: 3,
    paddingBottom: 9,
    borderRadius: 3,
    borderWidth: 1,
  },
  picked: { marginTop: 14, gap: 10 },
  pickedRow: { gap: 10, paddingTop: 8, paddingRight: 8 },
  pickedItem: { position: "relative" },
  pickedThumb: { width: 60, height: 60, borderRadius: 10 },
  remove: {
    position: "absolute",
    top: -7,
    right: -7,
    width: 24,
    height: 24,
    borderRadius: 12,
    borderWidth: 2,
    alignItems: "center",
    justifyContent: "center",
  },
  removeX: { fontFamily: font.bodyBold, fontSize: 15, lineHeight: 17 },
  addTile: { borderWidth: 2, borderStyle: "dashed", alignItems: "center", justifyContent: "center" },
  addPlus: { fontFamily: font.display, fontSize: 26 },
  pickedBar: { flexDirection: "row", justifyContent: "space-between" },
  link: { fontFamily: font.bodyBold, fontSize: 13, textDecorationLine: "underline" },
  fromFiles: { marginTop: 10, alignSelf: "flex-start" },
  posterWell: { flexDirection: "row", alignItems: "center", gap: 14, marginTop: 18 },
  posterThumb: { width: 54, height: 96, borderRadius: 10, borderWidth: 1 },
  posterEmpty: { borderStyle: "dashed", alignItems: "center", justifyContent: "center" },
  posterText: { flex: 1, gap: 6 },
  fields: { gap: 10, marginTop: 12 },
  input: {
    minHeight: 50,
    paddingHorizontal: 16,
    borderWidth: 1,
    fontFamily: font.body,
    fontSize: 16,
    borderTopLeftRadius: 18,
    borderTopRightRadius: 14,
    borderBottomRightRadius: 20,
    borderBottomLeftRadius: 12,
  },
  error: { fontFamily: font.body, fontSize: 14, marginTop: 10 },
  bottom: { paddingHorizontal: 20, paddingTop: 12, gap: 6, borderTopWidth: StyleSheet.hairlineWidth },
  need: { textAlign: "center", fontFamily: font.body, fontSize: 13 },
});
