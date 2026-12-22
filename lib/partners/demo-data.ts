// Живой demo-data.json витрины (план b2b-02/b2b-06): одна загрузка на 5 минут на процесс.
// Нужен серверу, чтобы НЕ верить тексту со страницы: имя варианта и товаров в сигнале менеджеру
// берётся, только если оно есть в данных витрины (иначе любой с ссылкой писал бы менеджеру что угодно).

import { readFile } from "node:fs/promises";
import path from "node:path";
import { trialDemoDir } from "@/lib/trial/config";

export type DemoNames = { variants: Set<string>; items: Set<string> };
type Raw = { variants?: { id?: string; style?: string; style_id?: string; room_id?: string; title?: string; items?: { sku?: { name?: string } }[] }[];
  sets?: unknown; variant_aliases?: Record<string, string> };

/** id стиля витрины для адреса и корзины (demo-16): данные сборки (`style_id`), у старой сборки — по названию стиля. */
export const STYLE_IDS: Record<string, string> = { сканди: "scandi", современный: "modern", минимализм: "minimal", лофт: "loft",
  неоклассика: "neoclassic", джапанди: "japandi" };

/** Стиль и комната опубликованного варианта витрины; устаревший номер — по истории номеров (`variant_aliases`, стиль). */
export function variantKey(raw: Raw | null, variantId: string): { styleId: string; roomId: string } | null {
  const vs = raw?.variants ?? [];
  const sid = (v: NonNullable<Raw["variants"]>[number]) => v.style_id || STYLE_IDS[String(v.style ?? "").trim().toLowerCase()] || "";
  const v = vs.find((x) => x.id === variantId);
  if (v) return { styleId: sid(v), roomId: v.room_id || "living" };
  const st = raw?.variant_aliases?.[variantId];
  const a = st ? vs.find((x) => x.style === st) : undefined;
  return a ? { styleId: sid(a), roomId: a.room_id || "living" } : null;
}

/** Стили витрины в порядке вкладок главной (`index.html:homeModel` — по первому варианту стиля); для порядка строк отчёта (onb-12). */
export function showcaseStyles(raw: Raw | null): string[] {
  const out: string[] = [];
  for (const v of raw?.variants ?? []) {
    const id = v.style_id || STYLE_IDS[String(v.style ?? "").trim().toLowerCase()] || "";
    if (id && !out.includes(id)) out.push(id);
  }
  return out;
}

const TTL_MS = 5 * 60_000;
const cache = new Map<string, { at: number; data: Raw | null }>();

export function absoluteUrl(src: string): string {
  if (/^https?:\/\//.test(src)) return src;
  const base = process.env.APP_URL || "https://remont-lab.online";
  return `${base.replace(/\/$/, "")}${src.startsWith("/") ? "" : "/"}${src}`;
}

/** Файл витрины на диске для пути `/demo/<файл>`: та же папка, что отдаёт Caddy (`./demo` смонтирована и в Caddy, и в app как
 *  `/srv/demo`, `DEMO_DIR`). Не `/demo/…`, абсолютный адрес или выход из папки (`..`) — null: только запрос. */
export function localDemoPath(src: string, env = process.env): string | null {
  if (!src.startsWith("/demo/")) return null;
  const dir = path.resolve(trialDemoDir(env));
  let rel: string;
  try {
    rel = decodeURIComponent(src.slice("/demo/".length).split(/[?#]/)[0] ?? "");
  } catch {
    return null;
  }
  const p = path.resolve(dir, rel);
  return p.startsWith(dir + path.sep) ? p : null;
}

async function cached(key: string, now: number, read: () => Promise<Raw | null>): Promise<Raw | null> {
  const hit = cache.get(key);
  if (hit && now - hit.at < TTL_MS) return hit.data;
  const data = await read().catch(() => null);
  // неудачу помним 30 секунд, а не 5 минут: одна осечка витрины не должна давать «попробуйте позже» надолго
  cache.set(key, { at: data ? now : now - TTL_MS + 30_000, data });
  return data;
}

/** Витрина по публичному адресу — запросом через Caddy, как её видит браузер (health: проверка пути через Caddy). */
export function fetchDemoRaw(src: string, now = Date.now()): Promise<Raw | null> {
  const url = absoluteUrl(src);
  return cached(url, now, async () => {
    const r = await fetch(url, { signal: AbortSignal.timeout(8_000) });
    return r.ok ? ((await r.json()) as Raw) : null;
  });
}

/** Данные витрины: `/demo/…` есть на диске (`DEMO_DIR`) — читаем файл (без запроса к себе через интернет; на закрытом стенде
 *  иначе не дойти), файла нет — запрос по публичному адресу, как раньше. Файл есть, но битый — null (честный «нет данных»). */
export async function loadDemoRaw(src: string, now = Date.now()): Promise<Raw | null> {
  const file = localDemoPath(src);
  if (file) {
    const key = `file:${file}`;
    const hit = cache.get(key);
    if (hit && now - hit.at < TTL_MS) return hit.data;
    let text: string | null;
    try {
      text = await readFile(file, "utf8");
    } catch (e) {
      text = (e as NodeJS.ErrnoException).code === "ENOENT" ? null : ""; // нет файла — запрос; не читается — «нет данных»
    }
    if (text !== null) return cached(key, now, async () => (text ? (JSON.parse(text) as Raw) : null));
  }
  return fetchDemoRaw(src, now);
}

const norm = (s: string) => s.trim().toLowerCase();

export function demoNames(raw: Raw | null): DemoNames | null {
  if (!raw?.variants) return null;
  const variants = new Set<string>();
  const items = new Set<string>();
  for (const v of raw.variants) {
    for (const t of [v.style, v.title]) if (t) variants.add(norm(t));
    for (const it of v.items ?? []) if (it.sku?.name) items.add(norm(it.sku.name));
  }
  // замены берутся из лент товаров (`sets`/`feeds`): собираем все имена, что встречаются в данных
  const walk = (x: unknown): void => {
    if (Array.isArray(x)) x.forEach(walk);
    else if (x && typeof x === "object") {
      const o = x as Record<string, unknown>;
      if (typeof o.name === "string" && (o.price !== undefined || o.url !== undefined)) items.add(norm(o.name));
      Object.values(o).forEach(walk);
    }
  };
  walk(raw);
  return { variants, items };
}

/** Оставить только то, что есть в данных витрины. Нет данных — текста нет вовсе (сумма остаётся). */
export function keepKnown(names: DemoNames | null, variant?: string, items?: string[]): { variant?: string; items?: string[] } {
  if (!names) return { variant: undefined, items: undefined };
  return {
    variant: variant && names.variants.has(norm(variant)) ? variant : undefined,
    items: (items ?? []).filter((n) => names.items.has(norm(n))).slice(0, 10),
  };
}
