// Партия поступивших товаров в кабинете (план Астры №1043, «Связь с конвейером», задача Z4131; читает №1003 `pipeline-reader.ts`, группы и этапы — №1004 `pipeline-counts.ts`).
// Зачем: владелец открывает конкретную партию (то, что поступило разом) и видит, что с каждым товаром: готов, ждёт, остановлен, не нужна модель — и почему остановлен.
// Главное обещание: КАЖДЫЙ товар партии учтён ровно один раз. Поэтому отчёт считает не «сколько строк нашлось», а по каждому номеру из списка партии одно из семи состояний (четыре группы №1004 и три «учесть нечем»);
// сумма состояний всегда равна числу разных номеров в списке (`accounted === unique`). Повтор номера в списке не считается второй раз, а выносится в `duplicates`.
// В снимке c3 поля «партия» у товара пока нет (его даст направление №7: «номер партии и время поступления»), поэтому партию задаёт СПИСОК номеров товаров (`BatchSpec`);
// откуда он взят — решает вызывающий. Второго правила подбора или оценки тут нет: состояние товара берётся из снимка (`sostoyanie`), этапы — из №1001.
// Номер ищется по точному совпадению (`1_A` и `1_a` — разные товары, пробелы в номере — не номер: `bad_id`); регистр и пробелы не «чинятся» молча. Этап и слово остановки — как у №1004 (первый не пройденный этап).
// Чистые функции без часов, базы и записи (`summarizeBatch`); чтение — только через `readPipelineTovary`. Кабинет только показывает.

import { PIPELINE_STAGES, parseProductId, type PipelineStage } from "@/contracts/catalog-pipeline";
import type { SnimokTovar } from "@/contracts/magaziny";
import { firstOpenStage, groupOf, type PipelineGroup } from "@/lib/admin/pipeline-counts";
import { readPipelineTovary, worstStatus, type PipelineRead, type PipelineReadOpts } from "@/lib/admin/pipeline-reader";

/** Партия: её номер, время поступления (как записал №7, может быть неизвестно) и номера товаров `<mid>_<внешний номер>`. */
export type BatchSpec = { id: string; arrivedAt?: string | null; productIds: readonly string[] };

/** Состояние одного товара партии. Первые четыре — группы №1004; остальные — «учесть нечем», но учесть надо. */
export type BatchState =
  | PipelineGroup
  /** Файл товаров магазина есть, а этого номера в нём нет. */
  | "not_in_snapshot"
  /** Файла товаров этого магазина нет или он не читается: про товар ничего не известно. */
  | "no_data"
  /** Номер не вида `<mid>_<внешний номер>`. */
  | "bad_id";

export type BatchStage = PipelineStage | "none";

export type BatchLine = {
  productId: string;
  state: BatchState;
  /** Первый не пройденный этап (как в №1004; у остановленных и ждущих, у готового с открытым этапом тоже); `"none"` — остановлен или ждёт, а открытого этапа нет; `null` — у готового всё пройдено, у «не нужна» и у состояний без снимка. */
  stage: BatchStage | null;
  /** Почему остановлен (только у `stopped`): причина этапа → причина товара → итог ведомости; `null` — причина не записана. */
  reason: string | null;
  /** Код из ведомости товара, как записал конвейер (у `stopped`); `null` — пусто. */
  code: string | null;
};

export type BatchCounts = {
  ready: number;
  waiting: number;
  stopped: number;
  notNeeded: number;
  notInSnapshot: number;
  noData: number;
  badId: number;
};

/** Группа остановленных с одной причиной на одном этапе; `productIds` — те самые товары (причина «раскрывается» до номеров). */
export type StopGroup = { stage: BatchStage; reason: string | null; count: number; productIds: string[] };

export type BatchReport = {
  batchId: string;
  arrivedAt: string | null;
  /** Сколько номеров в списке партии (с повторами). */
  listed: number;
  /** Сколько РАЗНЫХ номеров — столько товаров и учтено. */
  unique: number;
  /** Номера, повторённые в списке (каждый — один раз). Они учтены один раз, лишние копии не считаются. */
  duplicates: string[];
  /** Сколько лишних копий номеров в списке сверх первой (`listed = unique + extraCopies`). */
  extraCopies: number;
  counts: BatchCounts;
  /** Сумма состояний; обязана равняться `unique`. */
  accounted: number;
  /** Номера, которые в снимке встретились больше одного раза: взята первая строка, остальные отброшены — выносим, чтобы человек видел. */
  ambiguousInSnapshot: string[];
  stops: StopGroup[];
  /** По одной строке на каждый разный номер, в порядке первого появления в списке. */
  lines: BatchLine[];
};

