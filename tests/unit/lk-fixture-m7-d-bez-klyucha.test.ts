// Z3131 (план Астры №631): данные состояния m7/d-bez-klyucha («ключа нет») собираются из известных входных, вид предсказуем.
// Тест отличает правильное от неправильного: сверка с отдельным ожидаемым видом, границы входных, счётчики, секреты, структура экрана.
import { describe, expect, it } from "vitest";
import { D_BEZ_KLYUCHA_EXPECTED, D_BEZ_KLYUCHA_INPUT, KEY_PLACEHOLDER, buildDBezKlyucha, type DBezKlyuchaInput, type DBezKlyuchaView } from "./fixtures/lk/m7/d-bez-klyucha";

/** Все строки, которые человек увидит на экране (включая текст примера кода). */
const visible = (v: DBezKlyuchaView): string[] => [
  ...v.menu.flatMap((g) => [g.title, ...g.items.map((i) => i.label)]),
  v.account.company, v.account.person, v.account.logout,
  v.heading, v.lead, v.docUrl, v.toc.title, ...v.toc.items, v.what.title, v.what.text,
  v.quickStart.title, ...v.quickStart.steps.flatMap((s) => [s.title, s.hint]),
  v.examples.title, v.examples.tip, v.examples.keyBar.text, v.examples.keyBar.action.label,
  ...v.examples.tabs.labels, ...v.examples.code.map((l) => l.text), ...v.examples.actions.map((a) => a.label),
  v.methods.title, v.methods.text, v.note,
];
const bad = (o: Record<string, unknown>) => () => buildDBezKlyucha({ ...D_BEZ_KLYUCHA_INPUT, ...o } as unknown as DBezKlyuchaInput);

