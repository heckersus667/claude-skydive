// The pretend hub for the demo inside the iPhone app. It does the same as phone/demo, but within the page,
// because an iPhone app cannot run Python. The app adds it before the page starts, and only in the demo.
(() => {
  const pace = window.skydivePace ?? 1;     // tests go faster
  const KINDS = { browser: "Cloud browser", iphone: "iPhone", desktop: "PC or Mac" };
  const FIRST = { browser: "browser-start", desktop: "desktop-home", iphone: "iphone-home" };
  const LETTERS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789";
  const STEP = 900, PAIR = 6000;
  const load = window.fetch.bind(window);
  const now = () => Date.now() / 1000;
  const wait = (ms) => new Promise((done) => setTimeout(done, ms * pace));
  const id = () => [...crypto.getRandomValues(new Uint8Array(4))].map((b) => b.toString(16).padStart(2, "0")).join("");

  class Refused extends Error {
    constructor(status, message) { super(message); this.status = status; }
  }

  let scenes;
  let mode = "ask", stopped = false, claude = { connected: false, last_seen: null };
  let run = 0;                              // goes up with every stop, so running work notices
  let told = false;                         // the story runs once
  let events = [];
  const screens = new Map(), approvals = new Map(), answers = new Map(), pages = new Set(), pictures = new Map();
  let waiting = [];
  const changed = () => new Promise((done) => waiting.push(done));
  const wake = () => { const list = waiting; waiting = []; list.forEach((done) => done()); };

  const ready = load("/demo/scenes.json").then((answer) => answer.json()).then((data) => {
    scenes = data;
    addScreen("browser", "Cloud browser", "browser");
    addScreen("desktop", "Office PC", "desktop");
  });

  // ---- what the pages hear ----
  const tell = (message) => { for (const page of pages) page.hear(JSON.stringify(message)); };
  const pushState = () => tell({ type: "state", state: state() });
  const state = () => ({
    version: "demo-1", mode, stopped,
    screens: [...screens.values()].map(({ scene, shots, ...s }) => ({ ...s, stopped: stopped || s.stopped })),
    pilot: { name: "Demo pilot (fake)", ready: true }, claude: { ...claude }, approvals: [...approvals.values()],
  });
  function note(screen, who, text) {
    const event = { id: id(), ts: now(), screen, who, text };
    events = [...events.slice(-49), event];
    tell({ type: "event", event });
  }
  async function show(screen) {
    const s = screens.get(screen);
    if (!s?.online) return;
    const scene = scenes[s.scene];
    const head = new TextEncoder().encode(JSON.stringify({ screen, frame_id: `${s.scene}-${s.shots}`, w: scene.w, h: scene.h, mime: "image/jpeg" }));
    if (!pictures.has(scene.file)) pictures.set(scene.file, load(`/demo/${scene.file}`).then((answer) => answer.arrayBuffer()));
    const picture = new Uint8Array(await pictures.get(scene.file));
    const frame = new Uint8Array(4 + head.length + picture.length);
    new DataView(frame.buffer).setUint32(0, head.length);
    frame.set(head, 4);
    frame.set(picture, 4 + head.length);
    for (const page of pages) if (page.watching === screen) page.hear(frame.buffer);
  }

  // ---- small changes ----
  function addScreen(kind, name, screen = `${kind}-${id()}`) {
    const { w, h } = scenes[FIRST[kind]];
    screens.set(screen, { id: screen, name, kind, online: true, width: w, height: h, busy: false, stopped: false, scene: FIRST[kind], shots: 0 });
    pushState();
    return screen;
  }
  function find(screen) {
    if (!screens.has(screen)) throw new Refused(404, "This screen does not exist.");
    return screens.get(screen);
  }
  function usable(screen) {
    const s = find(screen);
    if (stopped || s.stopped) throw new Refused(409, "Stopped. Tap Resume first.");
    return s;
  }
  function pair({ kind, name }) {
    if (!["desktop", "iphone"].includes(kind)) throw new Refused(400, "kind must be desktop or iphone");
    const code = [...crypto.getRandomValues(new Uint8Array(8))].map((b) => LETTERS[b % LETTERS.length]).join("");
    wait(PAIR).then(() => { addScreen(kind, name || KINDS[kind]); note(null, "hub", `${name || KINDS[kind]} is paired`); });
    return { code, expires_in: 600, command: `python -m skydive.host --hub https://demo.example --pair ${code} --screen ${kind}` };
  }
  function stop(screen) {
    if (screen) find(screen).stopped = true; else stopped = true;
    run += 1;
    for (const s of screens.values()) if (!screen || s.id === screen) s.busy = false;
    for (const [key, a] of approvals) if (!screen || a.screen === screen) approvals.delete(key);
    wake();
    note(screen ?? null, "you", screen ? "Stop" : "Stop everything");
    pushState();
  }
  function resume(screen) {
    if (screen) find(screen).stopped = false;
    else { stopped = false; for (const s of screens.values()) s.stopped = false; }
    note(screen ?? null, "you", "Go on");
    pushState();
  }

  // ---- acting ----
  function go(s, scene) {
    s.scene = scene ?? s.scene;
    s.shots += 1;
    show(s.id);
  }
  function act({ screen, action }) {
    const s = usable(screen);
    const { action: kind, x, y, text } = action;
    if (["tap", "double_tap", "long_press", "right_click"].includes(kind)) {
      const spot = scenes[s.scene].spots.find(({ box: [x1, y1, x2, y2] }) => x1 <= x && x <= x2 && y1 <= y && y <= y2);
      note(screen, "you", spot ? `Tap "${spot.label}"` : `Tap at ${x}, ${y}`);
      go(s, spot?.go);
    } else if (kind === "type") note(screen, "you", `Type ${text.length} characters`);
    else if (kind === "key") note(screen, "you", `Press ${text}`);
    else if (kind === "scroll") note(screen, "you", `Scroll ${(action.dy ?? 0) > 0 ? "down" : "up"}`);
    else if (kind === "drag") note(screen, "you", `Drag from ${x}, ${y} to ${action.x2}, ${action.y2}`);
    else if (kind === "open") { note(screen, "you", `Open ${text}`); go(s, FIRST[s.kind]); }
    else throw new Refused(400, "unknown action");
  }
  async function fly(screen, steps, who = "you") {
    const s = usable(screen);
    if (s.busy) throw new Refused(409, "The pilot is still working on this screen.");
    s.busy = true;
    const mine = run, did = [];
    note(screen, who, `Asked the pilot for ${steps.length} step${steps.length > 1 ? "s" : ""}`);
    pushState();
    try {
      for (const [number, step] of steps.entries()) {
        const rest = { did, steps_left: steps.slice(number) };
        await Promise.race([wait(STEP), stopOf(mine)]);
        if (run !== mine) return { status: "stopped", ...rest };
        const words = step.toLowerCase();
        const fit = (spot) => Math.max(0, ...spot.words.filter((w) => words.includes(w)).map((w) => w.length));
        const spot = scenes[s.scene].spots.filter(fit).sort((a, b) => fit(b) - fit(a))[0];
        if (!spot) {
          note(screen, "pilot", "Asks Claude for help");
          return { status: "need_claude", question: `I cannot find: ${step}`, ...rest };
        }
        if (spot.ask && !(await approved(s, spot, mine))) {
          return run !== mine ? { status: "stopped", ...rest } : { status: "need_claude", question: "The owner said no.", ...rest };
        }
        note(screen, "pilot", `Tap "${spot.label}"`);
        did.push(spot.label);
        go(s, spot.go);
      }
      return { status: "done", did, steps_left: [] };
    } finally {
      if (run === mine) s.busy = false;
      pushState();
    }
  }
  async function stopOf(mine) { while (run === mine) await changed(); }
  async function approved(s, spot, mine) {
    const [x1, y1, x2, y2] = spot.box;
    const approval = { id: id(), screen: s.id, text: spot.ask, ts: now(), action: { action: "tap", x: (x1 + x2) >> 1, y: (y1 + y2) >> 1 } };
    approvals.set(approval.id, approval);
    note(s.id, "hub", `Asks you: ${spot.ask}`);
    tell({ type: "approval", approval });
    pushState();
    while (run === mine && !answers.has(approval.id)) await changed();
    const yes = answers.get(approval.id) === true;
    answers.delete(approval.id);
    return yes && run === mine;
  }
  function answer(key, allow) {
    if (!approvals.has(key)) throw new Refused(409, "This question is no longer open.");
    const { screen } = approvals.get(key);
    approvals.delete(key);
    answers.set(key, allow);
    wake();
    note(screen, "you", allow ? "Said yes" : "Said no");
    pushState();
    return { ok: true, state: allow ? "allowed" : "denied", done: allow, note: "" };
  }

  // ---- a short story, so the first look is not empty ----
  async function story() {
    if (told) return;
    told = true;
    await wait(4000);
    claude = { connected: true, last_seen: now() };
    note("browser", "claude", "Looked");
    await wait(1500);
    await fly("browser", ["open the shop", "buy the jacket"], "claude").catch(() => {});
  }

  // ---- the same addresses as the hub ----
  async function route(method, path, body) {
    await ready;
    const [what, key] = path.split("/").slice(2).map(decodeURIComponent);
    switch (`${method} ${what}`) {
      case "GET state": return state();
      case "GET connector": return { url: "https://demo.example/mcp" };
      case "POST login": break;
      case "POST logout": window.webkit?.messageHandlers?.skydive?.postMessage("leave"); break;
      case "POST settings":
        if (!["ask", "auto"].includes(body.mode)) throw new Refused(400, "mode must be ask or auto");
        mode = body.mode;
        note(null, "you", mode === "ask" ? "Mode: ask first" : "Mode: automatic. Buying, paying, signing in and secrets still ask.");
        pushState();
        break;
      case "POST stop": stop(body.screen); break;
      case "POST resume": resume(body.screen); break;
      case "POST approvals": return answer(key, body.allow === true);
      case "POST screens": {
        if (body.kind !== "browser") throw new Refused(400, "Only a browser can be added here.");
        const made = addScreen("browser", body.name);
        note(made, "you", `Added ${body.name}`);
        return { id: made };
      }
      case "DELETE screens": {
        const { name } = find(key);
        screens.delete(key);
        note(null, "you", `Removed ${name}`);
        pushState();
        break;
      }
      case "POST pair": return pair(body);
      case "POST claude":
        claude = { ...claude, connected: false };
        note(null, "you", "Took Claude's access away");
        pushState();
        break;
      case "POST act": act(body); break;
      case "POST fly": return fly(body.screen, body.steps.map(String));
      default: throw new Refused(404, "Unknown address.");
    }
    return { ok: true };
  }

  window.fetch = async (path, options = {}) => {
    if (typeof path !== "string" || !path.startsWith("/api/")) return load(path, options);
    const reply = (data, status = 200) => new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } });
    try {
      return reply(await route(options.method ?? "GET", path, JSON.parse(options.body ?? "{}")));
    } catch (error) {
      return reply({ error: error instanceof Refused ? error.message : "That request is not valid." }, error.status ?? 400);
    }
  };

  window.WebSocket = class DemoLine {
    static CONNECTING = 0; static OPEN = 1; static CLOSING = 2; static CLOSED = 3;
    readyState = 0; watching = null; onopen = null; onmessage = null; onclose = null;
    constructor() {
      ready.then(() => {
        if (this.readyState !== 0) return;
        this.readyState = 1;
        this.onopen?.({});
        this.hear(JSON.stringify({ type: "state", state: state() }));
        for (const event of events) this.hear(JSON.stringify({ type: "event", event }));
        pages.add(this);
      });
    }
    hear(data) { queueMicrotask(() => { if (this.readyState === 1) this.onmessage?.({ data }); }); }
    send(text) {
      const message = JSON.parse(text);
      if (message.type !== "watch") return;
      this.watching = message.screen;
      pages.add(this);
      show(message.screen);
      story();
    }
    close() { this.readyState = 3; pages.delete(this); }
  };
})();