const NO_STAGES: readonly BatchStage[] = [...PIPELINE_STAGES, "none"];

const text = (s: string | null | undefined): string | null => {
  const t = (s ?? "").trim();
  return t === "" ? null : t;
};

/** Причина остановки: сперва слово того этапа, где встали; потом причина товара; потом итог ведомости. Пусто везде — `null`, и это видно, а не выдумывается. */
export function stopReason(t: Pick<SnimokTovar, "stadii" | "prichina" | "vedomost">): string | null {
  const st = firstOpenStage(t);
  const fromStage = st === null ? null : text(t.stadii[st].prichina);
  return fromStage ?? text(t.prichina) ?? text(t.vedomost.itog);
}

function zeroCounts(): BatchCounts {
  return { ready: 0, waiting: 0, stopped: 0, notNeeded: 0, notInSnapshot: 0, noData: 0, badId: 0 };
}

const COUNT_KEY: Record<BatchState, keyof BatchCounts> = {
  ready: "ready",
  waiting: "waiting",
  stopped: "stopped",
  not_needed: "notNeeded",
  not_in_snapshot: "notInSnapshot",
  no_data: "noData",
  bad_id: "badId",
};

/** Ключ строки снимка — номер товара `<mid>_<eid>`; магазин входит в ключ, поэтому одноимённые товары разных магазинов не путаются. */
export function rowKey(t: Pick<SnimokTovar, "mid" | "eid">): string {
  return `${t.mid}_${t.eid}`;
}

/**
 * Сводка партии по уже прочитанным строкам. `rowsByMid`: для магазина, чей файл прочитан, — его строки; магазина нет в таблице — данных по нему нет (`no_data`).
 * Чистая функция: тот же список и те же строки дают тот же отчёт.
 */
export function summarizeBatch(spec: BatchSpec, rowsByMid: ReadonlyMap<number, readonly SnimokTovar[]>): BatchReport {
  const index = new Map<number, Map<string, SnimokTovar>>();
  const ambiguous = new Set<string>();
  for (const [mid, rows] of rowsByMid) {
    const m = new Map<string, SnimokTovar>();
    for (const r of rows) {
      const k = rowKey(r);
      // Как у карточки товара (`poId` в `snimok.ts`: `Map.set` — побеждает ПОСЛЕДНЯЯ строка): партия и карточка не должны дать разное состояние одному номеру.
      if (m.has(k)) ambiguous.add(k);
      m.set(k, r);
    }
    index.set(mid, m);
  }

  const seen = new Set<string>();
  const duplicates = new Set<string>();
  let extraCopies = 0;
  const lines: BatchLine[] = [];
  const counts = zeroCounts();
  const groups = new Map<string, StopGroup>();

  for (const id of spec.productIds) {
    if (seen.has(id)) {
      duplicates.add(id);
      extraCopies++;
      continue;
    }
    seen.add(id);
    const line = lineOf(id, index);
    lines.push(line);
    counts[COUNT_KEY[line.state]]++;
    if (line.state === "stopped") {
      const stage = line.stage ?? "none";
      const key = `${stage}\u0000${line.reason ?? ""}`;
      const g = groups.get(key) ?? { stage, reason: line.reason, count: 0, productIds: [] };
      g.count++;
      g.productIds.push(id);
      groups.set(key, g);
    }
  }

  const stops = [...groups.values()].sort(
    (a, b) => b.count - a.count || NO_STAGES.indexOf(a.stage) - NO_STAGES.indexOf(b.stage) || (a.reason ?? "").localeCompare(b.reason ?? "", "ru"),
  );
  const accounted = Object.values(counts).reduce((s, n) => s + n, 0);
  const ambiguousInSnapshot = lines.filter((l) => ambiguous.has(l.productId)).map((l) => l.productId);

  return {
    batchId: spec.id,
    arrivedAt: text(spec.arrivedAt ?? null),
    listed: spec.productIds.length,
    unique: seen.size,
    duplicates: [...duplicates],
    extraCopies,
    counts,
    accounted,
    ambiguousInSnapshot,
    stops,
    lines,
  };
}

