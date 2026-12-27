// One small shared state. Parts of the app listen for changes.
const listeners = new Set();

export const store = {
  link: "connecting",  // connecting | up | down
  hub: null,           // last answer of /api/state
  events: [],          // newest first
  approvals: [],       // waiting for the owner
  saidNo: 0,           // when the owner last denied something here
  tab: "fly",
  screen: null,        // id of the screen shown on the Fly tab
};

export function update(patch) {
  Object.assign(store, patch);
  for (const listener of listeners) listener(store, patch);
}

export function onChange(listener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export const screens = () => store.hub?.screens ?? [];
export const screenById = (id) => screens().find((s) => s.id === id);
export const currentScreen = () => screenById(store.screen);
export const isDemo = () => /^demo/i.test(store.hub?.version ?? "");

// The phone may refuse storage (private tabs). The app works without it.
export function remember(key, value) {
  try {
    if (value === null) localStorage.removeItem(`skydive.${key}`);
    else localStorage.setItem(`skydive.${key}`, JSON.stringify(value));
  } catch { /* not important */ }
}

export function recall(key, fallback = null) {
  try {
    const raw = localStorage.getItem(`skydive.${key}`);
    return raw === null ? fallback : JSON.parse(raw);
  } catch {
    return fallback;
  }
}
