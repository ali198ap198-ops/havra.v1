// Tells the technician that a scan was taken, without looking at the
// screen: a short high beep and a short buzz when the code was found, a
// low double beep and a longer buzz when it was not.

import { browserStorage, readFlag } from "./storage.ts";

// Whether this device makes the sound and buzzes (Inställningar).
export const SCAN_SOUND_KEY = "faltkoll.scan.sound";
export const SCAN_VIBRATION_KEY = "faltkoll.scan.vibration";

let audio: AudioContext | null = null;

function beep(context: AudioContext, frequency: number, start: number, length: number) {
  const oscillator = context.createOscillator();
  const gain = context.createGain();
  oscillator.frequency.value = frequency;
  gain.gain.setValueAtTime(0.15, context.currentTime + start);
  gain.gain.exponentialRampToValueAtTime(0.0001, context.currentTime + start + length);
  oscillator.connect(gain).connect(context.destination);
  oscillator.start(context.currentTime + start);
  oscillator.stop(context.currentTime + start + length);
}

export function scanFeedback(found: boolean): void {
  if (readFlag(browserStorage(), SCAN_VIBRATION_KEY, true)) navigator.vibrate?.(found ? 60 : [90, 60, 90]);
  if (!readFlag(browserStorage(), SCAN_SOUND_KEY, true)) return;
  const Context = window.AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
  if (!Context) return;
  try {
    audio ??= new Context();
    if (audio.state === "suspended") void audio.resume();
    if (found) {
      beep(audio, 1760, 0, 0.09);
    } else {
      beep(audio, 330, 0, 0.12);
      beep(audio, 330, 0.18, 0.12);
    }
  } catch {
    // Sound is a help, not a requirement: a browser without it stays silent.
  }
}
