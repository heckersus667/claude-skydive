// Keeps only the newest picture of each screen, ready to draw.
export const frames = new Map();   // screen id -> {id, w, h, ts, image}
const waiting = new Map();
const listeners = new Set();

export const onFrame = (listener) => listeners.add(listener);

export async function newFrame(header, blob) {
  const busy = waiting.has(header.screen);
  waiting.set(header.screen, { header, blob });   // a newer picture replaces one not decoded yet
  if (busy) return;
  while (waiting.get(header.screen)?.blob) {
    const next = waiting.get(header.screen);
    waiting.set(header.screen, {});
    try {
      const image = await createImageBitmap(next.blob);
      frames.get(header.screen)?.image.close();
      frames.set(header.screen, { id: next.header.frame_id, w: next.header.w, h: next.header.h, ts: Date.now() / 1000, image });
      for (const listener of listeners) listener(header.screen);
    } catch { /* a broken picture is skipped, the next one follows */ }
  }
  waiting.delete(header.screen);
}

export function forgetFrames() {
  for (const frame of frames.values()) frame.image.close();
  frames.clear();
}
