// Сводка системы в «Админе» (M13, план Астры 987): страница читает ПОСЛЕДНИЙ ГОТОВЫЙ снимок, который пишет фоновый сборщик
// `tools/ops/lk_system_snapshot.py`; сама никуда не ходит. Главное правило плана: пропавшие данные — не «всё хорошо».
// Пустой/чужой снимок, источник без ответа, ответ без «ok» и устаревшая проверка показываются как есть, с временем ПОСЛЕДНЕЙ УСПЕШНОЙ проверки.
// Чистые функции, без базы и сети; тест `tests/unit/admin-system-snapshot.test.ts`.
import { fmtDateTime } from "@/lib/admin/dates";

export const SNAPSHOT_VERSION = 1;
export const SOURCES = ["site", "db", "machines", "spend", "backup", "alarms"] as const;
export type SourceId = (typeof SOURCES)[number];

export const SOURCE_LABELS: Record<SourceId, string> = {
  site: "Сайт",
  db: "База",
  machines: "Машины",
  spend: "Расход за сутки и потолок",
  backup: "Последняя проверенная копия",
  alarms: "Тревоги",
};

/** Через сколько минут после последней УСПЕШНОЙ проверки источник считается устаревшим (сборщик ходит раз в 5 минут, расход — раз в час, копия — раз в сутки). */
export const STALE_MINUTES: Record<SourceId, number> = { site: 15, db: 15, machines: 30, spend: 90, backup: 1560, alarms: 30 };
/** Сам снимок старше этого — сборщик не работает, сводке верить нельзя. */
export const SNAPSHOT_STALE_MINUTES = 30;

/** Что пишет сборщик по одному источнику. `uspeh` — время последней успешной проверки, `proverka` — последней попытки. */
export type RawSource = { proverka?: unknown; uspeh?: unknown; ok?: unknown; podpis?: unknown; oshibka?: unknown };
export type RawSnapshot = { v?: unknown; sobrano?: unknown; istochniki?: unknown };

export type State = "ok" | "beda" | "ustarelo" | "ne-chitaetsya" | "net-dannyh" | "net-istochnika";
/** Чем хуже — тем больше. Общий вид сводки — худшее из источников. */
const WEIGHT: Record<State, number> = { ok: 0, "net-dannyh": 1, ustarelo: 2, "ne-chitaetsya": 3, "net-istochnika": 4, beda: 5 };

export type Row = {
  id: SourceId;
  label: string;
  state: State;
  /** Короткая подпись значения от сборщика (только при свежем «ok»/«беде»). */
  podpis: string | null;
  /** Минут с последней успешной проверки; `null` — успешной не было. */
  ageMinutes: number | null;
  /** Готовая строка для экрана: «Последняя успешная проверка: 23 дек, 14:20 (12 мин назад)» либо «Успешной проверки не было». */
  lastOk: string;
};

export type Overview =
  | { kind: "net-snimka"; text: string }
  | { kind: "snimok"; overall: State; quiet: boolean; collected: string; collectedAge: number; collectorStale: boolean; rows: Row[] };

const isObj = (x: unknown): x is Record<string, unknown> => typeof x === "object" && x !== null && !Array.isArray(x);

function minutesBetween(iso: unknown, now: Date): { iso: string; min: number } | null {
  if (typeof iso !== "string") return null;
  const t = Date.parse(iso);
  if (!Number.isFinite(t)) return null;
  // Часы с будущим временем (сдвиг часов сборщика) — возраст 0, а не отрицательный.
  return { iso, min: Math.max(0, Math.floor((now.getTime() - t) / 60_000)) };
}

/** «5 мин», «3 ч», «2 дн». */
export function fmtAge(min: number): string {
  if (min < 1) return "только что";
  if (min < 60) return `${min} мин назад`;
  if (min < 48 * 60) return `${Math.floor(min / 60)} ч назад`;
  return `${Math.floor(min / 1440)} дн назад`;
}

export function classifySource(id: SourceId, raw: unknown, now: Date): Row {
  const base = { id, label: SOURCE_LABELS[id] };
  if (!isObj(raw)) return { ...base, state: "net-istochnika", podpis: null, ageMinutes: null, lastOk: "Успешной проверки не было" };
  const src = raw as RawSource;
  const okAt = minutesBetween(src.uspeh, now);
  const tried = minutesBetween(src.proverka, now);
  const lastOk = okAt ? `Последняя успешная проверка: ${fmtDateTime(okAt.iso)} (${fmtAge(okAt.min)})` : "Успешной проверки не было";
  const podpis = typeof src.podpis === "string" && src.podpis.trim() ? src.podpis.trim() : null;
  const failed = typeof src.oshibka === "string" && src.oshibka.trim() !== "";
  // Ни одной попытки и ни одного успеха — источника у сборщика нет (не подключён): это не «ничего не случилось».
  if (!okAt && !tried) return { ...base, state: "net-istochnika", podpis: null, ageMinutes: null, lastOk };
  const ageMinutes = okAt ? okAt.min : null;
  if (failed || !okAt) return { ...base, state: "ne-chitaetsya", podpis: null, ageMinutes, lastOk };
  if (okAt.min > STALE_MINUTES[id]) return { ...base, state: "ustarelo", podpis: null, ageMinutes, lastOk };
  if (src.ok === false) return { ...base, state: "beda", podpis, ageMinutes, lastOk };
  // Свежий ответ без явного `ok: true` (пустой, «null», строка) — благополучием не считаем.
  if (src.ok !== true) return { ...base, state: "net-dannyh", podpis: null, ageMinutes, lastOk };
  return { ...base, state: "ok", podpis, ageMinutes, lastOk };
}

export function buildOverview(raw: unknown, now: Date = new Date()): Overview {
  if (!isObj(raw)) return { kind: "net-snimka", text: "Снимка системы нет — сборщик ещё не отработал. Это не значит, что всё хорошо." };
  const snap = raw as RawSnapshot;
  if (snap.v !== SNAPSHOT_VERSION) return { kind: "net-snimka", text: "Снимок системы в неизвестном виде — сводку не показываю." };
  const collected = minutesBetween(snap.sobrano, now);
  if (!collected || !isObj(snap.istochniki)) return { kind: "net-snimka", text: "В снимке системы нет времени сбора или источников — сводку не показываю." };
  const src = snap.istochniki as Record<string, unknown>;
  const rows = SOURCES.map((id) => classifySource(id, src[id], now));
  const collectorStale = collected.min > SNAPSHOT_STALE_MINUTES;
  let overall: State = rows.reduce<State>((w, r) => (WEIGHT[r.state] > WEIGHT[w] ? r.state : w), "ok");
  // Сборщик молчит — даже «ok» в строках вчерашний: общий вид не лучше «устарело».
  if (collectorStale && WEIGHT[overall] < WEIGHT.ustarelo) overall = "ustarelo";
  return { kind: "snimok", overall, quiet: overall === "ok", collected: fmtDateTime(collected.iso), collectedAge: collected.min, collectorStale, rows };
}
