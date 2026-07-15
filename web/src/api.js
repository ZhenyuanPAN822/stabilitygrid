export class ApiError extends Error {
  constructor(message, type = "request", status = 0, details = null) {
    super(message);
    this.name = "ApiError";
    this.type = type;
    this.status = status;
    this.details = details;
  }
}

let csrfToken = "";
let csrfPromise = null;

async function ensureCsrf() {
  if (csrfToken) return csrfToken;
  if (!csrfPromise) {
    csrfPromise = fetch("/api/session", { cache: "no-store" })
      .then(async (response) => {
        const payload = await response.json();
        if (!response.ok || !payload?.csrfToken) throw new ApiError("Could not establish the local CSRF session.", "csrf", response.status);
        csrfToken = payload.csrfToken;
        return csrfToken;
      })
      .finally(() => { csrfPromise = null; });
  }
  return csrfPromise;
}

export async function request(path, options = {}) {
  const init = { ...options, headers: { ...(options.headers || {}) } };
  const method = String(init.method || "GET").toUpperCase();
  if (!["GET", "HEAD", "OPTIONS"].includes(method)) {
    init.headers["X-StabilityGrid-CSRF"] = await ensureCsrf();
  }
  if (init.body && typeof init.body !== "string") {
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(init.body);
  }
  const response = await fetch(path, init);
  let payload;
  try {
    payload = await response.json();
  } catch {
    throw new ApiError(`Server returned ${response.status} without JSON.`, "bad_response", response.status);
  }
  const hasError = payload?.error && typeof payload.error === "object" && Object.keys(payload.error).length > 0;
  if (!response.ok || hasError) {
    const error = payload?.error || {};
    throw new ApiError(error.message || `Request failed (${response.status}).`, error.type || "request", response.status, error.details || error.providerMessage);
  }
  return payload;
}

export const api = {
  health: () => request("/api/health"),
  fixtures: () => request("/api/fixtures"),
  fixture: (id) => request(`/api/fixtures/${encodeURIComponent(id)}`),
  createTask: (name) => request("/api/tasks", { method: "POST", body: { name } }),
  tasks: () => request("/api/tasks"),
  task: (id) => request(`/api/tasks/${encodeURIComponent(id)}`),
  deleteTask: (id) => request(`/api/tasks/${encodeURIComponent(id)}`, { method: "DELETE" }),
  analyze: (payload, signal) => request("/api/analyze", { method: "POST", body: payload, signal }),
  export: (analysis) => request("/api/export", { method: "POST", body: { analysis } }),
  testProvider: (provider) => request("/api/provider/test", { method: "POST", body: { provider } }),
  aiPreview: (payload) => request("/api/ai/preview", { method: "POST", body: payload }),
  createAiJob: (payload) => request("/api/ai/jobs", { method: "POST", body: payload }),
  aiJob: (id) => request(`/api/ai/jobs/${encodeURIComponent(id)}`),
  cancelAiJob: (id) => request(`/api/ai/jobs/${encodeURIComponent(id)}`, { method: "DELETE" }),
};
