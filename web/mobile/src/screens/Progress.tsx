import { useEffect, useRef, useState } from "react";
import { StyleSheet, Text, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { ApiError, getJob } from "../api";
import BeatRuler from "../components/BeatRuler";
import Button from "../components/Button";
import { handCorners } from "../components/Hand";
import TopBar from "../components/TopBar";
import { fail, success } from "../haptics";
import { font, useTheme } from "../theme";
import type { JobStage, JobStatus } from "../types";

const STEPS: { label: string; stages: JobStage[] }[] = [
  { label: "Listening", stages: ["queued", "analyzing"] },
  { label: "Cutting clips", stages: ["rendering"] },
  { label: "Writing captions", stages: ["generating_copy"] },
];

interface Props {
  initial: JobStatus;
  summary: string;
  onDone: (job: JobStatus) => void;
  onCancel: () => void;
}

// Polls the job once a second until it is done or failed.
export default function Progress({ initial, summary, onDone, onCancel }: Props) {
  const { t } = useTheme();
  const insets = useSafeAreaInsets();
  const [job, setJob] = useState(initial);
  const [netError, setNetError] = useState<string | null>(null);
  const doneRef = useRef(onDone);
  doneRef.current = onDone;

  useEffect(() => {
    let alive = true;
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      try {
        const next = await getJob(initial.id);
        if (!alive) return;
        setNetError(null);
        setJob(next);
        if (next.status === "done") {
          success();
          setTimeout(() => alive && doneRef.current(next), 500);
          return;
        }
        if (next.status === "failed") {
          fail();
          return;
        }
      } catch (e) {
        if (!alive) return;
        // Another account's job (or one that is gone) won't come back: stop asking.
        if (e instanceof ApiError && (e.status === 404 || e.status === 401)) {
          setNetError(e.status === 404 ? e.message : "Your login ran out. Log in again to follow this job.");
          return;
        }
        setNetError(e instanceof Error ? e.message : "Lost the connection. Retrying.");
      }
      if (alive) timer = setTimeout(poll, 1000);
    };
    timer = setTimeout(poll, 600);
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, [initial.id]);

  const failed = job.status === "failed";
  const activeIdx = STEPS.findIndex((s) => s.stages.includes(job.status));
  const pct = job.status === "done" ? 100 : Math.round(job.progress);

  return (
    <View style={{ flex: 1 }}>
      <TopBar />
      <View style={styles.body}>
        <Text style={[styles.title, { color: t.text }]} accessibilityRole="header">
          {failed ? "That didn't work" : job.status === "done" ? "Your clips are ready" : "Making your clips"}
        </Text>
        <Text style={[styles.summary, { color: t.muted }]} numberOfLines={2}>
          {summary}
        </Text>

        <View style={[styles.panel, handCorners, { backgroundColor: t.surface, borderColor: t.line }]}>
          <BeatRuler progress={pct} failed={failed} />
          <Text style={[styles.pct, { color: failed ? t.danger : t.text }]} accessibilityLiveRegion="polite">
            {pct}%
          </Text>
          <View style={styles.steps}>
            {STEPS.map((s, i) => {
              const done = job.status === "done" || (activeIdx > -1 && i < activeIdx);
              const active = i === activeIdx && !failed;
              return (
                <View
                  key={s.label}
                  style={[styles.step, { backgroundColor: active ? t.accentSoft : t.surface2 }]}
                  accessibilityState={{ selected: active }}
                >
                  <Text
                    style={{
                      fontFamily: active ? font.bodyBold : font.body,
                      fontSize: 13,
                      color: active ? t.accentText : done ? t.text : t.muted,
                    }}
                  >
                    {s.label}
                  </Text>
                </View>
              );
            })}
          </View>
          {failed && (
            <Text style={[styles.err, { color: t.danger }]} accessibilityRole="alert">
              {job.error || "The job failed. Start over and try again."}
            </Text>
          )}
          {netError && !failed && <Text style={[styles.err, { color: t.muted }]}>{netError}</Text>}
        </View>
      </View>
      <View style={[styles.bottom, { paddingBottom: Math.max(insets.bottom, 16) }]}>
        <Button label={failed ? "Start over" : "Cancel"} onPress={onCancel} big kind={failed ? "primary" : "ghost"} />
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  body: { flex: 1, paddingHorizontal: 20, paddingTop: 8 },
  title: { fontFamily: font.display, fontSize: 36, letterSpacing: -1 },
  summary: { fontFamily: font.body, fontSize: 16, marginTop: 6 },
  panel: { marginTop: 26, padding: 16, gap: 18, borderWidth: 1 },
  pct: { fontFamily: font.display, fontSize: 64, letterSpacing: -2, lineHeight: 68 },
  steps: { flexDirection: "row", flexWrap: "wrap", gap: 8 },
  step: { paddingHorizontal: 12, paddingVertical: 7, borderRadius: 999 },
  err: { fontFamily: font.body, fontSize: 14 },
  bottom: { paddingHorizontal: 20, paddingTop: 12 },
});
