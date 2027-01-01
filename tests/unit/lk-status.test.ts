import { readFileSync } from "node:fs";
import path from "node:path";
import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { filledColors } from "@/components/base/badges/badges";
import { STATUS_BASE, STATUS_COLOR, STATUS_TONES, STATUS_WORD, Status, type StatusTone } from "@/components/lk/ui/Status";

// План реализации ЛК, задача 009 (К8 «Статус», § 2.5): «Любое состояние различимо по тексту и цвету». Без браузера и сети: разметка плашки + цвета из тем.
// Имя `.test.ts`, не `.test.tsx` из брифа: vitest берёт только `tests/unit/**/*.test.ts` (экран — через `createElement`).

vi.stubGlobal("React", React);                                        // вёрстка компонента собрана без явного импорта React — как в остальных тестах экранов

const read = (p: string): string => readFileSync(path.join(process.cwd(), p), "utf8");
const render = (tone: StatusTone, children?: unknown, className?: string): string =>
  renderToStaticMarkup(createElement(Status, { tone, className }, children as never));
const classOf = (html: string): string[] => (/^<span[^>]*\sclass="([^"]*)"/.exec(html)?.[1] ?? "").split(/\s+/).filter(Boolean);
const textOf = (html: string): string => html.replace(/<[^>]+>/g, "").replace(/&amp;/g, "&").replace(/&quot;/g, '"').replace(/&#x27;/g, "'");
const COLOR_RX = /-utility-/;                                         // цветовые классы плашки: фон, текст, кольцо, точка — только из тем «utility»
const dotClass = (html: string): string[] => (/<span aria-hidden="true" class="([^"]*)"/.exec(html)?.[1] ?? "").split(/\s+/).filter(Boolean);

describe("четыре состояния и их слова", () => {
  it("хорошо, ожидание, внимание, ошибка — в порядке плана; слово у каждого своё", () => {
    expect([...STATUS_TONES]).toEqual(["ok", "wait", "warn", "err"]);
    expect(STATUS_TONES.map((t) => STATUS_WORD[t])).toEqual(["Хорошо", "Ожидание", "Внимание", "Ошибка"]);
    expect(new Set(STATUS_TONES.map((t) => STATUS_WORD[t])).size).toBe(4);
  });

  it("слово состояния выводится, когда страница не дала текст: пусто, пробелы, ничего, null, false — слово есть всегда", () => {
    for (const t of STATUS_TONES) {
      for (const empty of [undefined, null, "", "   ", false, true]) expect(textOf(render(t, empty)), `${t}/${String(empty)}`).toBe(STATUS_WORD[t]);
    }
  });

  it("свой текст страницы выводится как есть (и число 0 — тоже текст), слово по умолчанию тогда не подмешивается", () => {
    expect(textOf(render("ok", "Оплачен"))).toBe("Оплачен");
    expect(textOf(render("warn", "Ждёт оплату 3 дня"))).toBe("Ждёт оплату 3 дня");
    expect(textOf(render("err", 0))).toBe("0");
    expect(render("err", "Сбой")).not.toContain("Ошибка");
  });

  it("текст из страницы экранируется (разметку в слове плашки подставить нельзя)", () => {
    const html = render("ok", "<img src=x onerror=alert(1)>");
    expect(html).not.toContain("<img");
    expect(html).toContain("&lt;img");
  });

  it("у каждой плашки есть пометка состояния для проверок и выбора (data-status)", () => {
    for (const t of STATUS_TONES) expect(render(t)).toContain(`data-status="${t}"`);
  });
});

