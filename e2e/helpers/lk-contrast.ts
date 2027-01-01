// Z3859 (план Астры, задача 145, О10): контроль контраста кабинета — пункты 6 и 7 чек-листа экрана (otvet.md § 5.5):
//   6. контраст текста не ниже 4,5:1; крупного текста и значков — от 3:1; отключённых элементов — от 3:1;
//   7. видимый фокус от 2 px с достаточным контрастом (берём 3:1 — как для значков).
// Четыре вида замера: «обычный» (4,5), «крупный» (3), «отключённый» (3), «фокус» (кольцо ≥ 2 px и ≥ 3).
//
// Устройство. В браузере только СБОР (`snyatTekst`, `snyatFokus`): цвета приводятся к rgba через canvas — он понимает любой цвет CSS, в том числе `oklch(...)`,
// в которых Tailwind 4 отдаёт палитру, — плюс размер, толщина, цепочка фонов вверх до первого непрозрачного. Вся МАТЕМАТИКА — здесь, в Node, чистыми функциями:
// они проверяются без браузера (e2e/lk-contrast.spec.ts). Страница приходит снаружи (`Page`), сервер не нужен.
//
// Чего помощник не делает намеренно: фон-картинку или градиент не угадывает — элемент идёт в «пропуски» с причиной (человек смотрит сам, п. 14 чек-листа);
// прозрачность предка считается только для цвета текста, как в axe; значки и границы полей — отдельная задача.
import type { Page } from "@playwright/test";

/** Цвет: r, g, b — 0…255; a — 0…1. */
export type Rgba = readonly [number, number, number, number];

export type Vid = "обычный" | "крупный" | "отключённый" | "фокус";
/** Нормы, п. 6 и 7 чек-листа. */
export const NORMA: Readonly<Record<Vid, number>> = { обычный: 4.5, крупный: 3, отключённый: 3, фокус: 3 };
/** Кольцо фокуса — от 2 px, п. 7. */
export const FOKUS_MIN_PX = 2;

export type Zamer = {
  vid: Vid;
  /** Отношение яркостей, как есть (не округлено). Для фокуса без кольца — 0. */
  koeff: number;
  norma: number;
  ok: boolean;
  tekst: string;
  gde: string;
  /** Для текста: размер, px. */
  px?: number;
  ves?: number;
  /** Для текста: цвет текста (с учётом прозрачности) и фон, `#rrggbb` — чтобы по отчёту было видно, что с чем сравнивали. Для фокуса: цвет кольца и фон под ним. */
  cvet?: string;
  fon?: string;
  /** Для фокуса: чем нарисовано кольцо и какой оно толщины. */
  kolco?: string;
};
export type Propusk = { gde: string; tekst: string; prichina: string };
export type Itog = { zamery: Zamer[]; propuski: Propusk[] };

// ───────────── чистая математика ─────────────

const lin = (c: number): number => {
  const s = c / 255;
  return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
};
/** Относительная яркость по WCAG 2.x. */
export const luminance = (c: Rgba): number => 0.2126 * lin(c[0]) + 0.7152 * lin(c[1]) + 0.0722 * lin(c[2]);

/** Отношение яркостей двух цветов (оба считаются непрозрачными). От 1 до 21. */
export function contrastRatio(a: Rgba, b: Rgba): number {
  const x = luminance(a);
  const y = luminance(b);
  return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
}

/** Цвет `top` поверх `under`. */
export function nalozhit(top: Rgba, under: Rgba): Rgba {
  const a = top[3] + under[3] * (1 - top[3]);
  if (a <= 0) return [0, 0, 0, 0];
  const ch = (i: 0 | 1 | 2) => (top[i] * top[3] + under[i] * under[3] * (1 - top[3])) / a;
  return [ch(0), ch(1), ch(2), a];
}

/** Итоговый фон из слоёв «от ближнего к дальнему»; под ними — белый холст страницы. */
export function fonIz(sloi: readonly Rgba[]): Rgba {
  let acc: Rgba = [255, 255, 255, 1];
  for (let i = sloi.length - 1; i >= 0; i--) acc = nalozhit(sloi[i]!, acc);
  return acc;
}

/** Крупный текст (WCAG): от 24 px, либо от 14 pt (≈18,66 px) жирным (от 700). */
export const krupnyj = (px: number, ves: number): boolean => px >= 24 || (px >= 18.66 && ves >= 700);

