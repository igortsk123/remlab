// Z3128 (план Астры №622): данные состояния m7/p-oshibka («Подписка не загрузилась») собираются из известных входных, вид предсказуем.
// Тест отличает правильное от неправильного: сверка с отдельным ожидаемым видом, границы входных, запрещённые слова, структура меню.
import { describe, expect, it } from "vitest";
import { P_OSHIBKA_EXPECTED, P_OSHIBKA_INPUT, buildPOshibka, type LoadCause, type PoshibkaInput, type PoshibkaView } from "./fixtures/lk/m7/p-oshibka";

const CAUSES: LoadCause[] = ["network", "server", "timeout"];
const withCause = (cause: LoadCause): PoshibkaInput => ({ ...P_OSHIBKA_INPUT, loadError: { cause } });

/** Все строки, которые человек увидит на экране. */
const visible = (v: PoshibkaView): string[] => [
  ...v.menu.flatMap((g) => [g.title, ...g.items.map((i) => i.label)]),
  v.account.company, v.account.person, v.account.logout,
  v.heading, v.lead, v.errorBox.title, v.errorBox.hint, v.errorBox.retryLabel, v.note,
];

describe("m7 / p-oshibka: данные состояния «подписка не загрузилась»", () => {
  it("из входных данных собирается ровно ожидаемый вид (сверка с отдельным литералом)", () => {
    expect(buildPOshibka(P_OSHIBKA_INPUT)).toEqual(P_OSHIBKA_EXPECTED);
  });

  it("воспроизводимо: два вызова — равные, но не один и тот же объект; вход не меняется", () => {
    const before = JSON.stringify(P_OSHIBKA_INPUT);
    const a = buildPOshibka(P_OSHIBKA_INPUT);
    const b = buildPOshibka(P_OSHIBKA_INPUT);
    expect(a).toEqual(b);
    expect(a).not.toBe(b);
    expect(a.menu).not.toBe(b.menu);
    a.menu[0]!.items[0]!.label = "испорчено";          // правка результата не портит следующую сборку и общий список меню
    expect(buildPOshibka(P_OSHIBKA_INPUT)).toEqual(P_OSHIBKA_EXPECTED);
    expect(JSON.stringify(P_OSHIBKA_INPUT)).toBe(before);
  });

  it("причина ошибки (сеть, сервер, время) пользователю не видна: для всех трёх вид один и тот же", () => {
    for (const c of CAUSES) expect(buildPOshibka(withCause(c)), c).toEqual(P_OSHIBKA_EXPECTED);
  });

  it("это именно ошибка: счётчиков нет (null, а не «0»), не «пусто», есть кнопка «Повторить» и подсказка, что делать", () => {
    const v = buildPOshibka(P_OSHIBKA_INPUT);
    expect(v.counters).toBeNull();
    expect(v.error).toBe(true);
    expect(v.empty).toBe(false);
    expect(v.errorBox.retryLabel).toBe("Повторить");
    expect(v.errorBox.title).toBe("Подписка не загрузилась.");
    expect(v.errorBox.hint).toBe("Проверьте соединение.");
    expect(v.heading).toBe("Подписка");
  });

  it("меню: три группы в порядке макета, 13 пунктов, текущий — ровно один, и это «Подписка» в группе «Деньги»", () => {
    const v = buildPOshibka(P_OSHIBKA_INPUT);
    expect(v.menu.map((g) => g.title)).toEqual(["Работа", "Деньги", "Справка"]);
    expect(v.menu.map((g) => g.items.length)).toEqual([3, 8, 2]);
    const current = v.menu.flatMap((g) => g.items.filter((i) => i.current).map((i) => `${g.title}/${i.label}`));
    expect(current).toEqual(["Деньги/Подписка"]);
  });

  it("вход не из этого состояния — ошибка, а не молчаливая подмена: подписка загружена, другой экран, другое состояние, неизвестная причина", () => {
    const bad = (o: Record<string, unknown>) => () => buildPOshibka({ ...P_OSHIBKA_INPUT, ...o } as unknown as PoshibkaInput);
    expect(bad({ subscription: { status: "active" } })).toThrow(/подписка не должна быть загружена/);
    expect(bad({ screen: "m8" })).toThrow(/m8/);
    expect(bad({ state: "p-est" })).toThrow(/p-est/);
    expect(bad({ loadError: { cause: "вирус" } })).toThrow(/неизвестная причина/);
  });

  it("на экране нет внутренних слов и мусора: кодов ошибок, технических слов, пустых и «undefined/null/NaN» строк", () => {
    const words = visible(buildPOshibka(P_OSHIBKA_INPUT));
    for (const s of words) {
      expect(s.trim().length, JSON.stringify(s)).toBeGreaterThan(0);
      expect(s, s).not.toMatch(/undefined|null|NaN|\[object|\b(?:HTTP|API|JSON|SQL|ECONN\w*|timeout|fetch|stack)\b|\b[45]\d\d\b/i);
      expect(s, s).not.toMatch(/\bZ\d{3,}\b|\bT-\d{6,}|\bADR-\d+/);       // внутренние номера задач и решений
    }
  });

  it("данные условные и без секретов: компания помечена «(условно)», в строках нет почты, телефона, ссылок и длинных ключей", () => {
    const v = buildPOshibka(P_OSHIBKA_INPUT);
    expect(v.account.company).toMatch(/\(условно\)$/);
    expect(v.note).toBe("Макет · данные условные");
    for (const s of visible(v)) expect(s, s).not.toMatch(/@|https?:|\+?\d[\d\s()-]{8,}|[A-Za-z0-9_-]{24,}/);
  });
});
