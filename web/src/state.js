export const PROVIDERS = {
  mock: { label: "MOCK / OFFLINE", adapter: "openai", baseUrl: "mock://stabilitygrid", model: "stabilitygrid-mock", apiKey: "mock" },
  openai: { label: "OPENAI / BYOK", adapter: "openai", baseUrl: "https://api.openai.com/v1", model: "gpt-4.1-mini", apiKey: "" },
  anthropic: { label: "ANTHROPIC / BYOK", adapter: "anthropic", baseUrl: "https://api.anthropic.com/v1", model: "claude-sonnet-4-5", apiKey: "" },
  openrouter: { label: "OPENROUTER / BYOK", adapter: "openai", baseUrl: "https://openrouter.ai/api/v1", model: "openai/gpt-4.1-mini", apiKey: "" },
  deepseek: { label: "DEEPSEEK / BYOK", adapter: "openai", baseUrl: "https://api.deepseek.com", model: "deepseek-chat", apiKey: "" },
  gemini: { label: "GEMINI / BYOK", adapter: "gemini", baseUrl: "https://generativelanguage.googleapis.com/v1beta", model: "gemini-2.5-flash", apiKey: "" },
  custom: { label: "CUSTOM / BYOK", adapter: "openai", baseUrl: "https://", model: "", apiKey: "" },
};

export const state = {
  fixtures: [],
  source: { id: "", name: "", institutionsCsv: "", exposuresCsv: "", scenario: null },
  taskId: "",
  analysis: null,
  runController: null,
  runTimer: null,
  providerName: "mock",
  provider: { ...PROVIDERS.mock },
  aiJobId: "",
  aiPollTimer: null,
  aiPreviewFingerprint: "",
};

export function percent(value, digits = 1) {
  const number = Number(value);
  return Number.isFinite(number) ? `${(number * 100).toFixed(digits)}%` : "—";
}

export function number(value, digits = 1) {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed.toLocaleString(undefined, { maximumFractionDigits: digits, minimumFractionDigits: digits }) : "—";
}

export function compact(value) {
  const parsed = Number(value);
  if (!Number.isFinite(parsed)) return "—";
  const abs = Math.abs(parsed);
  if (abs >= 1e9) return `${(parsed / 1e9).toFixed(1)}B`;
  if (abs >= 1e6) return `${(parsed / 1e6).toFixed(1)}M`;
  if (abs >= 1e3) return `${(parsed / 1e3).toFixed(1)}K`;
  return parsed.toFixed(abs < 10 ? 2 : 1);
}
