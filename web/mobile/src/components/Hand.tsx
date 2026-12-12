import { StyleSheet, Text, View, type ViewStyle } from "react-native";
import Svg, { Path } from "react-native-svg";
import { font, useTheme } from "../theme";

// A step number with a pen circle round it, open where the pen lifted.
// Each number turns the circle a little, so no two look stamped.
// When the step is done the circle fills in, so progress shows at a glance.
export function StepMark({ n, size = 44, done = false }: { n: number; size?: number; done?: boolean }) {
  const { t } = useTheme();
  return (
    <View
      style={{
        width: size,
        height: size,
        alignItems: "center",
        justifyContent: "center",
        borderRadius: size / 2,
        backgroundColor: done ? t.accentSoft : "transparent",
      }}
    >
      <Svg
        width={size}
        height={size}
        viewBox="0 0 48 48"
        style={[StyleSheet.absoluteFill, { transform: [{ rotate: `${n * 110}deg` }] }]}
      >
        <Path
          d="M25 4c11 .5 19 8.6 18.6 19.8C43 35 34.5 43.4 23.4 43 12 42.6 4.4 34 5 23 5.6 12.4 13.7 4.6 26.5 5.8c3 .3 5.6 1 7.6 2.1"
          fill="none"
          stroke={t.accent}
          strokeWidth={2.4}
          strokeLinecap="round"
        />
      </Svg>
      <Text style={{ fontFamily: font.hand, fontSize: size * 0.6, color: t.accentText, lineHeight: size * 0.7 }}>
        {n}
      </Text>
    </View>
  );
}

// A handwritten note with a drawn arrow, as if scribbled on a print-out.
export function HandNote({
  children,
  tilt = -4,
  arrow = "down-right",
  style,
}: {
  children: string;
  tilt?: number;
  arrow?: "down-right" | "down-left";
  style?: ViewStyle;
}) {
  const { t } = useTheme();
  return (
    <View
      style={[{ flexDirection: "row", alignItems: "flex-start", transform: [{ rotate: `${tilt}deg` }] }, style]}
      accessible={false}
      importantForAccessibility="no-hide-descendants"
    >
      <Text style={{ fontFamily: font.hand, fontSize: 21, color: t.accent2Text }}>{children}</Text>
      <Svg
        width={40}
        height={30}
        viewBox="0 0 40 34"
        style={{ marginTop: 8, transform: [{ scaleX: arrow === "down-left" ? -1 : 1 }] }}
      >
        <Path d="M4 4c12 1 22 8 26 22" fill="none" stroke={t.accent2Text} strokeWidth={2.2} strokeLinecap="round" />
        <Path d="M23 21l7 7 5-9" fill="none" stroke={t.accent2Text} strokeWidth={2.2} strokeLinecap="round" strokeLinejoin="round" />
      </Svg>
    </View>
  );
}

// Uneven corners, like a shape cut by hand rather than a stamped card.
export const handCorners = {
  borderTopLeftRadius: 30,
  borderTopRightRadius: 22,
  borderBottomRightRadius: 34,
  borderBottomLeftRadius: 20,
};
