// Z3273 (план Астры №184, тип А): состояние «lk-pusto» экрана «Подключение сайта» (M9b) собирается из известного входа, результат предсказуем.
import { describe, expect, it } from "vitest";

import {
  LK_PUSTO_INPUT,
  M9B_CURRENT_ITEM,
  M9B_MENU,
  M9B_PUSTO_TEXTS,
  lkPustoDefaultView,
  lkPustoView,
} from "./fixtures/lk/m9b/lk-pusto";

const ITEMS = [
  "Задания", "Подключение сайта", "Компания",
  "Лимит", "История", "Отчёт", "Возврат остатка", "Отчёт для акта", "Месячный акт", "Подписка", "Доход по ссылкам",
  "Инструкция для программиста",
];

describe("M9b «Подключение сайта»: состояние lk-pusto", () => {
  it("из известного входа получается ровно этот вид (слова макета, порядок меню, пустое место с одним действием)", () => {
    const v = lkPustoView({ company: "ООО «Мебель-Юг» (условно)", person: "Анна К.", role: "администратор", sitesCount: 0 });
    expect(v.state).toBe("lk-pusto");
    expect(v.screen).toBe("m9b");
    expect(v.logo).toBe("RemLab Кабинет");
    expect(v.company).toBe("ООО «Мебель-Юг» (условно)");
    expect(v.account).toEqual({ text: "Анна К. · администратор", logout: "Выйти" });
    expect(v.heading).toBe("Подключение сайта");
    expect(v.lead).toBe("Где открывается окно с квартирой.");
    expect(v.empty).toEqual({
      title: "Сайтов пока нет",
      text: "Окно пока нигде не откроется. Пришлите адрес сайта в чат.",
      action: { label: "Написать в чат", kind: "primary" },
    });
    expect(v.demoNote).toBe("Макет · данные условные");
    expect(v.menuButtonLabel).toBe("Меню");
    expect(v.menu.map((g) => g.group)).toEqual(["Работа", "Деньги", "Справка"]);
    expect(v.menu.flatMap((g) => g.items.map((i) => i.label))).toEqual(ITEMS);
    expect(v.counts).toEqual({ groups: 3, items: 12, current: 1, sites: 0, actions: 1 });
    expect(lkPustoDefaultView()).toEqual(lkPustoView(LK_PUSTO_INPUT));
  });

  it("весь вид целиком равен литералу, записанному вручную: ни лишнего поля, ни пропавшего (Z3934, поломка №19 p15)", () => {
    // Литерал переписан руками с макета, не вызовом функции: toStrictEqual ловит и лишнее поле (даже со значением undefined), и пропавшее, на любом уровне.
    const item = (label: string, current = false) => ({ label, current });
    expect(lkPustoDefaultView()).toStrictEqual({
      state: "lk-pusto",
      screen: "m9b",
      logo: "RemLab Кабинет",
      menu: [
        { group: "Работа", items: [item("Задания"), item("Подключение сайта", true), item("Компания")] },
        {
          group: "Деньги",
          items: [
            item("Лимит"), item("История"), item("Отчёт"), item("Возврат остатка"),
            item("Отчёт для акта"), item("Месячный акт"), item("Подписка"), item("Доход по ссылкам"),
          ],
        },
        { group: "Справка", items: [item("Инструкция для программиста")] },
      ],
      company: "ООО «Мебель-Юг» (условно)",
      account: { text: "Анна К. · администратор", logout: "Выйти" },
      heading: "Подключение сайта",
      lead: "Где открывается окно с квартирой.",
      empty: {
        title: "Сайтов пока нет",
        text: "Окно пока нигде не откроется. Пришлите адрес сайта в чат.",
        action: { label: "Написать в чат", kind: "primary" },
      },
      demoNote: "Макет · данные условные",
      menuButtonLabel: "Меню",
      counts: { groups: 3, items: 12, current: 1, sites: 0, actions: 1 },
    });
  });

  it("текущий пункт меню один — «Подключение сайта», в группе «Работа»", () => {
    const v = lkPustoDefaultView();
    const current = v.menu.flatMap((g) => g.items.filter((i) => i.current).map((i) => `${g.group}/${i.label}`));
    expect(current).toEqual(["Работа/Подключение сайта"]);
    expect(M9B_CURRENT_ITEM).toBe("Подключение сайта");
  });

  it("воспроизводимо: тот же вход — тот же вид; вход не меняется; вид не делит массивы с прошлым вызовом", () => {
    const input = { company: "Компания", person: "Человек", role: "администратор", sitesCount: 0 };
    const before = JSON.stringify(input);
    const a = lkPustoView(input);
    expect(a).toEqual(lkPustoView(input));
    expect(JSON.stringify(input)).toBe(before);
    a.menu[0]?.items.push({ label: "лишний", current: true });
    a.menu.length = 0;
    const b = lkPustoView(input);
    expect(b.menu).toHaveLength(3);
    expect(b.menu[0]?.items).toHaveLength(3);
    expect(M9B_MENU[0]?.items).toHaveLength(3);
  });

  it("входные данные попадают на экран: компания, человек и роль меняют только свои места", () => {
    const base = lkPustoDefaultView();
    const other = lkPustoView({ company: "  Другая компания  ", person: " Иван ", role: "менеджер", sitesCount: 0 });
    expect(other.company).toBe("Другая компания");
    expect(other.account.text).toBe("Иван · менеджер");
    expect({ ...other, company: base.company, account: base.account }).toEqual(base);
  });

  it("пустое название, имя или роль — ошибка, а не пустая подпись", () => {
    for (const key of ["company", "person", "role"] as const) {
      for (const bad of ["", "   ", "\n"]) {
        expect(() => lkPustoView({ ...LK_PUSTO_INPUT, [key]: bad }), `${key} ${JSON.stringify(bad)}`).toThrow(key);
      }
    }
  });

  it("это состояние только для «сайтов нет»: один и больше — не lk-pusto; дробь и минус — ошибка входа", () => {
    for (const n of [1, 2, 50]) expect(() => lkPustoView({ ...LK_PUSTO_INPUT, sitesCount: n }), String(n)).toThrow("lk-spisok");
    for (const n of [-1, 0.5, Number.NaN]) expect(() => lkPustoView({ ...LK_PUSTO_INPUT, sitesCount: n }), String(n)).toThrow("sitesCount");
    expect(lkPustoView({ ...LK_PUSTO_INPUT, sitesCount: 0 }).counts.sites).toBe(0);
  });

  it("на экране нет адресов, ключей, телефонов и настоящих людей; каждое слово словаря на месте", () => {
    const all = JSON.stringify(lkPustoDefaultView());
    expect(all).not.toMatch(/https?:|@|\+\d|\d{6,}|token|secret|\.ru\b|\.com\b/i);
    for (const [key, text] of Object.entries(M9B_PUSTO_TEXTS)) expect(all, key).toContain(text);
    for (const label of ITEMS) expect(all, label).toContain(label);
  });
});
