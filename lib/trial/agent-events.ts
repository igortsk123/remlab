// Z177 · зона Г: события зоны З (`lib/usage/emit.ts: usageEvent(name, fields, tx?)`, контракт З § 6.2). Файла З в этой ветке пока нет, поэтому Г зовёт
// «приёмник» — по умолчанию пустой; З (или директор при слиянии) подключает его одной строкой: `setAgentEventSink(usageEvent)`. Событие не должно ронять ручку:
// ошибка приёмника глотается. Сюда не попадает ничего, что уже записано в таблицах (стадии, подтверждение, правки — З выводит их сам).

export type AgentEventName = "agent.open_editor" | "tour.published";
export type AgentEventFields = { partnerId?: string | null; staffId?: number | null; jobId?: string; channel?: string | null; detail?: Record<string, unknown> };
export type AgentEventSink = (name: AgentEventName, fields: AgentEventFields) => unknown;

let sink: AgentEventSink | null = null;

export function setAgentEventSink(next: AgentEventSink | null): void {
  sink = next;
}

export async function emitAgentEvent(name: AgentEventName, fields: AgentEventFields): Promise<void> {
  if (!sink) return;
  try {
    await sink(name, fields);
  } catch {
    // событие — не повод отказать агенту
  }
}
