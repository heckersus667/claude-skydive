// Calls to the hub. The session lives in an HttpOnly cookie, so no token is handled here.
export class HubError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;   // 0 = the hub did not answer
  }
}

let onLoggedOut = () => {};
export const setLoggedOutHandler = (handler) => { onLoggedOut = handler; };

export async function call(method, path, body, timeout = 10000) {
  let response;
  try {
    response = await fetch(path, {
      method,
      credentials: "same-origin",
      cache: "no-store",
      headers: body === undefined ? {} : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: AbortSignal.timeout(timeout),
    });
  } catch {
    throw new HubError(0, "");
  }
  const data = await response.json().catch(() => ({}));
  if (response.status === 401 && path !== "/api/login") onLoggedOut();
  if (!response.ok) throw new HubError(response.status, errorText(data));
  return data;
}

function errorText(data) {
  const text = data?.error ?? data?.detail ?? data?.message;
  return typeof text === "string" ? text : "";
}

const id = encodeURIComponent;

export const api = {
  state: () => call("GET", "/api/state"),
  login: (password) => call("POST", "/api/login", { password }),
  logout: () => call("POST", "/api/logout", {}),
  setMode: (mode) => call("POST", "/api/settings", { mode }),
  stop: (screen) => call("POST", "/api/stop", screen ? { screen } : {}, 4000),
  resume: (screen) => call("POST", "/api/resume", screen ? { screen } : {}),
  answer: (approval, allow) => call("POST", `/api/approvals/${id(approval)}`, { allow }, 60000),   // the hub does the step before it answers
  addBrowser: (name, url) => call("POST", "/api/screens", { kind: "browser", name, ...(url ? { url } : {}) }, 60000),
  removeScreen: (screen) => call("DELETE", `/api/screens/${id(screen)}`),
  pair: (kind, name) => call("POST", "/api/pair", { kind, name }),
  act: (screen, action) => call("POST", "/api/act", { screen, action }, 30000),
  fly: (screen, steps) => call("POST", "/api/fly", { screen, steps }, 600000),
  connector: () => call("GET", "/api/connector"),
  cutOffClaude: () => call("POST", "/api/claude/disconnect", {}),
};
