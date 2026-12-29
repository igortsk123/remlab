// Читатель снимка каталога для экрана «Магазины / Товары / Фиды» (Z177-n59a). Таблиц каталога на проде нет (c3, `fidy-tovary-otvet.md` § 0):
// конвейер на pakardev пишет два JSON в `CATALOG_SNAPSHOT_DIR` (по умолчанию `/var/lib/remlab-dannye/`), ручки их только читают.
//   magaziny-fidy.json   — раз в час;   magaziny-tovary.json — раз в сутки.
// Файл читается заново, только когда изменились его размер или время (запись конвейера — через временный файл и rename, чтобы читатель не увидел половину).
// Битая строка товара пропускается (считаем в `bad`), битый или отсутствующий файл = «снимка нет» (null): экран пустой, ручка не падает.

import { promises as fs } from "node:fs";
import path from "node:path";
import { snimokFidy, snimokTovar, type SnimokFidy, type SnimokTovar } from "@/contracts/magaziny";

export const FIDY_FILE = "magaziny-fidy.json";
export const TOVARY_FILE = "magaziny-tovary.json";
const DEFAULT_DIR = "/var/lib/remlab-dannye/";

export const snapshotDir = (env: NodeJS.ProcessEnv = process.env): string => env.CATALOG_SNAPSHOT_DIR?.trim() || DEFAULT_DIR;

export type FidySnimok = SnimokFidy;
export type TovarySnimok = {
  snyat: string;
  /** Строки товаров в порядке файла. */
  tovary: SnimokTovar[];
  /** Быстрый поиск по `<mid>_<external_id>`. */
  poId: Map<string, SnimokTovar>;
  /** Сколько строк пропущено как битые. */
  bad: number;
};

type Entry<T> = { key: string; value: T | null };
const cache = new Map<string, Entry<unknown>>();

/** Сбросить кэш (тесты). */
export const resetSnapshotCache = (): void => cache.clear();

async function readCached<T>(file: string, parse: (raw: unknown) => T | null): Promise<T | null> {
  let st;
  try {
    st = await fs.stat(file);
  } catch {
    cache.delete(file);
    return null;
  }
  const key = `${st.size}:${st.mtimeMs}`;
  const hit = cache.get(file);
  if (hit && hit.key === key) return hit.value as T | null;
  let value: T | null = null;
  try {
    value = parse(JSON.parse(await fs.readFile(file, "utf8")));
  } catch {
    value = null;
  }
  cache.set(file, { key, value });
  return value;
}

function parseFidy(raw: unknown): FidySnimok | null {
  const r = snimokFidy.safeParse(raw);
  return r.success ? r.data : null;
}

function parseTovary(raw: unknown): TovarySnimok | null {
  if (!raw || typeof raw !== "object") return null;
  const { snyat, tovary } = raw as { snyat?: unknown; tovary?: unknown };
  if (typeof snyat !== "string" || !Array.isArray(tovary)) return null;
  const rows: SnimokTovar[] = [];
  const poId = new Map<string, SnimokTovar>();
  let bad = 0;
  for (const t of tovary) {
    const r = snimokTovar.safeParse(t);
    if (!r.success) {
      bad += 1;
      continue;
    }
    rows.push(r.data);
    poId.set(idTovara(r.data), r.data);
  }
  return { snyat, tovary: rows, poId, bad };
}

/** id товара наружу = id модели на сайте. */
export const idTovara = (t: Pick<SnimokTovar, "shop_mid" | "external_id">): string => `${t.shop_mid}_${t.external_id}`;

export type Snimki = { fidy: FidySnimok | null; tovary: TovarySnimok | null };

export async function readSnimki(dir: string = snapshotDir()): Promise<Snimki> {
  const [fidy, tovary] = await Promise.all([
    readCached(path.join(dir, FIDY_FILE), parseFidy),
    readCached(path.join(dir, TOVARY_FILE), parseTovary),
  ]);
  return { fidy, tovary };
}
