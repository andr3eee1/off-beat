import { useState } from "react";
import { KeyboardAvoidingView, Linking, Platform, ScrollView, StyleSheet, Text, TextInput, View } from "react-native";
import { type Account, ApiError, SITE_URL, login } from "../api";
import Button from "../components/Button";
import TopBar from "../components/TopBar";
import { fail, success } from "../haptics";
import { font, useTheme } from "../theme";

interface Props {
  onLoggedIn: (a: Account) => void;
  // Why the screen is showing, when it isn't the first visit (a login that ran out).
  notice?: string | null;
}

// Making clips needs an account (contracts/api.md, POST /jobs), so a logged-out
// artist lands here first. New accounts are made on the website.
export default function Login({ onLoggedIn, notice }: Props) {
  const { t } = useTheme();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [focused, setFocused] = useState<string | null>(null);

  async function submit() {
    if (!email.trim() || !password || busy) return;
    setBusy(true);
    setError(null);
    try {
      const a = await login(email.trim(), password);
      success();
      onLoggedIn(a);
    } catch (e) {
      fail();
      setError(e instanceof ApiError ? e.message : "Couldn't reach Off Beat. Check the connection and try again.");
    } finally {
      setBusy(false);
    }
  }

  const input = (focusKey: string) => [
    styles.input,
    { color: t.text, backgroundColor: t.surface, borderColor: focused === focusKey ? t.accent : t.line },
  ];
  return (
    <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === "ios" ? "padding" : undefined}>
      <TopBar />
      <ScrollView contentContainerStyle={styles.scroll} keyboardShouldPersistTaps="handled">
        <Text style={[styles.title, { color: t.text }]} accessibilityRole="header">
          Log in to make clips
        </Text>
        <Text style={[styles.lead, { color: t.muted }]}>
          Your clips are saved to your account, the same one as on the website.
        </Text>
        {notice ? (
          <Text style={[styles.notice, { color: t.accentText, backgroundColor: t.accentSoft }]} accessibilityRole="alert">
            {notice}
          </Text>
        ) : null}

        <View style={styles.form}>
          <Text style={[styles.label, { color: t.muted }]}>Email</Text>
          <TextInput
            value={email}
            onChangeText={setEmail}
            accessibilityLabel="Email"
            autoCapitalize="none"
            autoComplete="email"
            autoCorrect={false}
            keyboardType="email-address"
            textContentType="username"
            returnKeyType="next"
            onFocus={() => setFocused("email")}
            onBlur={() => setFocused(null)}
            style={input("email")}
          />
          <Text style={[styles.label, { color: t.muted }]}>Password</Text>
          <TextInput
            value={password}
            onChangeText={setPassword}
            accessibilityLabel="Password"
            secureTextEntry
            autoComplete="current-password"
            textContentType="password"
            returnKeyType="go"
            onSubmitEditing={submit}
            onFocus={() => setFocused("password")}
            onBlur={() => setFocused(null)}
            style={input("password")}
          />
          {error && (
            <Text style={[styles.error, { color: t.danger }]} accessibilityRole="alert">
              {error}
            </Text>
          )}
          <Button
            label={busy ? "Logging in…" : "Log in"}
            kind="primary"
            big
            disabled={busy || !email.trim() || !password}
            onPress={submit}
            style={{ marginTop: 18 }}
          />
          <Button
            label="Create an account on the website"
            onPress={() => Linking.openURL(`${SITE_URL}/register`).catch(() => {})}
            style={{ marginTop: 10 }}
          />
        </View>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}

const styles = StyleSheet.create({
  scroll: { paddingHorizontal: 20, paddingTop: 18, paddingBottom: 32 },
  title: { fontFamily: font.display, fontSize: 30, lineHeight: 33, letterSpacing: -0.9 },
  lead: { fontFamily: font.body, fontSize: 15, lineHeight: 21, marginTop: 8 },
  notice: { fontFamily: font.bodyMedium, fontSize: 14, lineHeight: 20, marginTop: 14, padding: 12, borderRadius: 14 },
  form: { marginTop: 22 },
  label: { fontFamily: font.bodyMedium, fontSize: 14, marginBottom: 6, marginTop: 12 },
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
});
