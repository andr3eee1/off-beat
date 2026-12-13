import { BricolageGrotesque_600SemiBold } from "@expo-google-fonts/bricolage-grotesque/600SemiBold";
import { BricolageGrotesque_700Bold } from "@expo-google-fonts/bricolage-grotesque/700Bold";
import { Gaegu_700Bold } from "@expo-google-fonts/gaegu/700Bold";
import { InstrumentSans_400Regular } from "@expo-google-fonts/instrument-sans/400Regular";
import { InstrumentSans_500Medium } from "@expo-google-fonts/instrument-sans/500Medium";
import { InstrumentSans_700Bold } from "@expo-google-fonts/instrument-sans/700Bold";
import { useFonts } from "expo-font";
import { StatusBar } from "expo-status-bar";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AccessibilityInfo, Animated, BackHandler, Easing, StyleSheet, useColorScheme } from "react-native";
import { SafeAreaProvider, SafeAreaView } from "react-native-safe-area-context";
import { type Account, ApiError, createJob, getMe, logout } from "./src/api";
import Opening from "./src/components/Opening";
import Stars from "./src/components/Stars";
import { fail } from "./src/haptics";
import Login from "./src/screens/Login";
import Progress from "./src/screens/Progress";
import Results from "./src/screens/Results";
import Studio, { type StudioInput } from "./src/screens/Studio";
import { load, save } from "./src/store";
import { ThemeContext, dark, light } from "./src/theme";
import type { JobStatus } from "./src/types";

// The app opens straight on the studio: it is a tool, not a landing page.
type Screen = "studio" | "progress" | "results";

// Fonts get this long before the opening screen gives up on them and the
// app goes on with system fonts, so a slow connection never stalls it.
const FONT_WAIT_MS = 2500;

const EMPTY: StudioInput = { audio: null, media: [], poster: null, artist: "", title: "" };