export function vidTeksta(px: number, ves: number, otkl: boolean): Vid {
  return otkl ? "отключённый" : krupnyj(px, ves) ? "крупный" : "обычный";
}

export type Ten = { cvet: string; x: number; y: number; razmyt: number; rasshirenie: number; vnutr: boolean };

/** Делит строку по запятым и пробелам на верхнем уровне скобок (в `rgb(1, 2, 3)` и `oklch(0.3 0 0 / 50%)` не режет). */
function delit(s: string, razd: RegExp): string[] {
  const out: string[] = [];
  let glub = 0;
  let cur = "";
  for (const ch of s) {
    if (ch === "(") glub++;
    if (ch === ")") glub--;
    if (glub === 0 && razd.test(ch)) {
      if (cur.trim()) out.push(cur.trim());
      cur = "";
    } else cur += ch;
  }
  if (cur.trim()) out.push(cur.trim());
  return out;
}

/** Разбор вычисленного `box-shadow` (браузер отдаёт цвет, затем четыре длины): несколько теней через запятую, `none` — пусто. */
export function razborTeni(css: string): Ten[] {
  if (!css || css.trim() === "none") return [];
  return delit(css, /,/).map((t) => {
    const toks = delit(t, /\s/);
    const dlina = (x: string) => /^-?[\d.]+(px)?$/.test(x);
    const cvet = toks.find((x) => x !== "inset" && !dlina(x)) ?? "transparent";
    const n = toks.filter(dlina).map((x) => parseFloat(x));
    return { cvet, x: n[0] ?? 0, y: n[1] ?? 0, razmyt: n[2] ?? 0, rasshirenie: n[3] ?? 0, vnutr: toks.includes("inset") };
  });
}

const okrugl = (x: number) => Math.round(x * 100) / 100;
/** `#rrggbb` (прозрачность уже учтена вызывающим). */
export const hexOf = (c: Rgba): string => "#" + [c[0], c[1], c[2]].map((x) => Math.round(x).toString(16).padStart(2, "0")).join("");

/** Строки нарушений для отчёта и сообщения об ошибке; пусто — всё в норме. */
export function narusheniya(zamery: readonly Zamer[]): string[] {
  return zamery
    .filter((z) => !z.ok)
    .map((z) => {
      const kak = z.vid === "фокус" ? `кольцо: ${z.kolco ?? "нет"}, ${okrugl(z.koeff)}:1 (нужно ≥ ${z.norma}:1 и ≥ ${FOKUS_MIN_PX} px)` : `${okrugl(z.koeff)}:1 < ${z.norma}:1`;
      const cveta = z.cvet && z.fon ? ` [${z.cvet} на ${z.fon}]` : "";
      return `[${z.vid}] «${z.tekst}» (${z.gde}): ${kak}${cveta}`;
    });
}

/** Сколько замеров каждого вида и сколько из них не прошло — для отчёта. */
export function svodka(zamery: readonly Zamer[]): Record<Vid, { vsego: number; ploho: number }> {
  const s: Record<Vid, { vsego: number; ploho: number }> = { обычный: { vsego: 0, ploho: 0 }, крупный: { vsego: 0, ploho: 0 }, отключённый: { vsego: 0, ploho: 0 }, фокус: { vsego: 0, ploho: 0 } };
  for (const z of zamery) {
    s[z.vid].vsego++;
    if (!z.ok) s[z.vid].ploho++;
  }
  return s;
}

// ───────────── сбор в браузере ─────────────

type Sloi = { sloi: [number, number, number, number][]; kartinka: boolean };
type SyryoeTeksta = { tekst: string; gde: string; px: number; ves: number; otkl: boolean; fg: [number, number, number, number]; prozr: number } & Sloi;
/** Что нарисовано у элемента (или у его ближайших предков), чего не было до фокуса. */
type KandidatKoltsa = {
  na: "sam" | "predok";
  outlineStyle: string;
  outlineWidth: number;
  outlineOffset: number;
  outlineColor: [number, number, number, number];
  boxShadow: string;
  /** Слои фона у родителя (на нём лежит кольцо снаружи) и у самого элемента (на нём — кольцо внутри и контур с отрицательным отступом). */
  fonRod: Sloi;
  fonSvoj: Sloi;
};
type SyryoeFokusa = { kluch: string; tekst: string; gde: string; chuzhoj: boolean; kandidaty: KandidatKoltsa[] };

