// Читатель снимка каталога для экрана «Магазины / Товары / Фиды» (Z177-n59a). Таблиц каталога на проде нет (c3, `fidy-tovary-otvet.md` § 0):
// конвейер c3 (`tools/scout/magaziny_snimok.py`) пишет JSON в `CATALOG_SNAPSHOT_DIR` (по умолчанию `/var/lib/remlab-dannye/`), ручки их только читают:
//   magaziny.json        — магазины и запуски фидов, раз в час;
//   tovary-<mid>.json    — товары одного магазина, раз в сутки (hoff.ru ≈ 22 МБ, поэтому файлы по магазинам и в памяти держим не больше двух).
// Файл читается заново, только когда изменились его размер или время (запись конвейера — через временный файл и rename, чтобы читатель не увидел половину).
// Битая строка товара пропускается (считаем в `bad`), битый или отсутствующий файл = «снимка нет» (null): экран пустой, ручка не падает.

import { promises as fs } from "node:fs";
import path from "node:path";
import { snimokMagaziny, snimokTovar, snimokTovaryFajl, type SnimokMagaziny, type SnimokTovar } from "@/contracts/magaziny";

export const MAGAZINY_FILE = "magaziny.json";
export const tovaryFile = (mid: number): string => `tovary-${mid}.json`;
const DEFAULT_DIR = "/var/lib/remlab-dannye/";
/** Сколько файлов товаров держим разобранными (самый тяжёлый — 22 МБ JSON). */
const MAX_TOVARY_CACHED = 2;

export const snapshotDir = (env: NodeJS.ProcessEnv = process.env): string => env.CATALOG_SNAPSHOT_DIR?.trim() || DEFAULT_DIR;

export type TovarySnimok = {
  /** Время снимка (ISO UTC). */
  sdelano: string;
  mid: number;
  magazin: string;
  /** Строки товаров в порядке файла. */
  tovary: SnimokTovar[];
  /** Быстрый поиск по `model_id`. */
  poId: Map<string, SnimokTovar>;
  /** Сколько строк пропущено как битые. */
  bad: number;
};

/** Время из базы («2026-12-29 11:38:39.23822+00», «2026-12-29», «2026-12-29T16:07:14+00:00») — в ISO UTC с миллисекундами; не время — null. */
export function toIso(v: string | null | undefined): string | null {
  if (!v) return null;
  const m = /^(\d{4}-\d{2}-\d{2})(?:[ T](\d{2}:\d{2}(?::\d{2})?)(?:\.(\d+))?\s*(Z|[+-]\d{2}(?::?\d{2})?)?)?$/.exec(v.trim());
  if (!m) return null;
  const off = !m[4] || m[4] === "Z" ? "Z" : m[4].length === 3 ? `${m[4]}:00` : m[4].includes(":") ? m[4] : `${m[4].slice(0, 3)}:${m[4].slice(3)}`;
  const t = Date.parse(`${m[1]}T${(m[2] ?? "00:00").padEnd(8, ":00")}.${(m[3] ?? "0").padEnd(3, "0").slice(0, 3)}${off}`);
  return Number.isFinite(t) ? new Date(t).toISOString() : null;
}

type Entry = { key: string; value: unknown };
const cache = new Map<string, Entry>();

/** Сбросить кэш (тесты). */
export const resetSnapshotCache = (): void => cache.clear();

async function readCached<T>(file: string, parse: (raw: unknown) => T | null, keep = 8): Promise<T | null> {
  let st;
  try {
    st = await fs.stat(file);
  } catch {
    cache.delete(file);
    return null;
  }
  const key = `${st.size}:${st.mtimeMs}`;
  const hit = cache.get(file);
  if (hit && hit.key === key) {
    cache.delete(file);   // «недавно использован» — в конец очереди
    cache.set(file, hit);
    return hit.value as T | null;
  }
  let value: T | null = null;
  try {
    value = parse(JSON.parse(await fs.readFile(file, "utf8")));
  } catch {
    value = null;
  }
  cache.delete(file);
  cache.set(file, { key, value });
  // тяжёлые файлы товаров вытесняем по одному, самый давний первым
  const heavy = [...cache.keys()].filter((k) => path.basename(k).startsWith("tovary-"));
  for (const k of heavy.slice(0, Math.max(0, heavy.length - keep))) cache.delete(k);
  return value;
}

const parseMagaziny = (raw: unknown): SnimokMagaziny | null => {
  const r = snimokMagaziny.safeParse(raw);
  return r.success ? r.data : null;
};

function parseTovary(raw: unknown): TovarySnimok | null {
  const head = snimokTovaryFajl.safeParse(raw);
  if (!head.success) return null;
  const rows: SnimokTovar[] = [];
  const poId = new Map<string, SnimokTovar>();
  let bad = 0;
  for (const t of head.data.tovary) {
    const r = snimokTovar.safeParse(t);
    if (!r.success) {
      bad += 1;
      continue;
    }
    rows.push(r.data);
    poId.set(r.data.model_id, r.data);
  }
  return { sdelano: head.data.sdelano, mid: head.data.mid, magazin: head.data.magazin, tovary: rows, poId, bad };
}

export const readMagaziny = (dir: string = snapshotDir()): Promise<SnimokMagaziny | null> => readCached(path.join(dir, MAGAZINY_FILE), parseMagaziny);

/** Товары одного магазина; `mid` — только число (в путь файла другого не попадёт). */
export const readTovary = (mid: number, dir: string = snapshotDir()): Promise<TovarySnimok | null> =>
  Number.isSafeInteger(mid) && mid >= 0 ? readCached(path.join(dir, tovaryFile(mid)), parseTovary, MAX_TOVARY_CACHED) : Promise.resolve(null);
