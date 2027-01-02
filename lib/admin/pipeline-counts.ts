// Счётчики по магазину: сколько товаров поступило, ждёт, остановлено и готово (план Астры №1004, «Связь с конвейером», задача Z4161; читает результат №1003 `pipeline-reader.ts`).
// Зачем: владелец должен видеть по магазину не «много всего», а разбивку, которая СХОДИТСЯ: поступившие = готовые + ждущие + остановленные + «модель не нужна». Чтобы итог нельзя было подогнать,
// он сверяется со вторым источником — строкой магазина в снимке списка (`magaziny.json`), которую конвейер считает отдельно. Расхождение не прячем и не «исправляем»: оно попадает в ответ списком.
// Слова берутся из общего состояния товара снимка c3 (`sostoyanie`), вторых правил нет:
//   готов — `model_est` (модель есть) · ждёт — `goden_net_modeli` (годен, модель ещё не готова) · остановлен — `ne_goden` (какой-то этап не прошёл) · не нужна — `ne_nuzhna` (модель не нужна).
// «Где стоят» ждущие и остановленные — по ПЕРВОМУ этапу, который не прошёл (порядок этапов — из №1001).
// Чистые функции без часов и без базы; читает только `readPipelineTovary`/`readPipelineMagaziny` (№1003). Кабинет только показывает; размеры, стиль и приём моделей определяют другие направления (№2, №5, №7).

import { PIPELINE_STAGES, type PipelineStage } from "@/contracts/catalog-pipeline";
import type { SnimokMagazin, SnimokTovar } from "@/contracts/magaziny";
import { readPipelineMagaziny, readPipelineTovary, type PipelineRead, type PipelineReadOpts } from "@/lib/admin/pipeline-reader";

/** Четыре группы + «не нужна»: каждый товар попадает ровно в одну. */
export type PipelineGroup = "ready" | "waiting" | "stopped" | "not_needed";

const GROUP_OF: Record<SnimokTovar["sostoyanie"], PipelineGroup> = {
  model_est: "ready",
  goden_net_modeli: "waiting",
  ne_goden: "stopped",
  ne_nuzhna: "not_needed",
};

/** Группа товара по его общему состоянию в снимке. */
export function groupOf(t: Pick<SnimokTovar, "sostoyanie">): PipelineGroup {
  return GROUP_OF[t.sostoyanie];
}

/** Первый этап, на котором товар не «прошёл» (знак не ok и не «не нужна»); `null` — таких нет. */
export function firstOpenStage(t: Pick<SnimokTovar, "stadii">): PipelineStage | null {
  for (const s of PIPELINE_STAGES) {
    const z = t.stadii[s].znak;
    if (z !== "ok" && z !== "na") return s;
  }
  return null;
}

export type StageCounts = Record<PipelineStage, number> & {
  /** Остановлен или ждёт, но ни один этап не отмечен «не прошёл» (снимок даёт состояние без этапа). */
  none: number;
};

export type PipelineCounts = {
  /** Поступило: все товары магазина в снимке. */
  arrived: number;
  ready: number;
  waiting: number;
  stopped: number;
  notNeeded: number;
  /** Где стоят ждущие / остановленные — по первому не пройденному этапу; сумма по этапам = число ждущих / остановленных. */
  waitingAt: StageCounts;
  stoppedAt: StageCounts;
  /** Товары, у которых слово «готов» не сходится с этапами (модель есть, а этап не пройден): считаются как готовые, но выносятся отдельно. */
  readyWithOpenStage: number;
};

function emptyStages(): StageCounts {
  return { vybor: 0, zagruzka: 0, gabarity: 0, stili: 0, model: 0, none: 0 };
}

