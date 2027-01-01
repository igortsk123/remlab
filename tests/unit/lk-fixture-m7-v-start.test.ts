// Z3134 (план Астры №640): данные состояния m7/v-start («Проверка подключения», старт) собираются из известных входных, вид предсказуем.
// Тест отличает правильное от неправильного: сверка с отдельным ожидаемым видом, какие кнопки доступны, счётчики, границы входных, секреты.
import { describe, expect, it } from "vitest";
import { V_START_EXPECTED, V_START_INPUT, buildVStart, type VStartInput, type VStartView } from "./fixtures/lk/m7/v-start";

/** Все строки, которые человек увидит на экране. */
const visible = (v: VStartView): string[] => [
  ...v.menu.flatMap((g) => [g.title, ...g.items.map((i) => i.label)]),
  v.account.company, v.account.person, v.account.logout,
  v.heading, v.lead, v.checkingAs.label, v.checkingAs.company,
  ...v.steps.flatMap((s) => [s.title, ...s.fields.flatMap((f) => [f.label, f.tip ?? "", f.placeholder ?? ""]), ...s.buttons.map((b) => b.label), ...s.texts]),
  v.note,
].filter((x) => x !== "");
const bad = (o: Record<string, unknown>) => () => buildVStart({ ...V_START_INPUT, ...o } as unknown as VStartInput);
const byLabel = (v: VStartView, label: string) => v.steps.flatMap((s) => s.buttons).find((b) => b.label === label);

