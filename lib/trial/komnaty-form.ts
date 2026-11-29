// Экран Э2 «таблица комнат» (план try-skvoznoy-02, С1): значения клеток для полей ввода и журнал правок руками «было → стало» для «Далее».
// Без React — проверяется юнит-тестом. Адрес клетки: `<n>:<поле>` строки таблицы или `obshchaya:ploshchad` (у общей — только площадь).

import { KOMNATY_POLYA, type TrialKomnatyDoc, type TrialKomnatyPravka } from "@/contracts/trial";
import type { TrialLang } from "@/lib/trial/i18n";

export type Pole = (typeof KOMNATY_POLYA)[number];
export type CellKey = `${number}:${Pole}` | "obshchaya:ploshchad";
export type Values = Record<string, string>;
export const MAX_VALUE = 10_000;

export const cellKey = (stroka: number | "obshchaya", pole: Pole): CellKey => `${stroka}:${pole}` as CellKey;

/** Число для поля ввода: до сотых, без лишних нулей, запятая по-русски. */
export function showNum(v: number | null, lang: TrialLang): string {
  if (v === null || !Number.isFinite(v)) return "";
  const s = String(Math.round(v * 100) / 100);
  return lang === "ru" ? s.replace(".", ",") : s;
}

/** Ввод человека → число; "" → null (стёрто); мусор, ноль и больше 10 000 → "bad". */
export function readNum(s: string): number | null | "bad" {
  const t = s.trim().replace(/\s+/g, "").replace(",", ".");
  if (!t) return null;
  if (!/^\d+(\.\d+)?$/.test(t)) return "bad";
  const v = Number(t);
  return v > 0 && v <= MAX_VALUE ? v : "bad";
}

/** Все клетки документа: адрес и исходное число. */
export function cellsOf(doc: TrialKomnatyDoc): { key: CellKey; stroka: number | "obshchaya"; pole: Pole; v: number | null }[] {
  const out: { key: CellKey; stroka: number | "obshchaya"; pole: Pole; v: number | null }[] = [];
  for (const r of doc.rows) for (const p of KOMNATY_POLYA) out.push({ key: cellKey(r.n, p), stroka: r.n, pole: p, v: r.cells[p].v });
  out.push({ key: "obshchaya:ploshchad", stroka: "obshchaya", pole: "ploshchad", v: doc.total.cell.v });
  return out;
}

/** Пометки жёлтых клеток строки для строки под ней: «Столбец: причина»; одна причина у нескольких клеток (правило «длина × ширина ≠ площади»
 *  красит всю строку, TG 2352) — один раз и без столбца, чтобы на телефоне поместилось в строку. Столбец не пишем и у одноклеточной строки (общая). */
export function whyItems(items: [string, { yellow: boolean; why: string | null }][]): string[] {
  const ys = items.filter(([, c]) => c.yellow && c.why);
  const count = new Map<string, number>();
  for (const [, c] of ys) count.set(c.why!, (count.get(c.why!) ?? 0) + 1);
  const out: string[] = [];
  for (const [col, c] of ys) {
    const w = c.why!;
    const s = count.get(w)! > 1 || items.length === 1 ? w : `${col}: ${w}`;
    if (!out.includes(s)) out.push(s);
  }
  return out;
}

export const initialValues = (doc: TrialKomnatyDoc, lang: TrialLang): Values =>
  Object.fromEntries(cellsOf(doc).map((c) => [c.key, showNum(c.v, lang)]));

const same = (a: number | null, b: number | null) => (a === null || b === null ? a === b : Math.abs(a - b) < 0.005);

/** Журнал правок для «Далее»: только изменённые клетки, было — число таблицы, стало — ввод (null — стёрто). Кривое число → его адрес. */
export function buildPravki(doc: TrialKomnatyDoc, values: Values, times: Record<string, string>, now: () => string = () => new Date().toISOString()):
  { ok: true; pravki: TrialKomnatyPravka[] } | { ok: false; bad: CellKey } {
  const pravki: TrialKomnatyPravka[] = [];
  for (const c of cellsOf(doc)) {
    const raw = values[c.key];
    if (raw === undefined) continue;
    const v = readNum(raw);
    if (v === "bad") return { ok: false, bad: c.key };
    if (same(v, c.v)) continue;
    pravki.push({ stroka: c.stroka, pole: c.pole, bylo: c.v, stalo: v, vremya: times[c.key] ?? now() });
  }
  return { ok: true, pravki };
}
