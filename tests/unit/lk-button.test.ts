import { readFileSync } from "node:fs";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { BUTTON_CLASS, Button, KIND_COLOR, buttonProps, type ButtonProps } from "@/components/lk/ui/Button";

// Z3170 (план Астры, 002, К1 «Кнопка», О1): ожидание блокирует повтор, все варианты доступны с клавиатуры.
// Без браузера: логика кнопки — чистая функция `buttonProps` (что отдаётся боевой кнопке), разметка — `renderToStaticMarkup`.
// Файл — `.test.ts`, а не `.test.tsx`, как в плане: `vitest.config.ts` запускает только `tests/unit/**/*.test.ts` (окружение node), `.tsx` не запустился бы никогда.

const html = (p: ButtonProps, label: string | null = "Оформить") => renderToStaticMarkup(createElement(Button, p, label));
const noop = () => {};
/** Открывающий тег без значения `class` (там есть слова `disabled:…`, которые не атрибут). */
const tagOf = (m: string) => (/^<[a-z]+[^>]*>/.exec(m)?.[0] ?? "").replace(/\sclass="[^"]*"/, "");
const isDisabled = (m: string) => /\sdisabled(=|\s|>)/.test(tagOf(m));

describe("К1 кнопка: пять состояний кабинета", () => {
  it("вид → цвет боевой кнопки: главная — бренд, обычная — светлая с рамкой, опасная — светлая красная; без вида — обычная", () => {
    expect(KIND_COLOR).toEqual({ plain: "secondary", main: "primary", danger: "secondary-destructive" });
    expect(buttonProps({}).color).toBe("secondary");
    expect(buttonProps({ kind: "main" }).color).toBe("primary");
    expect(buttonProps({ kind: "danger" }).color).toBe("secondary-destructive");
  });

  it("размер один на все кнопки: цель не меньше 44 (min-h-11, min-w-11) на любой ширине, 16 по бокам, шрифт 15/600, без переноса", () => {
    for (const kind of ["plain", "main", "danger"] as const) {
      const b = buttonProps({ kind });
      expect(b.size).toBe("md");
      expect(b.className).toContain("min-h-11");
      expect(b.className).toContain("min-w-11");
      expect(b.className).toContain("px-4");
      expect(b.className).toContain("text-[15px]");
      expect(b.className).toContain("font-semibold");
      expect(b.className).toContain("whitespace-nowrap");
    }
    expect(html({})).toMatch(/class="[^"]*\bmin-h-11\b/);
  });

  it("кольцо фокуса — 2 px, отступ 2 px, цвет brand-700 из токена (не записанный цвет)", () => {
    expect(BUTTON_CLASS).toContain("focus-visible:outline-2");
    expect(BUTTON_CLASS).toContain("focus-visible:outline-offset-2");
    expect(BUTTON_CLASS).toContain("focus-visible:outline-(--color-brand-700)");
    expect(html({})).toContain("focus-visible:outline-(--color-brand-700)");
  });

  it("цвета в файле не записаны: ни главной кнопки 167 101 70, ни кольца 127 74 51, ни hex — их дают токены (`styles/brand.css`, Z2843)", () => {
    const src = readFileSync("components/lk/ui/Button.tsx", "utf8").replace(/\/\*[\s\S]*?\*\//g, "").replace(/\/\/.*$/gm, "");   // без комментариев: числа в них — пояснения
    expect(src).not.toMatch(/\b\d{2,3}[ ,]\s*\d{2,3}[ ,]\s*\d{2,3}\b/);
    expect(src).not.toMatch(/#[0-9a-fA-F]{3,8}\b/);
    expect(src).not.toMatch(/rgb\(/);
  });

  it("лишние классы пользователя добавляются, но размер цели не ломают (twMerge не съедает min-h-11 и px-4)", () => {
    const b = buttonProps({ className: "w-full" });
    expect(b.className).toContain("w-full");
    expect(b.className).toContain("min-h-11");
    expect(b.className).toContain("px-4");
  });
});

describe("К1 кнопка: ожидание блокирует повтор", () => {
  it("обычная кнопка: нажатие доходит (тот же обработчик), тип по умолчанию «button», в ожидание не уходит", () => {
    const onPress = vi.fn();
    const b = buttonProps({ onPress });
    expect(b.onPress).toBe(onPress);
    expect(b.type).toBe("button");
    expect(b.isLoading).toBe(false);
    expect(b.isDisabled).toBe(false);
  });

  it("ожидание: обработчик не отдаётся вовсе — ни мышь, ни Enter, ни пробел повторно ничего не вызовут", () => {
    const onPress = vi.fn();
    const b = buttonProps({ pending: true, onPress });
    expect(b.onPress).toBeUndefined();
    expect(b.isLoading).toBe(true);
  });

  it("ожидание: «submit» превращается в «button» — повторная отправка формы по Enter и клику невозможна; без ожидания «submit» сохраняется", () => {
    expect(buttonProps({ type: "submit" }).type).toBe("submit");
    expect(buttonProps({ type: "submit", pending: true }).type).toBe("button");
    expect(html({ type: "submit" })).toMatch(/<button[^>]*type="submit"/);
    expect(html({ type: "submit", pending: true })).not.toMatch(/type="submit"/);
  });

  it("ожидание: кнопка не «недоступна» (фокус остаётся на ней, а не теряется), но помечена как занятая и рисует спиннер", () => {
    const m = html({ pending: true });
    expect(buttonProps({ pending: true }).isDisabled).toBe(false);
    expect(isDisabled(m)).toBe(false);
    expect(m).toContain('data-icon="loading"');
    expect(m).toMatch(/data-pending|aria-disabled="true"/);
    expect(m).toContain("Оформить");   // подпись остаётся в разметке — для чтения с экрана
  });

  it("ожидание у ссылки: адрес снимается — Enter по ссылке никуда не ведёт", () => {
    expect(buttonProps({ href: "/lk/limit", pending: true }).isDisabled).toBe(true);
    expect(html({ href: "/lk/limit", pending: true })).not.toContain('href="/lk/limit"');
    expect(html({ href: "/lk/limit" })).toContain('href="/lk/limit"');
  });
});

describe("К1 кнопка: клавиатура", () => {
  const KINDS = ["plain", "main", "danger"] as const;

  it("обычная, главная и опасная — настоящие `<button>` без tabindex=-1: берутся в фокус Tab, нажимаются Enter и пробелом", () => {
    for (const kind of KINDS) {
      const m = html({ kind, onPress: noop });
      expect(m, kind).toMatch(/^<button\b/);
      expect(tagOf(m), kind).not.toContain('tabindex="-1"');
      expect(isDisabled(m), kind).toBe(false);
    }
  });

  it("в ожидании кнопка остаётся в обходе Tab (не disabled, не tabindex=-1)", () => {
    for (const kind of KINDS) {
      const m = html({ kind, pending: true });
      expect(m, kind).toMatch(/^<button\b/);
      expect(tagOf(m), kind).not.toContain('tabindex="-1"');
      expect(isDisabled(m), kind).toBe(false);
    }
  });

  it("недоступная — `disabled`: из обхода Tab выпадает, как и задумано спекой («отключённая в фокус не берётся»); обработчик не отдаётся", () => {
    for (const kind of KINDS) {
      const m = html({ kind, disabled: true, onPress: noop });
      expect(m, kind).toMatch(/^<button\b/);
      expect(isDisabled(m), kind).toBe(true);
      expect(buttonProps({ kind, disabled: true, onPress: noop }).onPress, kind).toBeUndefined();
    }
  });

  it("ссылка-кнопка: `<a href>` — берётся в фокус; недоступная ссылка без адреса — в фокус не берётся и никуда не ведёт", () => {
    expect(html({ href: "/lk/podpiska" })).toMatch(/^<a\b[^>]*href="\/lk\/podpiska"/);
    expect(html({ href: "/lk/podpiska", disabled: true })).not.toContain("href=");
  });

  it("у кнопки без подписи (значок) имя для читалки задаётся `aria-label`", () => {
    expect(html({ "aria-label": "Закрыть" }, null)).toContain('aria-label="Закрыть"');
  });
});

// Z3487 (замечание p16 при приёмке Z3170): цвета кнопки по спеке контраста `sostoyaniya-komponentov` § 1. Тест считает отношение яркостей (WCAG 2.x) из токенов `styles/brand.css`
// и смотрит на итоговые классы в разметке (после twMerge с классами боевой кнопки), а не на исходные строки: вернувшийся `opacity-50` или прежняя рамка роняют тест.
const BRAND_CSS = readFileSync("styles/brand.css", "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
type Rgb = [number, number, number];
function token(name: string, depth = 0): Rgb {
  const m = new RegExp(`--${name}:\\s*([^;]+);`).exec(BRAND_CSS);
  if (!m || depth > 5) throw new Error(`нет токена --${name} в styles/brand.css`);
  const v = (m[1] as string).trim();
  const ref = /^var\(--([\w-]+)\)$/.exec(v);
  if (ref) return token(ref[1] as string, depth + 1);
  const rgb = /^rgb\((\d+)\s+(\d+)\s+(\d+)\)$/.exec(v);
  if (!rgb) throw new Error(`токен --${name}: непонятное значение «${v}»`);
  return [Number(rgb[1]), Number(rgb[2]), Number(rgb[3])];
}
const lum = ([r, g, b]: Rgb) => {
  const f = (v: number) => (v / 255 <= 0.03928 ? v / 255 / 12.92 : ((v / 255 + 0.055) / 1.055) ** 2.4);
  return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
};
const ratio = (a: Rgb, b: Rgb) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p) as [number, number]; return (x + 0.05) / (y + 0.05); };
const classOf = (m: string) => (/class="([^"]*)"/.exec(m)?.[1] ?? "").split(/\s+/);
/** Имя токена у утилиты `<вариант><утилита>-(color:--токен)` среди итоговых классов; null — такого класса нет. */
const colorToken = (cls: string[], utility: string, variant = "") => {
  for (const c of cls) { const m = new RegExp(`^${variant.replace(/[:*]/g, "\\$&")}${utility}-\\(color:--([\\w-]+)\\)$`).exec(c); if (m) return m[1] as string; }
  return null;
};
const BG = token("color-bg-primary");