describe("m7 / d-bez-klyucha: данные состояния «ключа нет»", () => {
  it("из входных данных собирается ровно ожидаемый вид (сверка с отдельным литералом)", () => {
    expect(buildDBezKlyucha(D_BEZ_KLYUCHA_INPUT)).toEqual(D_BEZ_KLYUCHA_EXPECTED);
  });

  it("воспроизводимо: два вызова — равные, но не один объект; правка результата не портит следующую сборку; вход не меняется", () => {
    const before = JSON.stringify(D_BEZ_KLYUCHA_INPUT);
    const a = buildDBezKlyucha(D_BEZ_KLYUCHA_INPUT);
    const b = buildDBezKlyucha(D_BEZ_KLYUCHA_INPUT);
    expect(a).toEqual(b);
    expect(a).not.toBe(b);
    a.menu[0]!.items[0]!.label = "испорчено";
    a.toc.items.push("лишний");
    a.quickStart.steps[0]!.title = "испорчено";
    a.examples.code[0]!.text = "испорчено";
    a.examples.tabs.labels.pop();
    expect(buildDBezKlyucha(D_BEZ_KLYUCHA_INPUT)).toEqual(D_BEZ_KLYUCHA_EXPECTED);
    expect(JSON.stringify(D_BEZ_KLYUCHA_INPUT)).toBe(before);
  });

  it("«ключа нет»: полоса ключа без ошибки, главная кнопка — «Создать ключ», «Копировать» не главная; ключей 0, состояние пустое, не ошибка", () => {
    const v = buildDBezKlyucha(D_BEZ_KLYUCHA_INPUT);
    expect(v.examples.keyBar).toEqual({ mode: "none", text: "Ключа нет", action: { label: "Создать ключ", primary: true }, error: null });
    expect(v.examples.actions.filter((a) => a.primary)).toEqual([]);
    expect(v.examples.actions.map((a) => a.label)).toEqual(["Копировать", "Скачать primer.sh", "Все языки · .zip"]);
    expect(v.counters.keys).toBe(0);
    expect(v.empty).toBe(true);
    expect(v.error).toBe(false);
  });

  it("счётчики равны длинам списков на экране: 4 шага, 5 языков, 16 разделов", () => {
    const v = buildDBezKlyucha(D_BEZ_KLYUCHA_INPUT);
    expect(v.counters).toEqual({ keys: 0, steps: 4, languages: 5, sections: 16 });
    expect(v.quickStart.steps).toHaveLength(v.counters.steps);
    expect(v.examples.tabs.labels).toHaveLength(v.counters.languages);
    expect(v.toc.items).toHaveLength(v.counters.sections);
    expect(v.quickStart.steps.map((s) => s.num)).toEqual(["1", "2", "3", "4"]);
    expect(v.quickStart.activeStep).toBe("1");
  });

  it("в примере кода вместо ключа — метка «ВАШ_КЛЮЧ»: ни одного настоящего ключа, токена или длинной случайной строки", () => {
    const v = buildDBezKlyucha(D_BEZ_KLYUCHA_INPUT);
    const code = v.examples.code.map((l) => l.text);
    expect(code.filter((t) => t.startsWith("KEY="))).toEqual([`KEY="${KEY_PLACEHOLDER}"`]);
    expect(code.join("\n")).not.toMatch(/Bearer [A-Za-z0-9_-]{8,}/);                  // после Bearer только $KEY
    for (const s of visible(v)) expect(s, s).not.toMatch(/[\w.-]+@[\w-]+\.\w+|\+?\d[\d\s()-]{8,}|\b[A-Za-z0-9_-]{24,}\b|\b(?:sk|pk|rl|key)_[A-Za-z0-9]{8,}/i);
    expect(v.account.company).toMatch(/\(условно\)$/);
    expect(v.note).toBe("Макет · данные условные");
  });

  it("пример кода: выделены ровно три строки отправки планировки; шаги 1 и 2 подписаны; адрес API и номер планировки как в макете", () => {
    const { code } = buildDBezKlyucha(D_BEZ_KLYUCHA_INPUT).examples;
    expect(code.filter((l) => l.highlight).map((l) => l.text.trim().slice(0, 12))).toEqual(["curl -s -X P", "-H \"Authoriz", "-F \"file=@pl"]);
    expect(code.filter((l) => l.text.startsWith("#")).map((l) => l.text)).toEqual([
      "# Шаг 1 — отправить планировку; ответ — номер задания",
      "# Шаг 2 — спрашиваем статус раз в 30 секунд",
    ]);
    expect(code.some((l) => l.text === 'API="https://api.rem-lab.online/partner/v1"')).toBe(true);
    expect(code.some((l) => l.text.includes("externalRef=flat-1024"))).toBe(true);
  });

  it("меню: три группы, 13 пунктов, текущий — один, «Инструкция для программиста» в группе «Справка»; текущий раздел оглавления — «Примеры кода»", () => {
    const v = buildDBezKlyucha(D_BEZ_KLYUCHA_INPUT);
    expect(v.menu.map((g) => [g.title, g.items.length])).toEqual([["Работа", 3], ["Деньги", 8], ["Справка", 2]]);
    expect(v.menu.flatMap((g) => g.items.filter((i) => i.current).map((i) => `${g.title}/${i.label}`))).toEqual(["Справка/Инструкция для программиста"]);
    expect(v.toc.current).toBe("Примеры кода");
    expect(v.toc.items).toContain(v.toc.current);
    expect(v.examples.tabs.labels).toContain(v.examples.tabs.active);
  });

  it("вход не из этого состояния — ошибка, а не молчаливая подмена: ключи есть, есть ошибка создания, другое состояние, экран, язык", () => {
    expect(bad({ keys: ["ключ-1"] })).toThrow(/ключей быть не должно/);
    expect(bad({ keyError: "Не получилось создать ключ. Попробуйте ещё раз." })).toThrow(/d-oshibka/);
    expect(bad({ state: "d-spisok" })).toThrow(/d-spisok/);
    expect(bad({ screen: "m8" })).toThrow(/m8/);
    expect(bad({ language: "Python" })).toThrow(/только на cURL/);
  });

  it("на экране нет мусора: пустых строк (кроме пустых строк кода), undefined/null/NaN/[object, внутренних номеров задач и решений", () => {
    const v = buildDBezKlyucha(D_BEZ_KLYUCHA_INPUT);
    const codeBlank = v.examples.code.filter((l) => l.text === "").length;
    expect(codeBlank).toBe(2);
    for (const s of visible(v).filter((x) => x !== "")) {
      expect(s.trim().length, JSON.stringify(s)).toBeGreaterThan(0);
      expect(s, s).not.toMatch(/undefined|null|NaN|\[object|\bZ\d{3,}\b|\bT-\d{6,}|\bADR-\d+/);
    }
  });
});