describe("m7 / v-start: данные состояния «проверка подключения, старт»", () => {
  it("из входных данных собирается ровно ожидаемый вид (сверка с отдельным литералом)", () => {
    expect(buildVStart(V_START_INPUT)).toEqual(V_START_EXPECTED);
  });

  it("воспроизводимо: два вызова — равные, но не один объект; правка результата не портит следующую сборку; вход не меняется", () => {
    const before = JSON.stringify(V_START_INPUT);
    const a = buildVStart(V_START_INPUT);
    expect(a).toEqual(buildVStart(V_START_INPUT));
    expect(a).not.toBe(buildVStart(V_START_INPUT));
    a.menu[0]!.items[0]!.label = "испорчено";
    a.steps[1]!.buttons[0]!.enabled = false;
    a.steps[1]!.fields.pop();
    a.steps[2]!.texts.push("лишнее");
    expect(buildVStart(V_START_INPUT)).toEqual(V_START_EXPECTED);
    expect(JSON.stringify(V_START_INPUT)).toBe(before);
  });

  it("на старте доступны только две кнопки — «Остаток» (главная) и «Выбрать файл или фото»; загрузка, статус и тур закрыты", () => {
    const v = buildVStart(V_START_INPUT);
    expect(v.steps.flatMap((s) => s.buttons).filter((b) => b.enabled).map((b) => b.label)).toEqual(["Остаток", "Выбрать файл или фото"]);
    expect(v.steps.flatMap((s) => s.buttons).filter((b) => !b.enabled).map((b) => b.label)).toEqual(["Загрузить планировку", "Статус", "Открыть тур"]);
    expect(byLabel(v, "Остаток")).toEqual({ label: "Остаток", primary: true, enabled: true });
    expect(v.steps.flatMap((s) => s.buttons).filter((b) => b.primary)).toHaveLength(1);         // главная кнопка одна
  });

  it("счётчики равны тому, что на экране: 4 шага, 5 кнопок, 2 доступны, 3 закрыты", () => {
    const v = buildVStart(V_START_INPUT);
    expect(v.counters).toEqual({ steps: 4, buttons: 5, enabledButtons: 2, disabledButtons: 3 });
    const all = v.steps.flatMap((s) => s.buttons);
    expect(all).toHaveLength(v.counters.buttons);
    expect(all.filter((b) => b.enabled)).toHaveLength(v.counters.enabledButtons);
    expect(all.filter((b) => !b.enabled)).toHaveLength(v.counters.disabledButtons);
    expect(v.steps.map((s) => s.num)).toEqual([1, 2, 3, 4]);
    expect(v.steps).toHaveLength(v.counters.steps);
  });

  it("это старт, а не ответ и не ошибка: ни одного ответа в шагах, состояние пустое, error=false; подсказки закрытых шагов на месте", () => {
    const v = buildVStart(V_START_INPUT);
    expect(v.steps.every((s) => s.answer === null)).toBe(true);
    expect(v.empty).toBe(true);
    expect(v.error).toBe(false);
    expect(v.steps[2]!.texts).toEqual(["Сначала загрузите планировку."]);
    expect(v.steps[3]!.texts).toEqual(["Станет активной, когда статус — «Готово»."]);
    expect(v.steps[1]!.fields.map((f) => f.label)).toEqual(["Файл", "Номер · необязательно"]);
    expect(v.steps[1]!.fields[1]!.placeholder).toBe("проверка-<время>");                      // образец, а не введённый номер
  });

  it("меню: три группы, 13 пунктов, текущий один — «Справка/Проверка подключения»; проверка идёт от имени условной компании", () => {
    const v = buildVStart(V_START_INPUT);
    expect(v.menu.map((g) => [g.title, g.items.length])).toEqual([["Работа", 3], ["Деньги", 8], ["Справка", 2]]);
    expect(v.menu.flatMap((g) => g.items.filter((i) => i.current).map((i) => `${g.title}/${i.label}`))).toEqual(["Справка/Проверка подключения"]);
    expect(v.checkingAs).toEqual({ label: "Проверяем от имени", company: "ООО «Ромашка»" });
  });

  it("вид зависит от входных: другая компания проверки, другая компания и человек в меню — другие строки в тех же местах, остальное не меняется", () => {
    const v = buildVStart({ ...V_START_INPUT, checkAs: "ООО «Тюльпан» (условно)", company: "ИП Иванов (условно)", person: { name: "Пётр Л.", role: "сотрудник" } });
    expect(v.checkingAs.company).toBe("ООО «Тюльпан» (условно)");
    expect(v.account).toEqual({ company: "ИП Иванов (условно)", person: "Пётр Л. · сотрудник ·", logout: "Выйти" });
    expect({ ...v, checkingAs: V_START_EXPECTED.checkingAs, account: V_START_EXPECTED.account }).toEqual(V_START_EXPECTED);
  });

  it("вход не из этого состояния — ошибка, а не молчаливая подмена: есть ответ остатка, файл, ответ загрузки, статус, ссылка на тур; другой экран/состояние", () => {
    expect(bad({ limitAnswer: "Осталось 142 из 200" })).toThrow(/limitAnswer/);
    expect(bad({ pickedFile: "plan.pdf" })).toThrow(/pickedFile/);
    expect(bad({ uploadAnswer: "Принято" })).toThrow(/uploadAnswer/);
    expect(bad({ status: "Готово" })).toThrow(/status/);
    expect(bad({ tourUrl: "https://example.test/tur" })).toThrow(/tourUrl/);
    expect(bad({ limitAnswer: "x", status: "y" })).toThrow(/limitAnswer, status/);
    expect(bad({ state: "v-otvety" })).toThrow(/v-otvety/);
    expect(bad({ screen: "m8" })).toThrow(/m8/);
  });

  it("на экране нет мусора и секретов: пустых строк, undefined/null/NaN, внутренних номеров, ключей, почты, телефонов, ссылок; данные помечены условными", () => {
    const v = buildVStart(V_START_INPUT);
    for (const s of visible(v)) {
      expect(s.trim().length, JSON.stringify(s)).toBeGreaterThan(0);
      expect(s, s).not.toMatch(/undefined|null|NaN|\[object|\bZ\d{3,}\b|\bT-\d{6,}|\bADR-\d+/);
      expect(s, s).not.toMatch(/[\w.-]+@[\w-]+\.\w+|https?:|\+?\d[\d\s()-]{8,}|\b[A-Za-z0-9_-]{24,}\b|\b(?:sk|pk|rl|key)_[A-Za-z0-9]{8,}/i);
    }
    expect(v.account.company).toMatch(/\(условно\)$/);
    expect(v.note).toBe("Макет · данные условные");
  });
});
