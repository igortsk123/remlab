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
