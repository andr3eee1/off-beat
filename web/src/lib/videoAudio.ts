// A music video dropped where the track goes: take its sound out in the
// browser and hand the API a plain WAV, so nothing behind the API changes.

const VIDEO = /\.(mp4|mov)$/i;

export function isVideo(file: File): boolean {
  return file.type.startsWith("video/") || VIDEO.test(file.name);
}

export class NoSoundError extends Error {
  constructor(name: string) {
    super(`"${name}" has no sound we can use. Pick a video with audio, or the MP3 or WAV of the song.`);
    this.name = "NoSoundError";
  }
}

// Decodes the video's audio track (the AAC in an MP4 or MOV) and encodes it
// as 16-bit PCM WAV at its own sample rate, stereo or mono like the source.
export async function videoToWav(file: File): Promise<File> {
  const Ctx = window.AudioContext ?? (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
  const ctx = new Ctx();
  let decoded: AudioBuffer;
  try {
    decoded = await ctx.decodeAudioData(await file.arrayBuffer());
  } catch {
    throw new NoSoundError(file.name);
  } finally {
    void ctx.close();
  }
  if (decoded.length === 0 || silent(decoded)) throw new NoSoundError(file.name);
  const base = file.name.replace(/\.[^.]+$/, "");
  return new File([encodeWav(decoded)], `${base}.wav`, { type: "audio/wav" });
}

// A video with an empty audio track decodes to all zeros.
function silent(buf: AudioBuffer): boolean {
  for (let c = 0; c < buf.numberOfChannels; c++) {
    const data = buf.getChannelData(c);
    for (let i = 0; i < data.length; i += 97) if (data[i] !== 0) return false;
  }
  return true;
}

function encodeWav(buf: AudioBuffer): ArrayBuffer {
  const channels = Math.min(2, buf.numberOfChannels);
  const frames = buf.length;
  const bytes = frames * channels * 2;
  const out = new ArrayBuffer(44 + bytes);
  const v = new DataView(out);
  const text = (at: number, s: string) => {
    for (let i = 0; i < s.length; i++) v.setUint8(at + i, s.charCodeAt(i));
  };
  text(0, "RIFF");
  v.setUint32(4, 36 + bytes, true);
  text(8, "WAVE");
  text(12, "fmt ");
  v.setUint32(16, 16, true); // fmt chunk size
  v.setUint16(20, 1, true); // PCM
  v.setUint16(22, channels, true);
  v.setUint32(24, buf.sampleRate, true);
  v.setUint32(28, buf.sampleRate * channels * 2, true); // bytes per second
  v.setUint16(32, channels * 2, true); // bytes per frame
  v.setUint16(34, 16, true); // bits per sample
  text(36, "data");
  v.setUint32(40, bytes, true);

  const data = Array.from({ length: channels }, (_, c) => buf.getChannelData(c));
  let at = 44;
  for (let i = 0; i < frames; i++) {
    for (let c = 0; c < channels; c++) {
      const s = Math.max(-1, Math.min(1, data[c][i]));
      v.setInt16(at, s < 0 ? s * 0x8000 : s * 0x7fff, true);
      at += 2;
    }
  }
  return out;
}
