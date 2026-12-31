// К3 «Поле» (план Астры № 004, Z3172): подпись связана с полем, ошибка читается (не только цветом), значение сохраняется; клавиатура, контраст, цель нажатия, границы.
// Файл назван .test.ts (а не .test.tsx из брифа): vitest.config.ts берёт только tests/unit/**/*.test.ts — файл .test.tsx не запускался бы ни здесь, ни в CI (так же сделана К8, lk-status).
// Окружение — node без браузера: проверяем разметку, которую отдаёт `renderToStaticMarkup` (подписи, aria, классы), и цвета из тех же файлов темы, что у сайта.
import { readFileSync } from "node:fs";
import { renderToStaticMarkup } from "react-dom/server";
import React, { createElement } from "react";
import { describe, expect, it } from "vitest";
import { CELI44_H } from "@/components/base/celi44";
import { FIELD_STATES, Input, fieldState, hasText, type FieldInputProps, type FieldState } from "@/components/lk/ui/Input";

(globalThis as { React?: unknown }).React = React;                                       // JSX классического вида, как в других тестах страниц

const render = (p: Partial<FieldInputProps> = {}) => renderToStaticMarkup(createElement(Input, { label: "Телефон", ...p } as FieldInputProps));
const attr = (h: string, tag: string, name: string) => h.match(new RegExp(`<${tag}\\b[^>]*?\\s${name}="([^"]*)"`))?.[1];
const inputTag = (h: string) => h.match(/<input\b[^>]*>/)![0];
const textOf = (h: string) => h.replace(/<svg[\s\S]*?<\/svg>/g, "").replace(/<[^>]+>/g, "").trim();

const STATES: Array<[FieldState, Partial<FieldInputProps>]> = [
  ["empty", { placeholder: "+7" }],
  ["filled", { defaultValue: "123" }],
  ["error", { value: "12", error: "Слишком короткий номер" }],
  ["readonly", { value: "123", isReadOnly: true }],
];

// ---- цвета: из тех же файлов, что и сайт (styles/uui/theme.css → styles/brand.css → tailwindcss/theme.css), своих значений не заводим ----
const THEME = readFileSync("styles/uui/theme.css", "utf8");
const BRAND = readFileSync("styles/brand.css", "utf8");
const TAILWIND = readFileSync("node_modules/tailwindcss/theme.css", "utf8");
const DARK_AT = THEME.indexOf(".dark-mode {");
const vars = (css: string) => new Map([...css.matchAll(/(--[a-z0-9_-]+):\s*([^;]+);/gi)].map((m) => [m[1]!, m[2]!.trim()] as const));
const LIGHT = new Map([...vars(TAILWIND), ...vars(BRAND), ...vars(THEME.slice(0, DARK_AT))]);
const DARK = new Map([...LIGHT, ...vars(THEME.slice(DARK_AT))]);

type RGB = [number, number, number];
function resolve(name: string, table: Map<string, string>): RGB {
  const v = table.get(name);
  if (!v) throw new Error(`нет токена ${name}`);
  const ref = v.match(/^var\((--[a-z0-9_-]+)\)$/i);
  if (ref) return resolve(ref[1]!, table);
  const rgb = v.match(/^rgb\(\s*(\d+)\s+(\d+)\s+(\d+)\s*\)$/);
  if (rgb) return [Number(rgb[1]), Number(rgb[2]), Number(rgb[3])];
  const hex = v.match(/^#([0-9a-f]{3}|[0-9a-f]{6})$/i);
  if (hex) {
    const x = hex[1]!.length === 3 ? [...hex[1]!].map((c) => c + c).join("") : hex[1]!;
    return [parseInt(x.slice(0, 2), 16), parseInt(x.slice(2, 4), 16), parseInt(x.slice(4, 6), 16)];
  }
  const ok = v.match(/^oklch\(\s*([\d.]+)%\s+([\d.]+)\s+([\d.]+|none)\s*\)$/);
  if (!ok) throw new Error(`не разобрать ${name}: ${v}`);
  const L = Number(ok[1]) / 100, C = Number(ok[2]), h = ((ok[3] === "none" ? 0 : Number(ok[3])) * Math.PI) / 180;
  const a = C * Math.cos(h), b = C * Math.sin(h);
  const l = (L + 0.3963377774 * a + 0.2158037573 * b) ** 3, m = (L - 0.1055613458 * a - 0.0638541728 * b) ** 3, s = (L - 0.0894841775 * a - 1.291485548 * b) ** 3;
  const lin = [4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s, -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s, -0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s];
  const enc = (x: number) => Math.round(255 * Math.min(1, Math.max(0, x <= 0.0031308 ? 12.92 * x : 1.055 * x ** (1 / 2.4) - 0.055)));
  return [enc(lin[0]!), enc(lin[1]!), enc(lin[2]!)];
}
const lum = (c: RGB) => { const f = (x: number) => { const s = x / 255; return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4; }; return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2]); };
const contrast = (a: RGB, b: RGB) => { const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x); return (hi! + 0.05) / (lo! + 0.05); };
const tok = (name: string, table: Map<string, string>) => resolve(`--color-${name}`, table);

