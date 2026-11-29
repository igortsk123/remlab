// Запись шагов /try (план try-skvoznoy-02, «Запись шагов»): в generation_steps не уходят ключи, заголовки и картинки base64 — вторая линия после
// воркера (`tools/floorplan/try_trace.py:scrub`, те же правила). Ключи параметров с «header/token/key/secret…» выбрасываются целиком.

const RULES: [RegExp, string][] = [
  [/data:[\w/+.-]+;base64,[A-Za-z0-9+/=]{40,}/g, "data:…;base64,<вырезано>"],
  [/\bbearer\s+[A-Za-z0-9._~+/=-]{8,}/gi, "Bearer <вырезано>"],
  [/("?(?:authorization|x-api-key|api[_-]?key|apikey|token|secret|password|cookie)"?\s*[:=]\s*)("[^"]*"|[^\s,}]+)/gi, '$1"<вырезано>"'],
  [/\b(?:sk|pk|rk|vck|sk-ant|sk-or)-[A-Za-z0-9_-]{16,}/g, "<ключ вырезан>"],
  [/\bAIza[0-9A-Za-z_-]{30,}/g, "<ключ вырезан>"],
  [/\bgh[pousr]_[A-Za-z0-9]{30,}/g, "<ключ вырезан>"],
];
const BAD_KEY = /header|authorization|api[_-]?key|secret|cookie|password|^token|token$/i; // max_tokens — число, не ключ

export function scrubText(t: string | null | undefined): string | null {
  if (t == null) return null;
  return RULES.reduce((s, [rx, to]) => s.replace(rx, to), t);
}

export function scrubParams(p: Record<string, unknown> | null | undefined): Record<string, unknown> | null {
  if (!p) return null;
  const out: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(p)) {
    if (BAD_KEY.test(k)) continue;
    out[k] = typeof v === "string" ? scrubText(v) : v && typeof v === "object" && !Array.isArray(v) ? scrubParams(v as Record<string, unknown>) : v;
  }
  return out;
}