describe("различимость по цвету", () => {
  it("цвета берутся из библиотеки плашек: хорошо — зелёный, ожидание — серый, внимание — жёлтый, ошибка — красный", () => {
    expect(STATUS_COLOR).toEqual({ ok: "success", wait: "gray", warn: "warning", err: "error" });
    for (const t of STATUS_TONES) {
      const html = render(t);
      for (const cls of filledColors[STATUS_COLOR[t]].root.split(" ")) expect(classOf(html), `${t}: ${cls}`).toContain(cls);
    }
    const OWN = { ok: "green", wait: "neutral", warn: "yellow", err: "red" } as const;
    for (const t of STATUS_TONES) expect(classOf(render(t)), t).toEqual(expect.arrayContaining([`bg-utility-${OWN[t]}-50`, `text-utility-${OWN[t]}-700`, `ring-utility-${OWN[t]}-200`]));
  });

  it("цветовые классы всех четырёх попарно разные — ни один цвет (фон, текст, кольцо, точка) не повторяется", () => {
    const sets = STATUS_TONES.map((t) => [...classOf(render(t)).filter((c) => COLOR_RX.test(c)), ...dotClass(render(t)).filter((c) => COLOR_RX.test(c))]);
    for (let i = 0; i < sets.length; i++) for (let j = i + 1; j < sets.length; j++) expect(sets[i]!.filter((c) => sets[j]!.includes(c)), `${STATUS_TONES[i]} и ${STATUS_TONES[j]}`).toEqual([]);
    for (const s of sets) expect(s.length).toBeGreaterThanOrEqual(4);
  });

  it("точка — того же семейства, что и плашка (тон -500), украшение: скрыта от чтения, 6 × 6, круглая", () => {
    const OWN = { ok: "green", wait: "neutral", warn: "yellow", err: "red" } as const;
    for (const t of STATUS_TONES) {
      const d = dotClass(render(t));
      expect(d, t).toEqual(expect.arrayContaining(["size-1.5", "rounded-full", "shrink-0", "bg-current", `text-utility-${OWN[t]}-500`]));
      expect(render(t)).not.toMatch(/<svg|<img/);
    }
  });
});

describe("размер, форма и выход за границы", () => {
  it("вид по макету: радиус 8, 13/600, высота 24 (строка 18 + отступ 3), боковой отступ 9, промежуток 6, кольцо 1 px", () => {
    for (const cls of ["rounded-lg", "text-[13px]", "leading-[18px]", "font-semibold", "min-h-6", "px-[9px]", "py-[3px]", "gap-1.5", "ring-1", "ring-inset", "items-center"]) {
      expect(STATUS_BASE.split(" "), cls).toContain(cls);
      for (const t of STATUS_TONES) expect(classOf(render(t)), `${t}: ${cls}`).toContain(cls);
    }
  });

  it("все четыре состояния одного размера: без цветовых классов плашки идентичны", () => {
    const bare = STATUS_TONES.map((t) => classOf(render(t)).filter((c) => !COLOR_RX.test(c)).join(" "));
    expect(new Set(bare).size).toBe(1);
    const dots = STATUS_TONES.map((t) => dotClass(render(t)).filter((c) => !COLOR_RX.test(c)).join(" "));
    expect(new Set(dots).size).toBe(1);
  });

  it("длинное слово не выходит за блок: плашка не шире места (max-w-full, min-w-0), слово в одну строку и обрезается, точка не сжимается", () => {
    const html = render("warn", "Очень длинное название состояния, которое не помещается в узкую колонку на телефоне");
    expect(classOf(html)).toEqual(expect.arrayContaining(["max-w-full", "min-w-0", "whitespace-nowrap", "inline-flex"]));
    expect(html).toContain('<span class="truncate">');
    expect(dotClass(html)).toContain("shrink-0");
  });

  it("внешний класс добавляется, а не заменяет вид плашки (отступы и ширина места задаёт страница)", () => {
    const c = classOf(render("ok", "Оплачен", "ml-2 w-40"));
    expect(c).toEqual(expect.arrayContaining(["ml-2", "w-40", "rounded-lg", "bg-utility-green-50"]));
  });
});

