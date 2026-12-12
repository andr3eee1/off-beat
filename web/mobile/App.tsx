import Constants from "expo-constants";
import { StatusBar } from "expo-status-bar";
import { useEffect, useRef, useState } from "react";
import { BackHandler, Pressable, StyleSheet, Text, View } from "react-native";
import { SafeAreaProvider, SafeAreaView } from "react-native-safe-area-context";
import { WebView } from "react-native-webview";

const BG = "#0f0f13";
const ACCENT = "#8b7bff";

// Where the Off Beat site lives. EXPO_PUBLIC_SITE_URL wins; otherwise the app
// assumes the site runs on the same laptop as the Expo server, on port 3471,
// so a phone on the same Wi-Fi finds it without any IP typed in.
function siteUrl(): string {
  const fromEnv = process.env.EXPO_PUBLIC_SITE_URL;
  if (fromEnv) return fromEnv;
  const host = Constants.expoConfig?.hostUri?.split(":")[0];
  return host ? `http://${host}:3471` : "http://localhost:3471";
}

const SITE = siteUrl();

export default function App() {
  const web = useRef<WebView<object>>(null);
  const [canGoBack, setCanGoBack] = useState(false);
  const [failed, setFailed] = useState(false);

  // Android back button steps back through the site before leaving the app.
  useEffect(() => {
    const sub = BackHandler.addEventListener("hardwareBackPress", () => {
      if (!canGoBack) return false;
      web.current?.goBack();
      return true;
    });
    return () => sub.remove();
  }, [canGoBack]);

  return (
    <SafeAreaProvider>
      <SafeAreaView style={styles.root} edges={["top", "bottom"]}>
        <StatusBar style="light" />
        {failed ? (
          <View style={styles.error}>
            <Text style={styles.errorTitle}>Can’t reach Off Beat</Text>
            <Text style={styles.errorBody}>
              Check that the phone and the laptop are on the same Wi-Fi and that the site is running at {SITE}.
            </Text>
            <Pressable
              style={styles.retry}
              onPress={() => {
                setFailed(false);
                web.current?.reload();
              }}
            >
              <Text style={styles.retryText}>Try again</Text>
            </Pressable>
          </View>
        ) : (
          <WebView<object>
            ref={web}
            source={{ uri: SITE }}
            style={styles.web}
            onNavigationStateChange={(s) => setCanGoBack(s.canGoBack)}
            onError={() => setFailed(true)}
            onHttpError={(e) => {
              if (e.nativeEvent.statusCode >= 500) setFailed(true);
            }}
            // Clips play inline and muted together, as on the site.
            allowsInlineMediaPlayback
            mediaPlaybackRequiresUserAction={false}
            // Lets the studio's upload zones open the gallery or files.
            allowFileAccess
            setSupportMultipleWindows={false}
            pullToRefreshEnabled
            startInLoadingState
            renderLoading={() => <View style={styles.loading} />}
          />
        )}
      </SafeAreaView>
    </SafeAreaProvider>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: BG },
  web: { flex: 1, backgroundColor: BG },
  loading: { ...StyleSheet.absoluteFill, backgroundColor: BG },
  error: { flex: 1, justifyContent: "center", padding: 28, gap: 14 },
  errorTitle: { color: "#f4f4f7", fontSize: 26, fontWeight: "700" },
  errorBody: { color: "#a3a3b0", fontSize: 16, lineHeight: 23 },
  retry: {
    alignSelf: "flex-start",
    marginTop: 8,
    paddingHorizontal: 22,
    paddingVertical: 13,
    borderRadius: 999,
    backgroundColor: ACCENT,
  },
  retryText: { color: BG, fontSize: 16, fontWeight: "700" },
});