/** Выполняется В БРАУЗЕРЕ (сериализуется целиком — ничего снаружи не использует). */
function snyatTekst(): { syrye: SyryoeTeksta[] } {
  const cv = document.createElement("canvas");
  cv.width = 1;
  cv.height = 1;
  const cx = cv.getContext("2d", { willReadFrequently: true })!;
  const rgba = (css: string): [number, number, number, number] => {
    cx.clearRect(0, 0, 1, 1);
    cx.fillStyle = "#000";
    cx.fillStyle = css;
    cx.fillRect(0, 0, 1, 1);
    const d = cx.getImageData(0, 0, 1, 1).data;
    return [d[0]!, d[1]!, d[2]!, Math.round((d[3]! / 255) * 1000) / 1000];
  };
  const sloiOt = (start: Element | null): Sloi => {
    const sloi: [number, number, number, number][] = [];
    let kartinka = false;
    for (let el = start; el; el = el.parentElement) {
      const cs = getComputedStyle(el);
      if (cs.backgroundImage !== "none") {
        kartinka = true;
        break;
      }
      const c = rgba(cs.backgroundColor);
      if (c[3] > 0) {
        sloi.push(c);
        if (c[3] >= 0.999) break;
      }
    }
    return { sloi, kartinka };
  };
  const gdeOt = (el: Element): string => {
    const kl = (el.getAttribute("class") ?? "").split(/\s+/).filter(Boolean).slice(0, 2).join(".");
    return (el.tagName.toLowerCase() + (el.id ? `#${el.id}` : "") + (kl ? `.${kl}` : "")).slice(0, 70);
  };
  const out: SyryoeTeksta[] = [];
  for (const el of Array.from(document.body.querySelectorAll("*"))) {
    const tag = el.tagName.toLowerCase();
    if (["script", "style", "noscript", "option", "optgroup", "head", "title", "meta", "link", "template"].includes(tag) || el.closest("svg, nextjs-portal, #__next-route-announcer__")) continue;
    let tekst = "";
    let cssCvet = "";
    const cs = getComputedStyle(el);
    if (tag === "input" || tag === "textarea") {
      const inp = el as HTMLInputElement;
      if (["checkbox", "radio", "hidden", "file", "range", "color", "image"].includes(inp.type)) continue;
      if (inp.value) {
        tekst = inp.value;
        cssCvet = cs.color;
      } else if (inp.placeholder) {
        tekst = inp.placeholder;
        cssCvet = getComputedStyle(el, "::placeholder").color;
      }
    } else if (tag === "select") {
      tekst = (el as HTMLSelectElement).selectedOptions[0]?.text ?? "";
      cssCvet = cs.color;
    } else {
      tekst = Array.from(el.childNodes)
        .filter((n) => n.nodeType === 3)
        .map((n) => n.textContent ?? "")
        .join(" ")
        .replace(/\s+/g, " ")
        .trim();
      cssCvet = cs.color;
    }
    if (!tekst) continue;
    const r = el.getBoundingClientRect();
    if (cs.visibility !== "visible" || r.width < 3 || r.height < 3 || r.right <= 0 || r.bottom <= 0) continue; // скрытое и «только для чтения с экрана»
    let prozr = 1;
    for (let e: Element | null = el; e; e = e.parentElement) prozr *= parseFloat(getComputedStyle(e).opacity);
    if (prozr < 0.01) continue;
    const label = el.closest("label") as HTMLLabelElement | null;
    const otkl = !!el.closest("[disabled], :disabled, [aria-disabled='true'], fieldset:disabled") || !!label?.control?.matches(":disabled");
    out.push({ tekst: tekst.slice(0, 40), gde: gdeOt(el), px: parseFloat(cs.fontSize), ves: parseInt(cs.fontWeight, 10) || 400, otkl, fg: rgba(cssCvet), prozr, ...sloiOt(el) });
  }
  return { syrye: out };
}

type SostoyanieKolec = WeakMap<Element, string>;

