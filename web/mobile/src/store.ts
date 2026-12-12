import { File, Paths } from "expo-file-system";

// A tiny JSON file in the app's documents folder: the chosen theme and the
// last artist name, so the home screen can greet a returning artist.
interface Saved {
  theme?: "light" | "dark";
  artist?: string;
}

const file = () => new File(Paths.document, "offbeat.json");

export function load(): Saved {
  try {
    const f = file();
    return f.exists ? (JSON.parse(f.textSync()) as Saved) : {};
  } catch {
    return {};
  }
}

export function save(patch: Saved) {
  try {
    const f = file();
    const next = { ...load(), ...patch };
    if (!f.exists) f.create();
    f.write(JSON.stringify(next));
  } catch {
    // Storage failing only loses the greeting and the theme choice.
  }
}
