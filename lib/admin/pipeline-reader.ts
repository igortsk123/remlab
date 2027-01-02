// Чтение подготовленного состояния конвейера для кабинета (план Астры №1003, «Связь с конвейером», задача Z4160; номера товара и названия — №1001, `contracts/catalog-pipeline.ts`).
// Зачем: прежний `svezhestOf` (view.ts) и читатель снимка (snimok.ts) сводят «файла нет», «файл битый» и «данные старые» в одно «устарел / null» — экран не может сказать человеку,
// что на самом деле не так. Здесь четыре разных ответа: данные свежие (`ok`), данные есть, но старые (`stale`), данных нет (`missing`), данные есть, но прочитать их нельзя (`broken`).
// Данные при `stale` отдаём — цифры не прячем (как в карточках магазинов): решает экран. Пороги давности — те же, что у экрана «Магазины» (`FIDY_STALE_H`, `TOVARY_STALE_H`), вторых чисел нет.
// Читает только файлы снимка c3 через `snimok.ts` (он не меняется). Команд, записи, денег и часов тут нет: время приходит снаружи (`opts.now`), остальное — чистые функции.
// Кабинет только показывает; размеры, стиль и приём моделей определяют другие направления (№2, №5, №7).

import { promises as fs } from "node:fs";
import path from "node:path";
import { parseProductId } from "@/contracts/catalog-pipeline";
import type { SnimokMagaziny, SnimokTovar } from "@/contracts/magaziny";
import { FIDY_STALE_H, TOVARY_STALE_H } from "@/lib/admin/magaziny/view";
import { MAGAZINY_FILE, readMagaziny, readTovary, snapshotDir, toIso, tovaryFile, type TovarySnimok } from "@/lib/admin/magaziny/snimok";

const H = 3_600_000;
const MIN = 60_000;
/** Время снимка может опережать наши часы на эту малость (часы двух машин не сходятся секунда в секунду); дальше — это не «свежий», а «время не то». */
export const FUTURE_SLACK_MIN = 10;

// ── Проверка давности (чистая) ───────────────────────────────────────────────

export type AgeVerdict =
  | { kind: "ok" | "stale"; iso: string; ageMin: number }
  /** В файле нет времени снимка или оно не время. */
  | { kind: "bad_time" }
  /** Время снимка позже наших часов больше чем на `FUTURE_SLACK_MIN` минут. */
  | { kind: "time_in_future"; iso: string };

/** Свежесть снимка по его времени `sdelano`. Старше порога СТРОГО (ровно на пороге — ещё свежий, как в `svezhestOf`); небольшое «из будущего» — возраст 0. */
export function judgeAge(sdelano: string | null | undefined, now: number, staleAfterH: number): AgeVerdict {
  const iso = toIso(sdelano);
  const t = iso ? Date.parse(iso) : NaN;
  if (!iso || !Number.isFinite(t)) return { kind: "bad_time" };
  const age = now - t;
  if (age < -FUTURE_SLACK_MIN * MIN) return { kind: "time_in_future", iso };
  const ageMin = Math.max(0, Math.floor(age / MIN));
  return { kind: age > staleAfterH * H ? "stale" : "ok", iso, ageMin };
}

// ── Ответ читателя ───────────────────────────────────────────────────────────

export type MissingReason = "no_file" | "bad_mid" | "bad_product_id" | "no_product";
export type BrokenReason = "bad_file" | "bad_time" | "time_in_future";

export type PipelineRead<T> =
  /** `ok` — свежие; `stale` — данные есть, но старше порога `staleAfterH`. `sdelano` — время снимка (ISO UTC), `ageMin` — сколько минут назад. */
  | { status: "ok" | "stale"; data: T; sdelano: string; ageMin: number; staleAfterH: number }
  /** Данных нет: файла нет, номер не тот, или (для товара) снимок целый, а такого товара в нём нет — тогда `snapshotStale` говорит, не потому ли, что снимок старый. */
  | { status: "missing"; reason: MissingReason; snapshotStale?: boolean }
  /** Файл есть, но читать его нельзя: не разбирается, не по схеме, время не то. */
  | { status: "broken"; reason: BrokenReason };

export type PipelineReadOpts = { dir?: string; now?: number };

/** Чем хуже, тем больше: свежее → старое → нет данных → нельзя прочитать. */
const RANK: Record<PipelineRead<unknown>["status"], number> = { ok: 0, stale: 1, missing: 2, broken: 3 };

/** Самый плохой из ответов (для общей строки экрана). Пустой список — `ok`. */
export function worstStatus(reads: readonly PipelineRead<unknown>[]): PipelineRead<unknown>["status"] {
  let w: PipelineRead<unknown>["status"] = "ok";
  for (const r of reads) if (RANK[r.status] > RANK[w]) w = r.status;
  return w;
}

/** Файл есть? `no_file` — его нет (или на его месте не каталог): это «данных ещё нет»; любая другая беда при чтении — «битый». */
async function fileState(file: string): Promise<"present" | "absent" | "unreadable"> {
  try {
    const st = await fs.stat(file);
    return st.isFile() ? "present" : "unreadable";
  } catch (e) {
    const code = (e as NodeJS.ErrnoException).code;
    return code === "ENOENT" || code === "ENOTDIR" ? "absent" : "unreadable";
  }
}