/** Выполняется В БРАУЗЕРЕ: ждёт, пока страница «устоится» после фокуса — два кадра (React успевает применить состояние `isFocusWithin`) и конец плавных переходов
 *  (у нашего Input кольцо проявляется `transition-shadow 100ms`, а по ходу перехода цвет «промежуточный» и контраст ложно низкий). Бесконечные анимации (крутилки) не ждём; не дольше секунды. */
async function dozhdatsyaPokoya(): Promise<void> {
  const kadr = () => new Promise<void>((r) => requestAnimationFrame(() => r()));
  await kadr();
  await kadr();
  const nachalo = Date.now();
  while (Date.now() - nachalo < 1000) {
    const idut = document.getAnimations().filter((x) => x.playState === "running" && x.effect?.getTiming().iterations !== Infinity);
    if (!idut.length) break;
    await Promise.all(idut.map((x) => x.finished.catch(() => undefined)));
    await kadr();
  }
}

/** Выполняется В БРАУЗЕРЕ, ДО первого Tab: запоминает у каждого элемента контур и тень. Кольцом фокуса считается только то, что отличается от этого снимка, — постоянная рамка или тень карточки кольцом не прикидывается. */
function zapomnitKoltsa(): void {
  const wm: SostoyanieKolec = new WeakMap();
  for (const e of Array.from(document.querySelectorAll("*"))) {
    const c = getComputedStyle(e);
    wm.set(e, [c.outlineStyle, c.outlineWidth, c.outlineColor, c.outlineOffset, c.boxShadow].join("|"));
  }
  (window as unknown as Record<string, SostoyanieKolec>)["__lkKontrastDoFokusa"] = wm;
}

/** Выполняется В БРАУЗЕРЕ: что нарисовано у элемента, на котором сейчас фокус, и у его ближайших предков (или `null`, если фокус на странице в целом). */
function snyatFokus(): SyryoeFokusa | null {
  const a = document.activeElement as HTMLElement | null;
  if (!a || a === document.body || a === document.documentElement) return null;
  const do_ = (window as unknown as Record<string, SostoyanieKolec | undefined>)["__lkKontrastDoFokusa"];
  const cv = document.createElement("canvas");
  cv.width = 1;
  cv.height = 1;
  const cx = cv.getContext("2d", { willReadFrequently: true })!;
  const rgba = (css: string): [number, number, number, number] => {
    cx.clearRect(0, 0, 1, 1);
    cx.fillStyle = "#000";
    cx.fillStyle = css;
    cx.fillRect(0, 0, 1, 1);
    const d = cx.getImageData(0, 0, 1, 1).data;
    return [d[0]!, d[1]!, d[2]!, Math.round((d[3]! / 255) * 1000) / 1000];
  };
  const sloiOt = (start: Element | null): Sloi => {
    const sloi: [number, number, number, number][] = [];
    let kartinka = false;
    for (let el = start; el; el = el.parentElement) {
      const cs = getComputedStyle(el);
      if (cs.backgroundImage !== "none") {
        kartinka = true;
        break;
      }
      const c = rgba(cs.backgroundColor);
      if (c[3] > 0) {
        sloi.push(c);
        if (c[3] >= 0.999) break;
      }
    }
    return { sloi, kartinka };
  };
  const kl = (a.getAttribute("class") ?? "").split(/\s+/).filter(Boolean).slice(0, 2).join(".");
  const gde = (a.tagName.toLowerCase() + (a.id ? `#${a.id}` : "") + (kl ? `.${kl}` : "")).slice(0, 70);
  const put: string[] = [];
  for (let e: Element | null = a; e && e !== document.documentElement; e = e.parentElement) put.push(`${e.tagName}:${Array.from(e.parentElement?.children ?? []).indexOf(e)}`);
  const tekst = (a.getAttribute("aria-label") || a.textContent || (a as HTMLInputElement).placeholder || a.getAttribute("name") || gde).replace(/\s+/g, " ").trim().slice(0, 40);
  const kandidaty: KandidatKoltsa[] = [];
  let e: Element | null = a;
  // сам элемент и три ближайших предка: кольцо составного поля (`focus-within`) рисуют на обёртке, на самом `<input>` его нет
  for (let i = 0; e && e !== document.body && i <= 3; i++, e = e.parentElement) {
    const cs = getComputedStyle(e);
    const sost = [cs.outlineStyle, cs.outlineWidth, cs.outlineColor, cs.outlineOffset, cs.boxShadow].join("|");
    if (do_?.get(e) === sost) continue; // как до фокуса — это не кольцо фокуса
    const otstup = parseFloat(cs.outlineOffset) || 0;
    kandidaty.push({
      na: i === 0 ? "sam" : "predok",
      outlineStyle: cs.outlineStyle,
      outlineWidth: parseFloat(cs.outlineWidth) || 0,
      outlineOffset: otstup,
      outlineColor: rgba(cs.outlineColor),
      boxShadow: cs.boxShadow,
      fonRod: sloiOt(e.parentElement),
      fonSvoj: sloiOt(e),
    });
  }
  const chuzhoj = a.tagName === "NEXTJS-PORTAL" || !!a.closest("nextjs-portal"); // служебная панель `next dev`, в боевой сборке её нет
  return { kluch: put.join("/"), tekst, gde, chuzhoj, kandidaty };
}