describe("доступность", () => {
  it("плашка не нажимается и не берёт Tab: нет кнопки, ссылки, tabindex, role и aria-live", () => {
    for (const t of STATUS_TONES) {
      const html = render(t);
      expect(html, t).not.toMatch(/<button|<a\s|tabindex|role=|aria-live|onclick/i);
    }
  });

  it("состояние не держится на одном цвете: слово читается с экрана, точка скрыта (aria-hidden)", () => {
    for (const t of STATUS_TONES) {
      const html = render(t);
      expect(html.match(/aria-hidden="true"/g)).toHaveLength(1);
      expect(textOf(html).trim().length).toBeGreaterThan(0);
    }
  });

  it("исходник без своих цветов и стилей: нет #RRGGBB, rgb(), style=, самодельных тем; цвета только из библиотеки плашек", () => {
    const src = read("components/lk/ui/Status.tsx");
    const code = src.split("\n").filter((l) => !l.trim().startsWith("//")).join("\n");
    expect(code).not.toMatch(/#[0-9a-fA-F]{3,8}\b|rgb\(|oklch\(|style=/);
    expect(code).toContain('from "@/components/base/badges/badges"');
    expect(code).not.toMatch(/\bonClick\b|<button/);
  });
});

// ── контраст WCAG: настоящие цвета тем (tailwindcss/theme.css — зелёный, жёлтый, красный; styles/brand.css — серый) ──────────────────────────
function oklchToRgb(L: number, C: number, hDeg: number): [number, number, number] {
  const h = (hDeg * Math.PI) / 180, a = C * Math.cos(h), b = C * Math.sin(h);
  const l = (L + 0.3963377774 * a + 0.2158037573 * b) ** 3, m = (L - 0.1055613458 * a - 0.0638541728 * b) ** 3, s = (L - 0.0894841775 * a - 1.291485548 * b) ** 3;
  const lin = [4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s, -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s, -0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s];
  return lin.map((v) => Math.min(1, Math.max(0, v))) as [number, number, number];   // линейный sRGB 0..1
}
const lumLin = ([r, g, b]: [number, number, number]): number => 0.2126 * r + 0.7152 * g + 0.0722 * b;
const srgbToLin = (v: number): number => { const x = v / 255; return x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4; };
const ratio = (a: [number, number, number], b: [number, number, number]): number => { const [x, y] = [lumLin(a), lumLin(b)].sort((p, q) => q - p); return (x! + 0.05) / (y! + 0.05); };

const THEME = read("node_modules/tailwindcss/theme.css");
const BRAND = read("styles/brand.css");
const UTILITY = read("styles/uui/theme.css");
function token(name: string): [number, number, number] {
  const rgb = new RegExp(`--color-${name}:\\s*rgb\\((\\d+)\\s+(\\d+)\\s+(\\d+)\\)`).exec(BRAND);                  // сперва бренд проекта (серый — «тёплый», свой)
  if (rgb) return [srgbToLin(Number(rgb[1])), srgbToLin(Number(rgb[2])), srgbToLin(Number(rgb[3]))];
  const ok = new RegExp(`--color-${name}:\\s*oklch\\(([\\d.]+)%\\s+([\\d.]+)\\s+([\\d.]+)\\)`).exec(THEME);
  if (ok) return oklchToRgb(Number(ok[1]) / 100, Number(ok[2]), Number(ok[3]));
  throw new Error(`нет цвета ${name} ни в tailwindcss/theme.css, ни в styles/brand.css`);
}

describe("контраст цветов плашки (WCAG)", () => {
  const FAMILY = { ok: "green", wait: "neutral", warn: "yellow", err: "red" } as const;

  it("алиасы «utility» в теме ведут на те же семейства цветов (-50, -200, -500, -700)", () => {
    for (const f of Object.values(FAMILY)) for (const n of [50, 200, 500, 700]) expect(UTILITY, `${f}-${n}`).toMatch(new RegExp(`--color-utility-${f}-${n}:\\s*var\\(--color-${f}-${n}\\)`));
  });

  it("слово плашки (-700) на её фоне (-50): не меньше 4,5 : 1 у всех четырёх состояний", () => {
    for (const t of STATUS_TONES) {
      const f = FAMILY[t];
      expect(ratio(token(`${f}-700`), token(`${f}-50`)), t).toBeGreaterThanOrEqual(4.5);
    }
  });

  it("точка (-500) на фоне плашки (-50) видна: не меньше 1,5 : 1 (она украшение, смысл несёт слово — 4,5 : 1 выше); точка темнее фона, а не светлее", () => {
    for (const t of STATUS_TONES) {
      const f = FAMILY[t];
      expect(ratio(token(`${f}-500`), token(`${f}-50`)), t).toBeGreaterThanOrEqual(1.5);
      expect(lumLin(token(`${f}-500`)), t).toBeLessThan(lumLin(token(`${f}-50`)));
    }
  });

  it("контроль самой меры: чёрное на белом = 21, светлое на белом ниже 2, жёлтый -50 на белом ниже 1,1", () => {
    expect(ratio([0, 0, 0], [1, 1, 1])).toBeCloseTo(21, 0);
    expect(ratio(token("yellow-200"), [1, 1, 1])).toBeLessThan(2);
    expect(ratio(token("yellow-50"), [1, 1, 1])).toBeLessThan(1.1);
  });

  it("четыре фона плашек различаются между собой (оттенок виден и без слова): расстояние по яркости и цвету не нулевое, зелёный ≠ жёлтый ≠ красный ≠ серый", () => {
    const bg = STATUS_TONES.map((t) => token(`${FAMILY[t]}-50`).map((v) => Math.round(v * 1000)).join(","));
    expect(new Set(bg).size).toBe(4);
    const fg = STATUS_TONES.map((t) => token(`${FAMILY[t]}-700`).map((v) => Math.round(v * 1000)).join(","));
    expect(new Set(fg).size).toBe(4);
  });
});
