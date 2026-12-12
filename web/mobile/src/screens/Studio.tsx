import * as DocumentPicker from "expo-document-picker";
import * as ImagePicker from "expo-image-picker";
import { useState } from "react";
import {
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
import { HandNote, StepMark, handCorners } from "../components/Hand";
import TopBar from "../components/TopBar";
import { fail, tap } from "../haptics";
import { font, useTheme } from "../theme";

export interface StudioInput {
  audio: PickedFile | null;
  media: PickedFile[];
  artist: string;
  title: string;
}

interface Props {
  value: StudioInput;
  onChange: (v: StudioInput) => void;
  onSubmit: () => void;
  onBack: () => void;
  submitting: boolean;
  error: string | null;
}

// Bar heights for the track's waveform drawing: fixed, so it never jumps.
const WAVE = Array.from({ length: 40 }, (_, i) =>
  Math.round(18 + 82 * Math.abs(Math.sin(i * 0.71) * Math.cos(i * 0.19 + 0.4))),
);

function formatSize(bytes?: number) {
  if (!bytes) return "";
  return bytes >= 1_000_000 ? `${(bytes / 1_000_000).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1000))} KB`;
}

export default function Studio({ value, onChange, onSubmit, onBack, submitting, error }: Props) {
  const { t } = useTheme();
  const insets = useSafeAreaInsets();
  const [pickError, setPickError] = useState<string | null>(null);
  const canSubmit = !!value.audio && value.media.length > 0 && !submitting;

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
      onChange({
        ...value,
        media: res.assets.map((a, i) => ({
          uri: a.uri,
          name: a.fileName ?? `media-${i + 1}.${a.type === "video" ? "mp4" : "jpg"}`,
          type: a.mimeType ?? (a.type === "video" ? "video/mp4" : "image/jpeg"),
          size: a.fileSize,
        })),
      });
    } catch {
      fail();
      setPickError("Couldn't open your gallery. Check that Off Beat may access photos, then try again.");
    }
  }

  const well = [styles.well, handCorners, { backgroundColor: t.bg, borderColor: t.line }];

  return (
    <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === "ios" ? "padding" : undefined}>
      <TopBar onBack={onBack} backLabel="Back to home" />
      <ScrollView contentContainerStyle={styles.scroll} keyboardShouldPersistTaps="handled">
        <Text style={[styles.title, { color: t.text }]} accessibilityRole="header">
          Make your clips
        </Text>
        <Text style={[styles.lede, { color: t.muted }]}>
          A track and a few photos or phone clips. Ten beat-synced clips come back.
        </Text>

        <View style={[styles.desk, { backgroundColor: t.surface, borderColor: t.line }]}>
          {/* 1. Track */}
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={value.audio ? `Track: ${value.audio.name}. Tap to replace` : "Add your track"}
            onPress={pickTrack}
            style={({ pressed }) => [well, value.audio && styles.filled, pressed && { borderColor: t.accent }]}
          >
            <View style={styles.head}>
              <StepMark n={1} />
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
                    backgroundColor: value.audio ? (i % 4 === 0 ? t.accent2 : t.accent) : t.line,
                  }}
                />
              ))}
            </View>
            {value.audio ? (
              <View>
                <Text style={[styles.fileName, { color: t.text }]} numberOfLines={1}>
                  {value.audio.name}
                </Text>
                <Text style={[styles.hint, { color: t.muted }]}>{formatSize(value.audio.size)}. Tap to replace</Text>
              </View>
            ) : (
              <Text style={[styles.hint, { color: t.muted }]}>MP3 or WAV, the full song. Tap to choose.</Text>
            )}
          </Pressable>

          {/* 2. Photos and clips */}
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={
              value.media.length ? `${value.media.length} photos and clips. Tap to replace` : "Add photos and clips"
            }
            onPress={pickMedia}
            style={({ pressed }) => [well, value.media.length > 0 && styles.filled, pressed && { borderColor: t.accent }]}
          >
            <View style={styles.head}>
              <StepMark n={2} />
              <Text style={[styles.stepTitle, { color: t.text }]}>Photos and clips</Text>
            </View>
            {value.media.length ? (
              <View style={styles.thumbs}>
                {value.media.slice(0, 7).map((m, i) =>
                  m.type.startsWith("image/") ? (
                    <Image
                      key={m.uri}
                      source={{ uri: m.uri }}
                      style={[styles.thumb, { transform: [{ rotate: i % 2 ? "2deg" : "-3deg" }] }]}
                    />
                  ) : (
                    <View key={m.uri} style={[styles.thumb, styles.thumbVideo, { backgroundColor: t.surface2 }]}>
                      <Text style={{ color: t.muted, fontFamily: font.bodyBold, fontSize: 10 }}>Video</Text>
                    </View>
                  ),
                )}
                {value.media.length > 7 && (
                  <View style={[styles.thumb, styles.thumbVideo, { backgroundColor: t.surface2 }]}>
                    <Text style={{ color: t.muted, fontFamily: font.bodyBold, fontSize: 12 }}>
                      +{value.media.length - 7}
                    </Text>
                  </View>
                )}
              </View>
            ) : (
              <View style={styles.polaroids}>
                {[-8, 4, -2].map((r, i) => (
                  <View
                    key={i}
                    style={[
                      styles.polaroid,
                      { left: i * 40, backgroundColor: t.surface, borderColor: t.line, transform: [{ rotate: `${r}deg` }] },
                    ]}
                  >
                    <View style={{ flex: 1, borderRadius: 2, backgroundColor: i === 1 ? t.accent2 : t.accent, opacity: 0.75 }} />
                  </View>
                ))}
              </View>
            )}
            <Text style={[styles.hint, { color: t.muted }]}>
              {value.media.length
                ? `${value.media.length} file${value.media.length === 1 ? "" : "s"}. Tap to replace`
                : "From your gallery. Ten or more works best."}
            </Text>
          </Pressable>
          {pickError && <Text style={[styles.error, { color: t.danger }]}>{pickError}</Text>}

          {/* 3. Details */}
          <View style={[styles.head, { marginTop: 6 }]}>
            <StepMark n={3} />
            <Text style={[styles.stepTitle, { color: t.text }]}>Details</Text>
          </View>
          <Field label="Artist name" value={value.artist} onChangeText={(artist) => onChange({ ...value, artist })} />
          <Field label="Track title" value={value.title} onChangeText={(title) => onChange({ ...value, title })} />
        </View>
        {error && (
          <Text style={[styles.error, { color: t.danger }]} accessibilityRole="alert">
            {error}
          </Text>
        )}
        {canSubmit && <HandNote style={styles.note}>ten clips, all on the beat</HandNote>}
      </ScrollView>

      <View style={[styles.bottom, { paddingBottom: Math.max(insets.bottom, 16), backgroundColor: t.bg, borderColor: t.line }]}>
        <Button
          label={submitting ? "Uploading" : "Make clips"}
          kind="primary"
          big
          disabled={!canSubmit}
          onPress={onSubmit}
        />
        {!value.audio || !value.media.length ? (
          <Text style={[styles.need, { color: t.muted }]}>
            {!value.audio ? "Add a track" : "Add some photos or clips"} to start.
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
    <View style={{ gap: 6 }}>
      <Text style={{ color: t.muted, fontFamily: font.bodyMedium, fontSize: 14 }}>{label}</Text>
      <TextInput
        value={value}
        onChangeText={onChangeText}
        placeholder="Optional"
        placeholderTextColor={t.muted}
        accessibilityLabel={label}
        onFocus={() => setFocus(true)}
        onBlur={() => setFocus(false)}
        autoCorrect={false}
        style={[
          styles.input,
          {
            color: t.text,
            backgroundColor: t.bg,
            borderColor: focus ? t.accent : t.line,
          },
        ]}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  scroll: { paddingHorizontal: 20, paddingBottom: 32 },
  title: { fontFamily: font.display, fontSize: 36, letterSpacing: -1, marginTop: 8 },
  lede: { fontFamily: font.body, fontSize: 16, lineHeight: 23, marginTop: 6 },
  desk: {
    marginTop: 22,
    padding: 14,
    gap: 14,
    borderWidth: 1,
    borderTopLeftRadius: 34,
    borderTopRightRadius: 26,
    borderBottomRightRadius: 38,
    borderBottomLeftRadius: 24,
  },
  well: { padding: 16, gap: 12, borderWidth: 2, borderStyle: "dashed" },
  filled: { borderStyle: "solid" },
  head: { flexDirection: "row", alignItems: "center", gap: 10 },
  stepTitle: { fontFamily: font.display, fontSize: 22, letterSpacing: -0.4 },
  wave: { flexDirection: "row", alignItems: "center", gap: 3, height: 48 },
  fileName: { fontFamily: font.bodyBold, fontSize: 15 },
  hint: { fontFamily: font.body, fontSize: 14, lineHeight: 20 },
  thumbs: { flexDirection: "row", flexWrap: "wrap", gap: 6 },
  thumb: { width: 44, height: 44, borderRadius: 8 },
  thumbVideo: { alignItems: "center", justifyContent: "center" },
  polaroids: { height: 64 },
  polaroid: {
    position: "absolute",
    top: 4,
    width: 50,
    height: 58,
    padding: 4,
    paddingBottom: 14,
    borderRadius: 4,
    borderWidth: 1,
  },
  input: {
    minHeight: 52,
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
  bottom: { paddingHorizontal: 20, paddingTop: 14, gap: 8, borderTopWidth: StyleSheet.hairlineWidth },
  note: { alignSelf: "flex-end", marginTop: 18, marginRight: 24 },
  need: { textAlign: "center", fontFamily: font.body, fontSize: 13 },
});