/** Привести цвета CSS (любой формат, в том числе oklch) к rgba. */
export async function cvetaVRgba(page: Page, css: readonly string[]): Promise<Rgba[]> {
  return page.evaluate((spisok) => {
    const cv = document.createElement("canvas");
    cv.width = 1;
    cv.height = 1;
    const cx = cv.getContext("2d", { willReadFrequently: true })!;
    return spisok.map((c): [number, number, number, number] => {
      cx.clearRect(0, 0, 1, 1);
      cx.fillStyle = "#000";
      cx.fillStyle = c;
      cx.fillRect(0, 0, 1, 1);
      const d = cx.getImageData(0, 0, 1, 1).data;
      return [d[0]!, d[1]!, d[2]!, Math.round((d[3]! / 255) * 1000) / 1000];
    });
  }, css);
}

// ───────────── замеры ─────────────

/** Контраст всего видимого текста страницы: обычный, крупный, отключённый. Фон — картинка или градиент — в пропуски. */
export async function izmeritTekst(page: Page): Promise<Itog> {
  const { syrye } = await page.evaluate(snyatTekst);
  const zamery: Zamer[] = [];
  const propuski: Propusk[] = [];
  for (const s of syrye) {
    if (s.kartinka) {
      propuski.push({ gde: s.gde, tekst: s.tekst, prichina: "фон — картинка или градиент: контраст считается глазами" });
      continue;
    }
    const fon = fonIz(s.sloi);
    const fg = nalozhit([s.fg[0], s.fg[1], s.fg[2], s.fg[3] * s.prozr], fon);
    const vid = vidTeksta(s.px, s.ves, s.otkl);
    const koeff = contrastRatio(fg, fon);
    zamery.push({ vid, koeff, norma: NORMA[vid], ok: koeff >= NORMA[vid], tekst: s.tekst, gde: s.gde, px: s.px, ves: s.ves, cvet: hexOf(fg), fon: hexOf(fon) });
  }
  return { zamery, propuski };
}

/**
 * Кольцо фокуса по данным: из контуров и неразмытых теней без сдвига — у самого элемента и у его ближайших предков — берётся подходящее (от 2 px и от 3:1);
 * нет подходящего — самое заметное из имеющихся, а нет никакого — «нет». Контур `auto` (штатное кольцо браузера, рисуется двумя цветами) считается за 2 px.
 */
