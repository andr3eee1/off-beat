import * as Haptics from "expo-haptics";

// Haptics confirm what a tap did. If the phone or Expo Go can't do them,
// the app carries on silently.
export const tap = () => Haptics.selectionAsync().catch(() => {});
export const press = () => Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Medium).catch(() => {});
export const success = () =>
  Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success).catch(() => {});
export const fail = () =>
  Haptics.notificationAsync(Haptics.NotificationFeedbackType.Error).catch(() => {});