describe("К1 кнопка: контраст цветов по спеке (Z3487)", () => {
  it("обычная: рамка — токен кабинета, контраст с фоном bg-primary не меньше 3,33:1 (было 1,19:1 от border-secondary); прежней рамки ring-primary в итоговых классах нет", () => {
    const cls = classOf(html({}));
    const t = colorToken(cls, "ring");
    expect(t).not.toBeNull();
    expect(cls).toContain("bg-primary");
    expect(cls).not.toContain("ring-primary");
    expect(ratio(token(t as string), BG)).toBeGreaterThanOrEqual(3.33);
  });

  it("опасная: белый фон, рамка не меньше 3,33:1 (спека 3,76), текст не меньше 6,5:1 (спека 6,57; было около 4,5); прежних ring-error_subtle и text-error-primary нет", () => {
    const cls = classOf(html({ kind: "danger" }));
    const bg = token(colorToken(cls, "bg") as string);
    expect(bg).toEqual([255, 255, 255]);
    expect(ratio(token(colorToken(cls, "ring") as string), bg)).toBeGreaterThanOrEqual(3.33);
    expect(ratio(token(colorToken(cls, "text") as string), bg)).toBeGreaterThanOrEqual(6.5);
    expect(cls).not.toContain("ring-error_subtle");
    expect(cls).not.toContain("text-error-primary");
  });

  it("недоступная (кнопка и ссылка, все виды): свой фон и текст не меньше 6,1:1 (спека 6,11 — точнее 6,106), рамки и тени нет; opacity-50 в итоговых классах нет", () => {
    for (const kind of ["plain", "main", "danger"] as const) {
      for (const p of [{ kind, disabled: true }, { kind, disabled: true, href: "/lk/limit" }] as ButtonProps[]) {
        const cls = classOf(html(p));
        for (const v of ["disabled:", "data-disabled:"]) {
          const bg = colorToken(cls, "bg", v), tx = colorToken(cls, "text", v);
          expect(bg, `${kind} ${v}`).not.toBeNull();
          expect(tx, `${kind} ${v}`).not.toBeNull();
          expect(ratio(token(tx as string), token(bg as string)), `${kind} ${v}`).toBeGreaterThanOrEqual(6.1);
          expect(cls, `${kind} ${v}`).toContain(`${v}opacity-100`);
          expect(cls, `${kind} ${v}`).toContain(`${v}ring-transparent`);
          expect(cls, `${kind} ${v}`).toContain(`${v}shadow-none`);
          expect(colorToken(cls, "bg", `${v}hover:`), `${kind} ${v}hover`).toBe(bg);
        }
        expect(cls, kind).not.toContain("disabled:opacity-50");
      }
    }
  });

  it("главная кнопка не изменилась: цвет даёт боевой bg-brand-solid (токен Z2843), токенов обычной и опасной на ней нет", () => {
    const cls = classOf(html({ kind: "main" }));
    expect(cls).toContain("bg-brand-solid");
    expect(cls).toContain("text-white");
    expect(colorToken(cls, "ring")).toBeNull();
    expect(colorToken(cls, "bg")).toBeNull();
    expect(colorToken(cls, "text")).toBeNull();
  });
});