async function kolcoFokusa(page: Page, s: SyryoeFokusa): Promise<Zamer | Propusk> {
  type Kand = { opisanie: string; shirina: number; cvet: Rgba; fon: Rgba };
  const vse: Kand[] = [];
  const kartinka = { gde: s.gde, tekst: s.tekst, prichina: "под кольцом фокуса картинка или градиент: контраст считается глазами" };
  for (const k of s.kandidaty) {
    const gde = k.na === "predok" ? "на обёртке: " : "";
    if (k.outlineStyle !== "none" && k.outlineStyle !== "hidden" && k.outlineWidth > 0) {
      const sl = k.outlineOffset < 0 ? k.fonSvoj : k.fonRod; // контур с отступом ≥ 0 лежит снаружи — на фоне родителя
      if (sl.kartinka) return kartinka;
      const sh = k.outlineStyle === "auto" ? Math.max(k.outlineWidth, FOKUS_MIN_PX) : k.outlineWidth;
      vse.push({ opisanie: `${gde}outline ${k.outlineWidth}px ${k.outlineStyle}`, shirina: sh, cvet: k.outlineColor, fon: fonIz(sl.sloi) });
    }
    // кольцо-тень: без сдвига и без размытия; наружное лежит на фоне родителя, внутреннее (`ring-inset`) — на фоне самого элемента
    const teni = razborTeni(k.boxShadow).filter((t) => t.x === 0 && t.y === 0 && t.razmyt === 0 && t.rasshirenie > 0);
    const cveta = await cvetaVRgba(page, teni.map((t) => t.cvet));
    for (const [i, t] of teni.entries()) {
      const sl = t.vnutr ? k.fonSvoj : k.fonRod;
      if (sl.kartinka) return kartinka;
      vse.push({ opisanie: `${gde}${t.vnutr ? "тень внутри" : "тень"} ${t.rasshirenie}px`, shirina: t.rasshirenie, cvet: cveta[i]!, fon: fonIz(sl.sloi) });
    }
  }
  const vidimye = vse.filter((k) => k.cvet[3] > 0); // прозрачное кольцо (`outline: 2px solid transparent`) кольцом не считается
  const ocenki = vidimye.map((k) => ({ ...k, koeff: contrastRatio(nalozhit(k.cvet, k.fon), k.fon) }));
  const godnye = ocenki.filter((k) => k.shirina >= FOKUS_MIN_PX && k.koeff >= NORMA.фокус);
  const luchshee = godnye[0] ?? [...ocenki].sort((a, b) => b.koeff * Math.min(b.shirina, FOKUS_MIN_PX) - a.koeff * Math.min(a.shirina, FOKUS_MIN_PX))[0];
  if (!luchshee) return { vid: "фокус", koeff: 0, norma: NORMA.фокус, ok: false, tekst: s.tekst, gde: s.gde, kolco: "нет" };
  return { vid: "фокус", koeff: luchshee.koeff, norma: NORMA.фокус, ok: godnye.length > 0, tekst: s.tekst, gde: s.gde, kolco: luchshee.opisanie, cvet: hexOf(nalozhit(luchshee.cvet, luchshee.fon)), fon: hexOf(luchshee.fon) };
}

/** Обход Tab-ом: на каждом остановившемся элементе — есть ли видимое кольцо фокуса ≥ 2 px и ≥ 3:1. Останавливается, когда фокус пошёл по кругу или ушёл со страницы. */
export async function izmeritFokus(page: Page, opts: { maxShagov?: number } = {}): Promise<Itog> {
  const max = opts.maxShagov ?? 60;
  // Tab идёт от «точки отсчёта» — последнего места, где стоял фокус или был щелчок мыши; blur() её не сбрасывает, и первый элемент пропустился бы. Ставим точку отсчёта в начало страницы.
  await page.evaluate(() => {
    const yakor = document.createElement("span");
    yakor.tabIndex = -1;
    document.body.prepend(yakor);
    yakor.focus();
    yakor.remove();
  });
  await page.evaluate(dozhdatsyaPokoya);
  await page.evaluate(zapomnitKoltsa); // снимок «как до фокуса»: кольцо — это то, что от него изменилось
  const videli = new Set<string>();
  const zamery: Zamer[] = [];
  const propuski: Propusk[] = [];
  for (let i = 0; i < max; i++) {
    await page.keyboard.press("Tab"); // именно клавиатура: кольцо рисуется по :focus-visible, от клика оно не появляется
    await page.evaluate(dozhdatsyaPokoya);
    const s = await page.evaluate(snyatFokus);
    if (!s || videli.has(s.kluch)) break;
    videli.add(s.kluch);
    if (s.chuzhoj) continue; // панель `next dev` — не часть кабинета
    const r = await kolcoFokusa(page, s);
    if ("prichina" in r) propuski.push(r);
    else zamery.push(r);
  }
  return { zamery, propuski };
}

/** Всё сразу: текст и фокус. */
export async function izmeritVse(page: Page, opts: { maxShagov?: number } = {}): Promise<Itog> {
  const t = await izmeritTekst(page);
  const f = await izmeritFokus(page, opts);
  return { zamery: [...t.zamery, ...f.zamery], propuski: [...t.propuski, ...f.propuski] };
}