describe("К3 Поле: четыре состояния", () => {
  it("состояния — пустое, заполненное, ошибка, только чтение; ошибка важнее всего, затем чтение", () => {
    expect([...FIELD_STATES]).toEqual(["empty", "filled", "error", "readonly"]);
    expect(fieldState({})).toBe("empty");
    expect(fieldState({ value: "" })).toBe("empty");
    expect(fieldState({ value: "7" })).toBe("filled");
    expect(fieldState({ defaultValue: "7" })).toBe("filled");
    expect(fieldState({ value: "7", isReadOnly: true })).toBe("readonly");
    expect(fieldState({ value: "7", isReadOnly: true, error: "нет" })).toBe("error");
    expect(fieldState({ error: "нет" })).toBe("error");
  });

  it("каждое состояние попадает в разметку (data-field-state) — по нему экран и e2e различают поле", () => {
    for (const [state, p] of STATES) expect(attr(render(p), "div", "data-field-state"), state).toBe(state);
  });

  it("ошибки нет, если текст пустой, из пробелов, null, false или «ничего»", () => {
    for (const empty of [undefined, null, false, "", "   "]) {
      expect(hasText(empty as never)).toBe(false);
      const h = render({ error: empty as never, value: "1" });
      expect(h).not.toContain("aria-invalid");
      expect(h).not.toContain('slot="errorMessage"');
      expect(attr(h, "div", "data-field-state")).toBe("filled");
    }
    expect(hasText("0")).toBe(true);
  });
});

describe("К3 Поле: подпись связана с полем", () => {
  it("во всех состояниях <label for> указывает на id поля, а поле ссылается на подпись (aria-labelledby)", () => {
    for (const [state, p] of STATES) {
      const h = render(p);
      const labelFor = attr(h, "label", "for"), labelId = attr(h, "label", "id");
      expect(labelFor, state).toBeTruthy();
      expect(attr(h, "input", "id"), state).toBe(labelFor);
      expect(attr(h, "input", "aria-labelledby"), state).toBe(labelId);
      const name = h.match(/<label\b[\s\S]*?<\/label>/)![0].replace(/<span class="[^"]*\bhidden\b[^"]*">[\s\S]*?<\/span>/g, "");   // скрытая звёздочка в имя не входит
      expect(textOf(name), state).toBe("Телефон");
    }
  });

  it("у двух полей на странице подписи и поля не путаются: id разные, каждая подпись ведёт к своему полю", () => {
    const h = renderToStaticMarkup(createElement("div", null, createElement(Input, { label: "Имя" }), createElement(Input, { label: "Почта" })));
    const fors = [...h.matchAll(/<label\b[^>]*\sfor="([^"]+)"/g)].map((m) => m[1]);
    const ids = [...h.matchAll(/<input\b[^>]*\sid="([^"]+)"/g)].map((m) => m[1]);
    expect(new Set(fors).size).toBe(2);
    expect(fors).toEqual(ids);
  });

  it("поле без подписи не собирается (тип требует label) и тип у поля текстовый по умолчанию", () => {
    // @ts-expect-error подпись обязательна: без неё читалка не назовёт поле
    const h = renderToStaticMarkup(createElement(Input, {}));
    expect(typeof h).toBe("string");
    expect(inputTag(render())).toContain('type="text"');
  });

  it("обязательное поле: в подписи видна звёздочка и поле помечено required; необязательное — звёздочка скрыта", () => {
    const req = render({ isRequired: true });
    expect(inputTag(req)).toMatch(/\srequired=""|\saria-required="true"/);
    expect(req).toMatch(/<span class="[^"]*\bblock\b[^"]*">\*<\/span>/);
    expect(req).not.toMatch(/<span class="[^"]*\bhidden\b[^"]*">\*<\/span>/);
    expect(render()).toMatch(/<span class="[^"]*\bhidden\b[^"]*">\*<\/span>/);
    expect(render()).not.toMatch(/<span class="[^"]*\bblock\b[^"]*">\*<\/span>/);
  });
});

