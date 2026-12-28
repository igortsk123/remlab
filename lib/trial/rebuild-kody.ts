// Стабильные коды причины сбоя пересборки для страницы (Z177 Д, `kontrakt-d.md` § 2): Ж/Г показывают текст по ЭТОМУ коду, а не по внутреннему
// `error_code` воркера. Новый внутренний код без строки здесь получает `pipeline_error` — словарь меняется только вместе с текстами страницы.

export const REBUILD_ERR = ["timeout", "pipeline_error", "no_match", "stale", "lost", "stopped"] as const;
export type RebuildErr = (typeof REBUILD_ERR)[number];

const MAP: Record<string, RebuildErr> = {
  timeout: "timeout", waiting_capacity: "timeout", pozzhe: "timeout",
  no_match: "no_match", edits_conflict: "no_match",
  stale: "stale",
  lease_lost: "lost", lost: "lost",
  stopped: "stopped",
};

/** Внутренний код (`trial_rebuilds.error_code`) → код для страницы. */
export const rebuildErr = (code: string | null | undefined): RebuildErr => MAP[code ?? ""] ?? "pipeline_error";
