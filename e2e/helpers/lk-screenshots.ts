// Z3483 (план Астры, задача 142, О10): снятие кадров кабинета. Имя кадра всегда несёт ЭКРАН, СОСТОЯНИЕ, РОЛЬ, ЯЗЫК и ШИРИНУ — по имени файла видно, что на нём снято,
// и одинаковые кадры разных наборов не затирают друг друга. Экран и роль берутся из реестра `e2e/fixtures/lk-screens.json` (Z3049, п. 136): неизвестный экран
// и роль, которой на этом экране нет, — ошибка до съёмки, а не молча «не тот» файл.
//
// Имя: `<экран>__<состояние>__<роль>__<язык>__w<ширина>.png`, например `m4__fid__owner__ru__w375.png`. Разделитель — два подчёркивания: в роли одно (`company_admin`),
// в состоянии дефисы (`pusto-tovarov`), поэтому имя разбирается обратно без догадок (`razobratKadr`).
// Ширины — по п. 5.4 брифа: четыре основные (375, 768, 1600, 1920) и дополнительные 1280 (переход от узкой рамки к широкой) и 2560 (ранее проверявшиеся макеты).
// Файл не знает про сервер и браузер: страница приходит снаружи (`PageLike` — то, что нужно от Playwright `Page`), поэтому помощник проверяется без браузера.
import { mkdirSync, readFileSync } from "node:fs";
import path from "node:path";

/** Четыре основные ширины кадра. */
export const LK_WIDTHS = [375, 768, 1600, 1920] as const;
/** Дополнительные: 1280 и 2560. */
export const LK_EXTRA_WIDTHS = [1280, 2560] as const;
export const LK_LANGS = ["ru", "en"] as const;

export type LkLang = (typeof LK_LANGS)[number];

export type Kadr = {
  /** `id` экрана из реестра, например `m4`. */
  ekran: string;
  /** Состояние экрана латиницей через дефис, например `fid`, `pusto-tovarov`. */
  sostoyanie: string;
  /** Роль из реестра, например `owner`. */
  rol: string;
  yazyk: LkLang;
  shirina: number;
};

/** То, что нужно от страницы Playwright: размер окна и снимок. Настоящий `Page` подходит. */
export type PageLike = {
  setViewportSize(size: { width: number; height: number }): Promise<void>;
  screenshot(options: { path: string; fullPage?: boolean }): Promise<unknown>;
};

type Reestr = { roli: string[]; ekrany: { id: string; roli: string[] }[] };
const REESTR = "e2e/fixtures/lk-screens.json";
const reestr = (): Reestr => JSON.parse(readFileSync(path.resolve(process.cwd(), REESTR), "utf8")) as Reestr;

const STATE_RE = /^[a-z0-9]+(-[a-z0-9]+)*$/;
const SEP = "__";
const ALL_WIDTHS: readonly number[] = [...LK_WIDTHS, ...LK_EXTRA_WIDTHS];

/** Список нарушений кадра; пустой — кадр годен. */
export function kadrOshibki(k: Kadr): string[] {
  const o: string[] = [];
  const r = reestr();
  const e = r.ekrany.find((x) => x.id === k.ekran);
  if (!e) o.push(`экрана «${k.ekran}» нет в реестре`);
  if (!STATE_RE.test(k.sostoyanie)) o.push(`состояние «${k.sostoyanie}»: только a–z, 0–9 и дефис между словами`);
  if (!r.roli.includes(k.rol)) o.push(`роли «${k.rol}» нет в реестре`);
  else if (e && !e.roli.includes(k.rol)) o.push(`роль «${k.rol}» не видит экран «${k.ekran}»`);
  if (!(LK_LANGS as readonly string[]).includes(k.yazyk)) o.push(`язык «${k.yazyk}»: ru или en`);
  if (!ALL_WIDTHS.includes(k.shirina)) o.push(`ширина ${k.shirina}: одна из ${ALL_WIDTHS.join(", ")}`);
  return o;
}

/** Имя файла кадра. Годится только годный кадр — иначе ошибка со всем списком нарушений. */
export function kadrName(k: Kadr): string {
  const o = kadrOshibki(k);
  if (o.length) throw new Error(`кадр не годен: ${o.join("; ")}`);
  return [k.ekran, k.sostoyanie, k.rol, k.yazyk, `w${k.shirina}`].join(SEP) + ".png";
}

/** Обратно: из имени файла (с папкой или без) — кадр. Чужое имя — ошибка. */
export function razobratKadr(file: string): Kadr {
  const base = path.basename(file);
  const m = /^(.+)\.png$/.exec(base);
  const parts = m ? m[1]!.split(SEP) : [];
  const w = /^w(\d+)$/.exec(parts[4] ?? "");
  if (parts.length !== 5 || !w) throw new Error(`имя «${base}» не вида экран${SEP}состояние${SEP}роль${SEP}язык${SEP}wширина.png`);
  const k = { ekran: parts[0]!, sostoyanie: parts[1]!, rol: parts[2]!, yazyk: parts[3] as LkLang, shirina: Number(w[1]) };
  const o = kadrOshibki(k);
  if (o.length) throw new Error(`имя «${base}» не годно: ${o.join("; ")}`);
  return k;
}

/** Высота окна под ширину: телефон и планшет — настоящие размеры, ПК — 900. Кадр снимается во всю длину страницы, высота нужна только для запросов `vh`. */
export const viewportOf = (shirina: number): { width: number; height: number } => ({ width: shirina, height: shirina <= 375 ? 667 : shirina <= 768 ? 1024 : 900 });

/** Снять кадр: окно нужной ширины, снимок во всю страницу в `dir/<имя>`. Возвращает путь файла. Страницу и вход готовит вызывающий. */
export async function snyatKadr(page: PageLike, dir: string, k: Kadr): Promise<string> {
  const file = path.join(dir, kadrName(k)); // имя проверено до того, как тронуты окно и диск
  mkdirSync(dir, { recursive: true });
  await page.setViewportSize(viewportOf(k.shirina));
  await page.screenshot({ path: file, fullPage: true });
  return file;
}

/** Весь набор имён одного состояния: каждая роль экрана × выбранные ширины, на одном языке. Порядок — роли как в реестре, затем ширины. */
export function naborKadrov(ekran: string, sostoyanie: string, yazyk: LkLang, shiriny: readonly number[] = LK_WIDTHS): Kadr[] {
  const e = reestr().ekrany.find((x) => x.id === ekran);
  if (!e) throw new Error(`экрана «${ekran}» нет в реестре`);
  return e.roli.flatMap((rol) => shiriny.map((shirina) => ({ ekran, sostoyanie, rol, yazyk, shirina })));
}