function lineOf(id: string, index: ReadonlyMap<number, ReadonlyMap<string, SnimokTovar>>): BatchLine {
  const p = parseProductId(id);
  if (!p) return { productId: id, state: "bad_id", stage: null, reason: null, code: null };
  const store = index.get(p.mid);
  if (!store) return { productId: id, state: "no_data", stage: null, reason: null, code: null };
  const t = store.get(id);
  if (!t) return { productId: id, state: "not_in_snapshot", stage: null, reason: null, code: null };
  const state: BatchState = groupOf(t);
  const open = firstOpenStage(t);
  const stopped = state === "stopped";
  const stage: BatchStage | null = state === "not_needed" ? null : state === "ready" ? open : (open ?? "none");
  return {
    productId: id,
    state,
    stage,
    reason: stopped ? stopReason(t) : null,
    code: stopped ? text(t.vedomost.kod) : null,
  };
}

/**
 * Итоги сходятся — проверка НЕЗАВИСИМА от того, как отчёт собран: всё пересчитывается заново из `lines`.
 * Номера в `lines` разные, их число = `unique`; счётчики = пересчёт по состояниям строк; группы остановок = пересчёт по остановленным строкам (номера, этап, причина);
 * список = разные + лишние копии. Годится и для отчёта, собранного или поправленного не `summarizeBatch`.
 */
export function batchAgrees(r: BatchReport): boolean {
  const idSet = new Set(r.lines.map((l) => l.productId));
  if (idSet.size !== r.lines.length || r.lines.length !== r.unique || r.listed !== r.unique + r.extraCopies) return false;
  const again = zeroCounts();
  for (const l of r.lines) again[COUNT_KEY[l.state]]++;
  if ((Object.keys(again) as (keyof BatchCounts)[]).some((k) => again[k] !== r.counts[k])) return false;
  if (r.accounted !== Object.values(r.counts).reduce((s, n) => s + n, 0) || r.accounted !== r.unique) return false;
  const stopped = r.lines.filter((l) => l.state === "stopped");
  const byId = new Map(r.lines.map((l) => [l.productId, l] as const));
  const inGroups = new Set<string>();
  for (const g of r.stops) {
    if (g.count !== g.productIds.length) return false;
    for (const id of g.productIds) {
      const l = byId.get(id);
      if (!l || l.state !== "stopped" || (l.stage ?? "none") !== g.stage || l.reason !== g.reason || inGroups.has(id)) return false;
      inGroups.add(id);
    }
  }
  return inGroups.size === stopped.length;
}

/** Открыть группу остановок: номера товаров на этапе `stage` с причиной `reason` (`null` — причина не записана). Нет такой группы — пустой список. */
export function openStopGroup(r: BatchReport, stage: BatchStage, reason: string | null): string[] {
  return r.stops.find((g) => g.stage === stage && g.reason === reason)?.productIds ?? [];
}

export type BatchRead = {
  report: BatchReport;
  /** Свежесть и состояние файла каждого магазина партии; магазина нет в списке — номеров у него не было. */
  stores: { mid: number; status: PipelineRead<unknown>["status"]; ageMin: number | null; /** Строк файла, не прошедших схему (в снимок они не попали; их номера в партии — `not_in_snapshot`). */ badRows: number }[];
  /** Самый плохой из ответов по магазинам партии; пустая партия — `ok`. */
  worst: PipelineRead<unknown>["status"];
};

/**
 * Прочитать партию: файлы товаров нужных магазинов (каждый — один раз) и свести. Магазин без файла или с битым файлом не прячется:
 * его товары идут в `no_data`, а в `stores` видно, что с файлом. Номера не того вида мидов не добавляют.
 */
export async function readPipelineBatch(spec: BatchSpec, opts: PipelineReadOpts = {}): Promise<BatchRead> {
  const mids = [...new Set(spec.productIds.map((id) => parseProductId(id)?.mid).filter((m): m is number => m !== undefined))].sort((a, b) => a - b);
  const reads = await Promise.all(mids.map((mid) => readPipelineTovary(mid, opts)));
  const rowsByMid = new Map<number, readonly SnimokTovar[]>();
  const stores: BatchRead["stores"] = [];
  mids.forEach((mid, i) => {
    const r = reads[i];
    if (!r) return;
    if (r.status === "ok" || r.status === "stale") {
      rowsByMid.set(mid, r.data.tovary);
      stores.push({ mid, status: r.status, ageMin: r.ageMin, badRows: r.data.bad });
    } else {
      stores.push({ mid, status: r.status, ageMin: null, badRows: 0 });
    }
  });
  return { report: summarizeBatch(spec, rowsByMid), stores, worst: worstStatus(reads) };
}