describe("К3 Поле: ошибка читается", () => {
  const ERR = "Слишком короткий номер";
  const h = render({ value: "12", error: ERR, hint: "Только цифры" });

  it("поле помечено ошибочным для читалки (aria-invalid) и ссылается на текст ошибки (aria-describedby)", () => {
    expect(inputTag(h)).toContain('aria-invalid="true"');
    const msg = h.match(/<span\b[^>]*slot="errorMessage"[^>]*>/)![0];
    const errId = msg.match(/\sid="([^"]+)"/)?.[1];
    expect(errId).toBeTruthy();
    expect((attr(h, "input", "aria-describedby") ?? "").split(" ")).toContain(errId);
  });

  it("ошибка — словами под полем, а не только цветом: есть текст, значок (скрыт от чтения вслух) и красная рамка", () => {
    expect(textOf(h.match(/<span\b[^>]*slot="errorMessage"[\s\S]*$/)![0])).toContain(ERR);
    expect(h).toMatch(/slot="errorMessage"[^>]*><span class="flex items-start gap-1\.5"><svg[^>]*aria-hidden="true"/);
    expect(h).toMatch(/class="group\/input[^"]*\bring-error\b(?!_)/);                        // рамка красная (не «тихая» ring-error_subtle)
    expect(h).toContain("text-error-primary");
  });

  it("текст ошибки заменяет подсказку; без ошибки подсказка на месте и читается как описание, а не как ошибка", () => {
    expect(h).not.toContain("Только цифры");
    const ok = render({ value: "123", hint: "Только цифры" });
    expect(ok).toContain("Только цифры");
    expect(ok).toContain('slot="description"');
    expect(ok).not.toContain('slot="errorMessage"');
    expect(ok).not.toContain("aria-invalid");
    expect(ok).not.toMatch(/class="group\/input[^"]*\bring-error\b(?!_)/);
  });

  it("ошибка внутри подсказки не пустая: и текст, и вёрстка с пробелом между значком и словами", () => {
    expect(h).toMatch(/<svg[^>]*aria-hidden="true"[^>]*class="mt-0\.5 size-4 shrink-0"/);
    expect(h).toContain('<span class="min-w-0">' + ERR + "</span>");
  });
});

describe("К3 Поле: значение сохраняется", () => {
  it("значение в поле одно и то же с ошибкой и без (появление ошибки его не стирает и не меняет)", () => {
    for (const p of [{ value: "12" }, { defaultValue: "12" }] as const) {
      const bez = inputTag(render(p));
      const s = inputTag(render({ ...p, error: "Слишком короткий номер" }));
      expect(attr(bez, "input", "value")).toBe("12");
      expect(attr(s, "input", "value")).toBe("12");
      expect(attr(bez, "input", "id")).toBe(attr(s, "input", "id"));                         // тот же элемент, не пересобранный
    }
  });

  it("значение с кавычками, угловыми скобками и кириллицей приходит в поле целым и безопасным (не как разметка)", () => {
    const v = 'Иван "Бор" <b>&</b>';
    const tag = inputTag(render({ value: v }));
    expect(tag).toContain('value="Иван &quot;Бор&quot; &lt;b&gt;&amp;&lt;/b&gt;"');
    expect(tag).not.toContain("<b>");
  });

  it("компонент сам значение не хранит и не пересобирает поле: в исходнике нет useState, key и подмены value", () => {
    const src = readFileSync("components/lk/ui/Input.tsx", "utf8").replace(/\/\/.*$/gm, "");
    expect(src).not.toMatch(/useState|useEffect|\bkey=/);
    expect(src).toMatch(/value=\{value\}/);
    expect(src).toMatch(/defaultValue=\{defaultValue\}/);
  });

  it("только чтение: значение видно и копируется, поле в табуляции, но не правится; «недоступное» — другое: disabled, поле без фокуса", () => {
    const ro = inputTag(render({ value: "123", isReadOnly: true }));
    expect(ro).toMatch(/readonly/i);
    expect(ro).toContain('value="123"');
    expect(ro).toContain('tabindex="0"');
    expect(ro).not.toMatch(/disabled=/);
    expect(render({ value: "123", isReadOnly: true })).toContain("bg-secondary");
    const dis = inputTag(render({ value: "123", isDisabled: true }));
    expect(dis).toMatch(/disabled=/);
    expect(dis).not.toMatch(/readonly/i);
  });

  it("свойства поля доходят до <input>: имя, тип, подсказка внутри поля", () => {
    const tag = inputTag(render({ name: "phone", type: "tel", placeholder: "+7 900 000-00-00" }));
    expect(tag).toContain('name="phone"');
    expect(tag).toContain('type="tel"');
    expect(tag).toContain('placeholder="+7 900 000-00-00"');
  });
});

