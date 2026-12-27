// Turns "open the shop then tap Jackets" into short steps for the pilot.
// Words inside quotes stay together, because they may be text to type.
const QUOTED = /"[^"]*"|“[^”]*”|„[^“”]*[“”]/g;
const BREAK = /\s*(?:\n|;|,?\s+(?:and then|then|und dann|danach|dann)\s+)\s*/i;

export function splitSteps(text) {
  const kept = [];
  const masked = text.replace(QUOTED, (part) => `\u0000${kept.push(part) - 1}\u0000`);
  return masked
    .split(BREAK)
    .map((step) => step.replace(/\u0000(\d+)\u0000/g, (_, n) => kept[n]).trim())
    .filter(Boolean);
}
