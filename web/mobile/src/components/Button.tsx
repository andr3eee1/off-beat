import { Pressable, StyleSheet, Text, type ViewStyle } from "react-native";
import { press } from "../haptics";
import { font, useTheme } from "../theme";

interface Props {
  label: string;
  onPress: () => void;
  kind?: "primary" | "ghost";
  big?: boolean;
  disabled?: boolean;
  style?: ViewStyle;
  icon?: React.ReactNode;
}

// Pill button. It sinks slightly while pressed and gives a haptic tap, so a
// press always feels answered.
export default function Button({ label, onPress, kind = "ghost", big, disabled, style, icon }: Props) {
  const { t } = useTheme();
  const primary = kind === "primary";
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityState={{ disabled }}
      disabled={disabled}
      onPress={() => {
        press();
        onPress();
      }}
      style={({ pressed }) => [
        styles.base,
        big && styles.big,
        {
          backgroundColor: disabled ? t.surface2 : primary ? t.accent : t.surface,
          borderColor: disabled ? t.line : primary ? t.accent : t.line,
          transform: [{ scale: pressed ? 0.97 : 1 }, { translateY: pressed ? 1 : 0 }],
        },
        style,
      ]}
    >
      {icon}
      <Text
        style={[
          styles.label,
          big && styles.bigLabel,
          { color: disabled ? t.muted : primary ? t.onAccent : t.text },
        ]}
      >
        {label}
      </Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  base: {
    minHeight: 48,
    paddingHorizontal: 20,
    borderRadius: 999,
    borderWidth: 1,
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "center",
    gap: 8,
  },
  big: { minHeight: 58, paddingHorizontal: 28 },
  label: { fontFamily: font.bodyBold, fontSize: 15 },
  bigLabel: { fontSize: 17 },
});