export default function App() {
  const [fontsLoaded, fontError] = useFonts({
    Display: BricolageGrotesque_700Bold,
    DisplayMedium: BricolageGrotesque_600SemiBold,
    Body: InstrumentSans_400Regular,
    BodyMedium: InstrumentSans_500Medium,
    BodyBold: InstrumentSans_700Bold,
    Hand: Gaegu_700Bold,
  });

  // Theme follows the phone until the artist picks one; the pick is saved.
  const system = useColorScheme();
  const saved = useMemo(load, []);
  const [themeChoice, setThemeChoice] = useState<"light" | "dark" | undefined>(saved.theme);
  const t = (themeChoice ?? (system === "light" ? "light" : "dark")) === "light" ? light : dark;

  const [reduceMotion, setReduceMotion] = useState(false);
  useEffect(() => {
    AccessibilityInfo.isReduceMotionEnabled().then(setReduceMotion).catch(() => {});
    const sub = AccessibilityInfo.addEventListener("reduceMotionChanged", setReduceMotion);
    return () => sub.remove();
  }, []);

  const [screen, setScreen] = useState<Screen>("studio");
  const [artist, setArtist] = useState(saved.artist);
  const [input, setInput] = useState<StudioInput>(EMPTY);
  const [job, setJob] = useState<JobStatus | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Making clips needs a login. undefined while the app asks who is logged in.
  const [account, setAccount] = useState<Account | null | undefined>(undefined);
  const [loginNotice, setLoginNotice] = useState<string | null>(null);
  useEffect(() => {
    getMe()
      .then(setAccount)
      .catch(() => {
        setAccount(null);
        setLoginNotice("Couldn't reach Off Beat. Check the connection, then log in.");
      });
  }, []);

  const startOver = useCallback(() => {
    setJob(null);
    setInput(EMPTY);
    setScreen("studio");
  }, []);

  // Android back returns to the studio from progress or results, and leaves
  // the app from the studio.
  useEffect(() => {
    const sub = BackHandler.addEventListener("hardwareBackPress", () => {
      if (screen === "studio") return false;
      startOver();
      return true;
    });
    return () => sub.remove();
  }, [screen, startOver]);

  async function submit() {
    if (!input.audio || !input.media.length) return;
    setSubmitting(true);
    setError(null);
    try {
      const created = await createJob({
        audio: input.audio,
        media: input.media,
        poster: input.poster ?? undefined,
        artistName: input.artist.trim() || undefined,
        trackTitle: input.title.trim() || undefined,
      });
      if (input.artist.trim()) {
        setArtist(input.artist.trim());
        save({ artist: input.artist.trim() });
      }
      setJob(created);
      setScreen("progress");
    } catch (e) {
      fail();
      if (e instanceof ApiError && e.status === 401) {
        // The login ran out: log in again. The picks stay, nothing was sent.
        setAccount(null);
        setLoginNotice("Your login ran out. Log in again; your track and photos are still picked.");
      } else if (e instanceof ApiError && e.status === 429) {
        setError(`${e.message}.`);
      } else if (e instanceof ApiError) {
        setError(`${e.message}. Try again.`);
      } else {
        setError("Upload failed. Check the connection and try again.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  // Each screen arrives with a short rise and fade, so the change reads.
  const enter = useRef(new Animated.Value(1)).current;
  useEffect(() => {
    if (reduceMotion) return;
    enter.setValue(0);
    Animated.timing(enter, { toValue: 1, duration: 320, easing: Easing.out(Easing.cubic), useNativeDriver: true }).start();
  }, [screen, enter, reduceMotion]);

  const [fontTimeout, setFontTimeout] = useState(false);
  useEffect(() => {
    const id = setTimeout(() => setFontTimeout(true), FONT_WAIT_MS);
    return () => clearTimeout(id);
  }, []);

  // The opening screen covers the app on launch, then fades away.
  const [opened, setOpened] = useState(false);
  const [openingGone, setOpeningGone] = useState(false);
  const curtain = useRef(new Animated.Value(1)).current;
  const finishOpening = useCallback(() => {
    setOpened(true);
    Animated.timing(curtain, { toValue: 0, duration: 700, easing: Easing.inOut(Easing.quad), useNativeDriver: true }).start(
      () => setOpeningGone(true),
    );
  }, [curtain]);

  const ctx = {
    t,
    reduceMotion,
    toggle: () => {
      const next = t.scheme === "dark" ? "light" : "dark";
      setThemeChoice(next);
      save({ theme: next });
    },
  };

  const summary = `${input.title.trim() || input.audio?.name || "Your track"}, with ${input.media.length} photo${
    input.media.length === 1 ? "" : "s"
  } and clip${input.media.length === 1 ? "" : "s"}${input.poster ? ", ending on your poster" : ""}`;

  return (
    <ThemeContext.Provider value={ctx}>
      <SafeAreaProvider>
        <SafeAreaView style={{ flex: 1, backgroundColor: t.bg }} edges={["top", "left", "right"]}>
          <StatusBar style={!opened || t.scheme === "dark" ? "light" : "dark"} />
          <Stars />
          <Animated.View
            style={{
              flex: 1,
              opacity: enter,
              transform: [{ translateY: enter.interpolate({ inputRange: [0, 1], outputRange: [14, 0] }) }],
            }}
          >
            {screen === "studio" && account === null && (
              <Login
                notice={loginNotice}
                onLoggedIn={(a) => {
                  setAccount(a);
                  setLoginNotice(null);
                  setError(null);
                }}
              />
            )}
            {screen === "studio" && account && (
              <Studio
                accountName={account.name || account.email}
                onLogout={() => {
                  logout();
                  setAccount(null);
                }}
                value={input}
                onChange={setInput}
                onSubmit={submit}
                submitting={submitting}
                error={error}
                returningArtist={artist}
              />
            )}
            {screen === "progress" && job && (
              <Progress
                initial={job}
                summary={summary}
                onDone={(done) => {
                  setJob(done);
                  setScreen("results");
                }}
                onCancel={startOver}
              />
            )}
            {screen === "results" && job && <Results job={job} onStartOver={startOver} />}
          </Animated.View>
        </SafeAreaView>
        {!openingGone && (
          <Animated.View style={[StyleSheet.absoluteFill, { opacity: curtain }]} pointerEvents={opened ? "none" : "auto"}>
            <Opening
              ready={fontsLoaded || !!fontError || fontTimeout}
              reduceMotion={reduceMotion}
              onDone={finishOpening}
            />
          </Animated.View>
        )}
      </SafeAreaProvider>
    </ThemeContext.Provider>
  );
}
