import { describe, expect, it } from "vitest";

import { ITOG, PODSKAZKI, SHAGI_VSE, TEKSTY, VREMYA_ITOGA, podstavit, tekst } from "@/lib/lk/api-proverka-teksty";

// Z177-q14 (У6): тексты консоли «Проверка API» — каждая русская фраза имеет английскую пару с теми же {подстановками}; в русском основном тексте нет слов для программистов.
const vse: { gde: string; ru: string; en: string }[] = [
  ...Object.entries(TEKSTY).map(([k, v]) => ({ gde: `TEKSTY.${k}`, ru: v.ru, en: v.en })),
  ...SHAGI_VSE.flatMap((s) => (["what", "ok", "bad"] as const).map((f) => ({ gde: `SHAGI.${s.n}.${f}`, ru: s.ru[f], en: s.en[f] }))),
  ...Object.entries(ITOG).flatMap(([k, v]) => [{ gde: `ITOG.${k}.line`, ru: v.ru.line, en: v.en.line }, { gde: `ITOG.${k}.text`, ru: v.ru.text, en: v.en.text }]),
  ...Object.entries(PODSKAZKI).flatMap(([k, v]) => [{ gde: `PODSKAZKI.${k}.case`, ru: v.ru.case, en: v.en.case }, { gde: `PODSKAZKI.${k}.todo`, ru: v.ru.todo, en: v.en.todo }]),
  { gde: "VREMYA.base", ru: VREMYA_ITOGA.ru.base, en: VREMYA_ITOGA.en.base },
  { gde: "VREMYA.deducted", ru: VREMYA_ITOGA.ru.deducted, en: VREMYA_ITOGA.en.deducted },
];
const znacheniya = (s: string) => [...new Set(s.match(/\{[\w:]+\}/g) ?? [])].sort();

describe("тексты консоли «Проверка API»", () => {
  it("набор не пуст: ключи, 9 шагов, 3 вида итога, 24 подсказки", () => {
    expect(Object.keys(TEKSTY).length).toBeGreaterThan(140);
    expect(SHAGI_VSE.map((s) => s.n)).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9]);
    expect(Object.keys(ITOG)).toEqual(["ok", "part", "fail"]);
    expect(Object.keys(PODSKAZKI)).toHaveLength(24);
  });

  it("у каждого текста есть и RU, и EN, без остатков разметки и двойных пробелов", () => {
    for (const t of vse) {
      expect(t.ru.trim(), t.gde).not.toBe("");
      expect(t.en.trim(), t.gde).not.toBe("");
      for (const s of [t.ru, t.en]) {
        expect(s, t.gde).not.toMatch(/\*\*|\s{2,}|^\s|\s$/);
        expect(s, t.gde).not.toContain(" / ");
      }
    }
  });

  it("подстановки {имя} в RU и EN совпадают", () => {
    for (const t of vse) expect(znacheniya(t.en), t.gde).toEqual(znacheniya(t.ru));
  });

  it("в русском тексте нет слов для программистов (токен, эндпоинт, вебхук, респонс, proba)", () => {
    for (const t of vse) expect(t.ru, t.gde).not.toMatch(/токен|эндпоинт|вебхук|респонс|\bproba\b/i);
  });

  it("подсказки закрывают коды 401, 402, 403, 404, 409, 422, 429, 5xx, таймаут и «другой код»", () => {
    const ids = Object.keys(PODSKAZKI);
    for (const p of ["401.", "402", "403.", "404", "409.", "422", "429.", "5xx", "timeout", "network", "other"]) expect(ids.some((i) => i.startsWith(p)), p).toBe(true);
  });

  it("имя «Проверка API» не показывается людям: в RU и EN нет «Проверка API» и «API check»", () => {   // Z177-q134
    for (const t of vse) {
      expect(t.ru, t.gde).not.toMatch(/Проверк[аиеуой]+ API/i);
      expect(t.en, t.gde).not.toMatch(/API check/i);
    }
  });

  it("podstavit подставляет известные значения и оставляет неизвестные на виду", () => {
    expect(podstavit("Подождите {n} с — {x}", { n: 20 })).toBe("Подождите 20 с — {x}");
    expect(podstavit("без подстановок")).toBe("без подстановок");
    expect(tekst("stage.waiting", "ru", { "mm:ss": "01:05" })).toBe("Ждём 01:05");   // ключ с двоеточием (a8, nit q14)
    expect(tekst("stage.waiting", "en", { "mm:ss": "00:09" })).toBe("Waiting 00:09");
    expect(tekst("title", "en")).toBe("Connection check");
    expect(tekst("title", "ru")).toBe("Проверка подключения");
    for (const l of ["ru", "en"] as const) expect(tekst("title", l), l).toBe(tekst("screen.title", l));   // Z177-q120: заголовок словаря = пункт меню и заголовок экрана
    expect(tekst("err.page_off", "ru")).toBe("Проверка подключения на этом сайте выключена.");   // Z177-q134 (a8): имя экрана и в сообщении «выключена»
    expect(tekst("err.page_off", "en")).toBe("Connection check is switched off on this site.");
    expect(tekst("all.step.skipped.dep", "ru", { n: 3 })).toBe("Пропущено: сначала нужно исправить шаг 3");
  });
});
