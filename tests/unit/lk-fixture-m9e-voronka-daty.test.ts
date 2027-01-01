// Z3293 (план Астры №259, тип А, M9e): состояние «voronka-daty» (неверные даты в отчёте, вкладка «Воронка») собирается из известного входа, результат предсказуем.
import { describe, expect, it } from "vitest";

import {
  VORONKA_DATY_INPUT,
  VORONKA_DATY_TEXTS,
  VORONKA_TABS,
  formatDay,
  periodError,
  voronkaDatyStateView,
  voronkaDatyView,
} from "./fixtures/lk/m9e/voronka-daty";

describe("Отчёт, вкладка «Воронка»: состояние voronka-daty", () => {
  it("из известного входа получается ровно этот вид (слова макета, даты «ДД.ММ.ГГГГ», «По» помечено неверным, итогов нет)", () => {
    expect(voronkaDatyView({ from: "2026-12-01", to: "2026-11-30" })).toEqual({
      state: "voronka-daty",
      title: "Отчёт",
      lead: "Списания и путь ссылок покупателей",
      tabs: [
        { label: "Для акта", current: false },
        { label: "Воронка", current: true },
      ],
      fields: [
        { kind: "from", label: "С", value: "01.12.2026", invalid: false },
        { kind: "to", label: "По", value: "30.11.2026", invalid: true },
      ],
      submit: { label: "Показать", disabled: false },
      error: { text: "Дата «По» раньше даты «С»", field: "to" },
      results: null,
      demoNote: "Макет · данные условные: компания «Лофт-Дом», сотрудники и числа придуманы.",
      counts: { tabs: 2, fields: 2, invalidFields: 1, errors: 1, results: 0 },
    });
    expect(voronkaDatyStateView()).toEqual(voronkaDatyView(VORONKA_DATY_INPUT));
  });

  it("воспроизводимо: тот же вход — тот же вид; вход не меняется; два вызова не делят общие массивы", () => {
    const input = { from: "2026-12-01", to: "2026-11-30" };
    const before = JSON.stringify(input);
    const a = voronkaDatyView(input);
    const b = voronkaDatyView(input);
    expect(a).toEqual(b);
    expect(JSON.stringify(input)).toBe(before);
    a.tabs[0]!.current = true;
    a.fields[1].value = "испорчено";
    expect(voronkaDatyView(input).tabs[0]!.current).toBe(false);
    expect(voronkaDatyView(input).fields[1].value).toBe("30.11.2026");
  });

  it("ошибка — только когда «По» раньше «С»: на день раньше — ошибка; в один день и позже — нет; даты считаются по календарю, не по тексту", () => {
    expect(periodError({ from: "2026-12-01", to: "2026-11-30" })).toBe("Дата «По» раньше даты «С»");
    expect(periodError({ from: "2026-12-01", to: "2026-12-01" })).toBeNull();
    expect(periodError({ from: "2026-12-01", to: "2026-12-30" })).toBeNull();
    // через границу года: «По» в прошлом году — ошибка, хотя число и месяц «больше»
    expect(periodError({ from: "2027-01-05", to: "2026-12-31" })).toBe("Дата «По» раньше даты «С»");
    expect(periodError({ from: "2026-12-31", to: "2027-01-05" })).toBeNull();
    // дни до 10-го: «09» раньше «10»
    expect(periodError({ from: "2026-12-10", to: "2026-12-09" })).not.toBeNull();
  });

  it("при верных датах это не состояние voronka-daty — ошибка, а не пустой экран с ложной подписью", () => {
    expect(() => voronkaDatyView({ from: "2026-12-01", to: "2026-12-30" })).toThrow("voronka");
    expect(() => voronkaDatyView({ from: "2026-12-01", to: "2026-12-01" })).toThrow("voronka");
  });

  it("неправильный вход — ошибка с именем поля: не та запись, несуществующий день, пустое", () => {
    for (const bad of ["", "01.12.2026", "2026-1-1", "2026-12-01T00:00", "2026-13-01", "2026-02-30", "2027-02-29", "вчера"]) {
      expect(() => voronkaDatyView({ from: bad, to: "2026-11-30" }), JSON.stringify(bad)).toThrow("from");
      expect(() => voronkaDatyView({ from: "2026-12-01", to: bad }), JSON.stringify(bad)).toThrow("to");
    }
    expect(formatDay("2028-02-29")).toBe("29.02.2028");
    expect(formatDay("2026-12-01")).toBe("01.12.2026");
  });

  it("отмечено неверным только поле «По»; поле «С» и кнопка «Показать» не закрываются", () => {
    const v = voronkaDatyStateView();
    expect(v.fields.map((f) => [f.kind, f.invalid])).toEqual([["from", false], ["to", true]]);
    expect(v.error.field).toBe("to");
    expect(v.submit).toEqual({ label: "Показать", disabled: false });
    expect(v.counts).toEqual({ tabs: 2, fields: 2, invalidFields: 1, errors: 1, results: 0 });
  });

  it("открыта одна вкладка — «Воронка»; вкладки идут в порядке макета; итогов на экране нет", () => {
    const v = voronkaDatyStateView();
    expect(v.tabs.map((t) => t.label)).toEqual([...VORONKA_TABS]);
    expect(v.tabs.filter((t) => t.current).map((t) => t.label)).toEqual(["Воронка"]);
    expect(v.results).toBeNull();
    const all = JSON.stringify(v);
    for (const word of ["Отправили ссылку", "По сотрудникам", "Данные собираем", "Всего"]) expect(all, word).not.toContain(word);
  });

  it("на экране нет настоящих людей, ключей и адресов: только слова макета и даты; каждое слово словаря на экране", () => {
    const all = JSON.stringify(voronkaDatyStateView());
    expect(all).not.toMatch(/https?:|@|\+\d|\d{7,}|token|secret/i);
    for (const [key, text] of Object.entries(VORONKA_DATY_TEXTS)) expect(all, key).toContain(text);
  });
});