/** Подсчёт по строкам товаров одного магазина. Каждая строка — ровно в одну группу. */
export function countProducts(rows: readonly SnimokTovar[]): PipelineCounts {
  const c: PipelineCounts = { arrived: rows.length, ready: 0, waiting: 0, stopped: 0, notNeeded: 0, waitingAt: emptyStages(), stoppedAt: emptyStages(), readyWithOpenStage: 0 };
  for (const t of rows) {
    const g = groupOf(t);
    if (g === "ready") {
      c.ready++;
      if (firstOpenStage(t) !== null) c.readyWithOpenStage++;
    } else if (g === "not_needed") {
      c.notNeeded++;
    } else {
      const at = firstOpenStage(t) ?? "none";
      if (g === "waiting") {
        c.waiting++;
        c.waitingAt[at]++;
      } else {
        c.stopped++;
        c.stoppedAt[at]++;
      }
    }
  }
  return c;
}

const sumOf = (o: Record<string, number>): number => Object.values(o).reduce((a, b) => a + b, 0);

/** Итоги сходятся: поступило = готовые + ждущие + остановленные + «не нужна»; ждущие и остановленные целиком разложены по этапам. Годится для любого объекта счётчиков (в том числе собранного из частей). */
export function countsAgree(c: PipelineCounts): boolean {
  return c.ready + c.waiting + c.stopped + c.notNeeded === c.arrived && sumOf(c.waitingAt) === c.waiting && sumOf(c.stoppedAt) === c.stopped;
}

// ── Сверка со списком магазинов ──────────────────────────────────────────────

export type Mismatch = { field: "arrived" | "ready" | "waiting" | "stopped" | "notNeeded"; fromProducts: number; fromList: number };

/** Сравнивает наш подсчёт с тем, что конвейер записал в строке магазина (`tovarov`, `sostoyaniya`). Пустой список — сходится. */
export function reconcile(c: PipelineCounts, m: Pick<SnimokMagazin, "tovarov" | "sostoyaniya">): Mismatch[] {
  const pairs: Mismatch[] = [
    { field: "arrived", fromProducts: c.arrived, fromList: m.tovarov },
    { field: "ready", fromProducts: c.ready, fromList: m.sostoyaniya.model_est },
    { field: "waiting", fromProducts: c.waiting, fromList: m.sostoyaniya.goden_net_modeli },
    { field: "stopped", fromProducts: c.stopped, fromList: m.sostoyaniya.ne_goden },
    { field: "notNeeded", fromProducts: c.notNeeded, fromList: m.sostoyaniya.ne_nuzhna },
  ];
  return pairs.filter((p) => p.fromProducts !== p.fromList);
}

export type CountsCheck =
  /** Цифры из файла товаров и из списка магазинов совпали. */
  | { kind: "match" }
  /** Не совпали; `differences` — что именно. Причина чаще всего — файлы сняты в разное время, но это решает человек, не мы. */
  | { kind: "differ"; differences: Mismatch[] }
  /** Сверить не с чем: списка магазинов нет/повреждён или в нём нет этого магазина. */
  | { kind: "no_list"; listStatus: "missing" | "broken" | "no_store" };

export type PipelineCountsData = { counts: PipelineCounts; check: CountsCheck; magazin: string };

/**
 * Счётчики магазина `mid` из подготовленных файлов. Свежесть и причины «нет / повреждено» — как у читателя №1003 по файлу ТОВАРОВ (цифры считаются из него);
 * список магазинов нужен только для сверки: его нехватка не прячет счётчики, а видна в `check`.
 */
export async function readPipelineCounts(mid: number, opts: PipelineReadOpts = {}): Promise<PipelineRead<PipelineCountsData>> {
  const t = await readPipelineTovary(mid, opts);
  if ("reason" in t) return t;
  const counts = countProducts(t.data.tovary);
  const l = await readPipelineMagaziny(opts);
  let check: CountsCheck;
  if ("reason" in l) {
    check = { kind: "no_list", listStatus: l.status };
  } else {
    const m = l.data.magaziny.find((x) => x.mid === mid);
    if (!m) check = { kind: "no_list", listStatus: "no_store" };
    else {
      const differences = reconcile(counts, m);
      check = differences.length === 0 ? { kind: "match" } : { kind: "differ", differences };
    }
  }
  return { status: t.status, data: { counts, check, magazin: t.data.magazin }, sdelano: t.sdelano, ageMin: t.ageMin, staleAfterH: t.staleAfterH };
}
