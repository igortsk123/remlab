// События пересборки (Z177 Д, `kontrakt-d.md` § 10, решение № 9): имена `rebuild.started|done|failed`, поля `jobId, rebuildId, version, cause, affectedRooms, durationMs, code`.
// Запись — только через `usageEvent(name, fields, tx?)` из `lib/usage` (a5). Пока `lib/usage` не влита — одна строка JSON в журнал службы (`console.info`);
// когда влита, заменить тело `rebuildEvent` на вызов `usageEvent` — вызывающие места не меняются. Сбой записи работу не ломает.

export type RebuildEventFields = {
  jobId?: string; rebuildId?: string; version?: number; cause?: string; affectedRooms?: string[]; durationMs?: number; code?: string; kind?: string; attempt?: number;
};

export function rebuildEvent(name: "rebuild.started" | "rebuild.done" | "rebuild.failed", fields: RebuildEventFields): void {
  try {
    console.info(JSON.stringify({ event: name, ...fields }));
  } catch {
    /* журнал не должен ронять пересборку */
  }
}