describe("К3 Поле: клавиатура, цель нажатия, кольцо фокуса, границы", () => {
  it("в табуляции одно поле, без запрета tabindex<0; значок ошибки и значок в тексте не фокусируются", () => {
    const h = render({ value: "12", error: "Слишком короткий номер" });
    expect([...h.matchAll(/tabindex="(-?\d+)"/g)].map((m) => m[1])).toEqual(["0"]);
    expect(h).not.toMatch(/<(button|a)\b/);
  });

  it("цель нажатия ≥ 44 px на телефоне: у поля общий класс celi44 (min-h-11 при data-celi44 на странице кабинета)", () => {
    for (const [state, p] of STATES) expect(inputTag(render(p)), state).toContain(CELI44_H.replace("&", "&amp;"));
    expect(CELI44_H).toContain("min-h-11");
  });

  it("кольцо фокуса 2 px: у базового поля при фокусе ring-2 ring-brand (и ring-error при ошибке)", () => {
    const base = readFileSync("components/base/input/input.tsx", "utf8");
    expect(base).toContain('isFocusWithin && !isDisabled && "ring-2 ring-brand"');
    expect(base).toContain('isInvalid && isFocusWithin && "ring-2 ring-error"');
  });

  it("на 375 не вылезает за границы: поле, подпись, ошибка и подсказка переносятся внутри ширины", () => {
    const long = "Очень длинное_слово_без_пробелов_и_длинный_текст_ошибки ".repeat(4);
    const h = render({ label: long.trim(), error: long.trim() });
    const root = h.match(/<div\b[^>]*data-input-wrapper[^>]*>/)![0];
    expect(root).toContain("min-w-0");
    expect(root).toContain("max-w-full");
    expect(root).toContain("[overflow-wrap:anywhere]");
    expect(root).toContain("w-full");
    expect(h).toContain('<span class="min-w-0">');
    expect(h).not.toMatch(/whitespace-nowrap|\btruncate\b|overflow-hidden/);                // ничего не обрезается и не прячется
    expect(textOf(h)).toContain(long.trim());                                                // ни подпись, ни ошибка не усечены
  });
});

describe("К3 Поле: контраст — в светлой и тёмной теме", () => {
  const themes = [["светлая", LIGHT], ["тёмная", DARK]] as const;

  it("значение, подпись, подсказка, ошибка и подсказка внутри поля читаются: не ниже 4,5:1 на фоне поля", () => {
    for (const [name, t] of themes) {
      const bg = tok("bg-primary", t);
      for (const [what, fg] of [
        ["значение", "text-primary"], ["подпись", "text-secondary"], ["подсказка под полем", "text-tertiary"],
        ["ошибка", "text-error-primary"], ["пример в пустом поле", "text-tertiary"],
      ] as const) expect(contrast(tok(fg, t), bg), `${name} · ${what}`).toBeGreaterThanOrEqual(4.5);
    }
  });

  it("пример в пустом поле красится именно тем токеном, что проверен выше (а не базовым text-placeholder: в тёмной теме он слабее 4,5:1)", () => {
    const tag = inputTag(render({ placeholder: "+7" }));
    expect(tag).toContain("placeholder:text-tertiary");
    expect(tag).not.toContain("placeholder:text-placeholder");
    expect(contrast(tok("text-placeholder", DARK), tok("bg-primary", DARK))).toBeLessThan(4.5);   // почему базовый не годится
    expect(contrast(tok("text-primary", LIGHT), tok("bg-primary", LIGHT))).toBeGreaterThan(contrast(tok("text-tertiary", LIGHT), tok("bg-primary", LIGHT)));   // значение отличимо от примера
  });

  it("только чтение: значение на сером фоне поля — не ниже 4,5:1", () => {
    for (const [name, t] of themes) expect(contrast(tok("text-primary", t), tok("bg-secondary", t)), name).toBeGreaterThanOrEqual(4.5);
  });

  it("границы, которые несут смысл (красная рамка ошибки, кольцо фокуса), отличаются от фона не меньше чем на 3:1", () => {
    for (const [name, t] of themes) {
      const bg = tok("bg-primary", t);
      expect(contrast(tok("border-error", t), bg), `${name} · рамка ошибки`).toBeGreaterThanOrEqual(3);
      expect(contrast(tok("border-brand", t), bg), `${name} · кольцо фокуса`).toBeGreaterThanOrEqual(3);
    }
  });
});