function judged<T>(data: T, sdelano: string, now: number, staleAfterH: number): PipelineRead<T> {
  const v = judgeAge(sdelano, now, staleAfterH);
  if (v.kind === "bad_time") return { status: "broken", reason: "bad_time" };
  if (v.kind === "time_in_future") return { status: "broken", reason: "time_in_future" };
  return { status: v.kind, data, sdelano: v.iso, ageMin: v.ageMin, staleAfterH };
}

// ── Чтение файлов снимка ─────────────────────────────────────────────────────

/** Магазины и запуски фидов (раз в час, старше `FIDY_STALE_H` ч — устарел). */
export async function readPipelineMagaziny(opts: PipelineReadOpts = {}): Promise<PipelineRead<SnimokMagaziny>> {
  const dir = opts.dir ?? snapshotDir();
  const st = await fileState(path.join(dir, MAGAZINY_FILE));
  if (st === "absent") return { status: "missing", reason: "no_file" };
  if (st === "unreadable") return { status: "broken", reason: "bad_file" };
  const s = await readMagaziny(dir);
  if (!s) return { status: "broken", reason: "bad_file" };
  return judged(s, s.sdelano, opts.now ?? Date.now(), FIDY_STALE_H);
}

/** Товары одного магазина (раз в сутки, старше `TOVARY_STALE_H` ч — устарел). `mid` — целое неотрицательное. */
export async function readPipelineTovary(mid: number, opts: PipelineReadOpts = {}): Promise<PipelineRead<TovarySnimok>> {
  if (!Number.isSafeInteger(mid) || mid < 0) return { status: "missing", reason: "bad_mid" };
  const dir = opts.dir ?? snapshotDir();
  const st = await fileState(path.join(dir, tovaryFile(mid)));
  if (st === "absent") return { status: "missing", reason: "no_file" };
  if (st === "unreadable") return { status: "broken", reason: "bad_file" };
  const s = await readTovary(mid, dir);
  if (!s) return { status: "broken", reason: "bad_file" };
  return judged(s, s.sdelano, opts.now ?? Date.now(), TOVARY_STALE_H);
}

/** Один товар по номеру `<mid>_<внешний номер>` (№1001): берём файл его магазина и ищем строку. Нет файла — `no_file`; файл целый, а товара нет — `no_product` (+ не потому ли, что снимок старый). */
export async function readPipelineProduct(productId: string, opts: PipelineReadOpts = {}): Promise<PipelineRead<SnimokTovar>> {
  const p = parseProductId(productId);
  if (!p) return { status: "missing", reason: "bad_product_id" };
  const f = await readPipelineTovary(p.mid, opts);
  if (f.status === "missing" || f.status === "broken") return f;
  const row = f.data.poId.get(productId);
  if (!row) return { status: "missing", reason: "no_product", snapshotStale: f.status === "stale" };
  return { status: f.status, data: row, sdelano: f.sdelano, ageMin: f.ageMin, staleAfterH: f.staleAfterH };
}

export type PipelineState = {
  magaziny: PipelineRead<SnimokMagaziny>;
  tovary: PipelineRead<TovarySnimok>;
  /** Самый плохой из двух — общая строка экрана. */
  worst: PipelineRead<unknown>["status"];
};

/** Подготовленное состояние магазина `mid`: списки магазинов/фидов и его товары, каждое со своей свежестью и причиной. */
export async function readPipelineState(mid: number, opts: PipelineReadOpts = {}): Promise<PipelineState> {
  const [magaziny, tovary] = await Promise.all([readPipelineMagaziny(opts), readPipelineTovary(mid, opts)]);
  return { magaziny, tovary, worst: worstStatus([magaziny, tovary]) };
}

// ── Слова для экрана ─────────────────────────────────────────────────────────

const REASON_TEXT: Record<MissingReason | BrokenReason, string> = {
  no_file: "Данных ещё нет: конвейер не записал файл",
  bad_mid: "Такого магазина нет",
  bad_product_id: "Номер товара не того вида",
  no_product: "В последних данных такого товара нет",
  bad_file: "Файл данных повреждён, прочитать нельзя",
  bad_time: "В файле данных нет понятного времени",
  time_in_future: "Время в файле данных позже текущего",
};

/** Человеческая фраза: чем отличается «нет», «повреждено» и «устарело» (на экран; число часов — без «~»). */
export function readPhrase(r: PipelineRead<unknown>): string {
  if (r.status === "ok" || r.status === "stale") {
    if (r.status === "ok") return "Данные свежие";
    const h = Math.floor(r.ageMin / 60);
    return `Данные устарели: обновлены ${h >= 1 ? `${h} ч` : `${r.ageMin} мин`} назад (норма — до ${r.staleAfterH} ч)`;
  }
  if (r.status === "missing" && r.reason === "no_product" && r.snapshotStale) return `${REASON_TEXT.no_product}; данные устарели, товар мог появиться позже`;
  return REASON_TEXT[r.reason];
}
