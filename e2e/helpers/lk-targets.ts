// Z3858 (план Астры, задача 144, О10 «Приёмка, CI и наблюдаемость»): контроль целей нажатия кабинета. Кнопки и ссылки меньше 44 px по ширине или по высоте
// на телефоне (375) и планшете (768) попадают в ОТЧЁТ — со своим видом, названием, размером и местом, а не пропадают молча. Правило 44×44 — общее для кабинета
// (`components/lk/ui/Button.tsx`: «цель не меньше 44 на любом экране»; карта компонентов К1). На ПК (1600, 1920) цели не мерятся: там мышь.
// Имя файла отчёта строится из имени кадра (`lk-screenshots.ts`, Z3483) — `<экран>__<состояние>__<роль>__<язык>__w<ширина>.celi.json` лежит РЯДОМ с кадром того же состояния;
// неизвестный экран, роль без права на экран, чужая ширина — ошибка до того, как тронуты окно и диск.
// Что НЕ мерится (считается отдельно и видно в отчёте, чтобы «пропущено» не выглядело как «годно»): скрытое (display none, visibility hidden, hidden/inert, нулевой размер),
// недоступное (disabled, aria-disabled — нажать нельзя), вынесенное за край страницы (ссылка «к содержимому», уведённая влево).
// Ссылка внутри строки текста (рядом с ней есть слова) — в отчёте, но с пометкой `vTekste`: для неё действует исключение «ссылка в тексте»; в `narusheniya` она не входит.
// Файл не знает про сервер: страница приходит снаружи (`CeliPage` — то, что нужно от Playwright `Page`), поэтому сама проверка проверяется на готовой разметке.
import { mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";
import { kadrName, viewportOf, type Kadr } from "./lk-screenshots";

/** Наименьшая допустимая сторона цели нажатия, px. */
export const MIN_CEL = 44;
/** Допуск на дробные размеры (масштаб страницы): 43,96 ещё не «меньше 44», 43,9 — уже. */
export const EPS_CEL = 0.05;
/** Ширины, на которых цели мерятся: телефон и планшет. */
export const CEL_WIDTHS = [375, 768] as const;

export type CelVid = "knopka" | "ssylka";
export type MaloPo = "shirina" | "vysota" | "obe";

/** Одна цель на странице: вид, название (то, что слышит диктор), размер и место на странице. */
export type Cel = {
  vid: CelVid;
  /** `aria-label`, иначе текст, иначе `value`/`title`/`alt`; пусто — «без названия» (это отдельная беда, и она видна в отчёте). */
  nazvanie: string;
  w: number;
  h: number;
  x: number;
  y: number;
  /** Ссылка среди слов предложения: на неё распространяется исключение WCAG 2.5.8 «в строке текста». */
  vTekste: boolean;
  /** Начало разметки элемента — чтобы найти его в коде. */
  html: string;
};

export type MalayaCel = Cel & { malo: MaloPo };

export type Propushcheno = { skryto: number; otklyucheno: number; vneStranicy: number };
export type SyroeIzmerenie = { celi: Cel[]; propushcheno: Propushcheno };

export type OtchetCelej = {
  /** Кадр, к которому относится отчёт (экран, состояние, роль, язык, ширина); `null` — отчёт не привязан к кадру. */
  kadr: Kadr | null;
  shirina: number;
  min: number;
  /** Сколько целей померено (без пропущенных). */
  vsego: number;
  malye: MalayaCel[];
  /** Малые без ссылок «в тексте» — то, что нужно чинить. */
  narusheniya: MalayaCel[];
  propushcheno: Propushcheno;
};

/** То, что нужно от страницы Playwright для контроля целей. Настоящий `Page` подходит. */
export type CeliPage = {
  setViewportSize(size: { width: number; height: number }): Promise<void>;
  evaluate<R>(pageFunction: () => R | Promise<R>): Promise<R>;
};

/**
 * Собрать цели на странице. Выполняется В БРАУЗЕРЕ (`page.evaluate`), поэтому самодостаточна: ничего снаружи не использует.
 * Цели — ссылки с адресом, кнопки, роли button/link и кнопочные `input`.
 */
export function sobratCeliVBrauzere(): SyroeIzmerenie {
  const SEL = 'a[href], button, [role="button"], [role="link"], input[type="button"], input[type="submit"], input[type="reset"]';
  const round = (n: number): number => Math.round(n * 10) / 10;
  const celi: Cel[] = [];
  const propushcheno = { skryto: 0, otklyucheno: 0, vneStranicy: 0 };
  for (const el of Array.from(document.querySelectorAll<HTMLElement>(SEL))) {
    const st = getComputedStyle(el);
    const r = el.getBoundingClientRect();
    if (el.closest("[hidden], [inert]") || st.display === "none" || st.visibility === "hidden" || r.width <= 0 || r.height <= 0) { propushcheno.skryto++; continue; }
    if ((el as HTMLButtonElement).disabled || el.getAttribute("aria-disabled") === "true") { propushcheno.otklyucheno++; continue; }
    const x = r.left + window.scrollX;
    const y = r.top + window.scrollY;
    if (x + r.width <= 0 || y + r.height <= 0) { propushcheno.vneStranicy++; continue; }
    const nazvanie = (el.getAttribute("aria-label") || el.innerText || el.textContent || (el as HTMLInputElement).value || el.getAttribute("title") || el.querySelector("img[alt]")?.getAttribute("alt") || "")
      .replace(/\s+/g, " ").trim().slice(0, 60);
    const ssylka = el.tagName === "A" || el.getAttribute("role") === "link";
    celi.push({
      vid: ssylka ? "ssylka" : "knopka",
      nazvanie: nazvanie === "" ? "без названия" : nazvanie,
      w: round(r.width),
      h: round(r.height),
      x: round(x),
      y: round(y),
      vTekste: el.tagName === "A" && Array.from(el.parentNode?.childNodes ?? []).some((n) => n.nodeType === 3 && (n.textContent ?? "").trim() !== ""),
      html: el.outerHTML.slice(0, 100),
    });
  }
  return { celi, propushcheno };
}

/** Чем цель мала: шириной, высотой или обеими сторонами; `null` — цель годна. */
export function maloPo(c: { w: number; h: number }, min: number = MIN_CEL): MaloPo | null {
  const w = c.w < min - EPS_CEL;
  const h = c.h < min - EPS_CEL;
  return w && h ? "obe" : w ? "shirina" : h ? "vysota" : null;
}

/** Отчёт по измеренным целям одной ширины. Чистая функция: порядок целей — как на странице (сверху вниз, слева направо), малые сохраняют этот порядок. */
export function sostavitOtchet(izm: SyroeIzmerenie, shirina: number, kadr: Kadr | null = null, min: number = MIN_CEL): OtchetCelej {
  const malye: MalayaCel[] = [];
  for (const c of izm.celi) {
    const m = maloPo(c, min);
    if (m) malye.push({ ...c, malo: m });
  }
  return { kadr, shirina, min, vsego: izm.celi.length, malye, narusheniya: malye.filter((c) => !c.vTekste), propushcheno: izm.propushcheno };
}

const SIDE: Record<MaloPo, string> = { shirina: "узка", vysota: "низка", obe: "мала и по ширине, и по высоте" };

/** Отчёт словами — для лога и сдачи: по строке на каждую малую цель. */
export function otchetText(o: OtchetCelej): string {
  const head = `${o.shirina}: малых целей ${o.malye.length} из ${o.vsego} (меньше ${o.min}), из них вне строки текста ${o.narusheniya.length}`
    + `; пропущено: скрытых ${o.propushcheno.skryto}, недоступных ${o.propushcheno.otklyucheno}, за краем ${o.propushcheno.vneStranicy}`;
  const lines = o.malye.map((c) => `  ${c.vid === "knopka" ? "кнопка" : "ссылка"} «${c.nazvanie}» ${c.w}×${c.h} — ${SIDE[c.malo]}${c.vTekste ? " (в строке текста)" : ""}; место ${c.x},${c.y}`);
  return [head, ...lines].join("\n");
}

/** Имя файла отчёта: имя кадра того же состояния с `.celi.json` вместо `.png`. Проверяет кадр по реестру так же, как `kadrName`. */
export const otchetName = (k: Kadr): string => kadrName(k).replace(/\.png$/, ".celi.json");

/** Измерить цели на странице как она есть сейчас (окно не трогает). */
export async function izmeritCeli(page: CeliPage): Promise<SyroeIzmerenie> {
  return page.evaluate(sobratCeliVBrauzere);
}

/**
 * Контроль целей одного состояния: для каждой ширины — окно нужного размера, измерение, отчёт в `dir/<имя кадра>.celi.json`.
 * Кадр `k` задаёт экран, состояние, роль и язык; его ширина игнорируется (берутся `shiriny`, по умолчанию 375 и 768). Страницу и вход готовит вызывающий.
 * Все имена проверяются ДО первого изменения окна и диска. Возвращает отчёты в порядке ширин; решение «падать ли» — за вызывающим (`narusheniya`).
 */
export async function kontrolCelej(page: CeliPage, dir: string, k: Omit<Kadr, "shirina">, shiriny: readonly number[] = CEL_WIDTHS): Promise<OtchetCelej[]> {
  const names = shiriny.map((shirina) => ({ kadr: { ...k, shirina }, file: path.join(dir, otchetName({ ...k, shirina })) }));
  mkdirSync(dir, { recursive: true });
  const out: OtchetCelej[] = [];
  for (const { kadr, file } of names) {
    await page.setViewportSize(viewportOf(kadr.shirina));
    const o = sostavitOtchet(await izmeritCeli(page), kadr.shirina, kadr);
    writeFileSync(file, JSON.stringify(o, null, 2) + "\n");
    out.push(o);
  }
  return out;
}

/** Строки-нарушения всех отчётов для сообщения об ошибке; пусто — все цели (вне строки текста) годны. */
export const narusheniyaCelej = (otchety: readonly OtchetCelej[]): string[] =>
  otchety.flatMap((o) => o.narusheniya.map((c) => `${o.shirina}: ${c.vid === "knopka" ? "кнопка" : "ссылка"} «${c.nazvanie}» ${c.w}×${c.h} — ${SIDE[c.malo]}`));
