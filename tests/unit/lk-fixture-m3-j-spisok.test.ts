// Z3311 (план Астры №496, тип А): состояние «j-spisok» экрана M3 «Журнал просмотров» (Админ) собирается из известного входа, результат предсказуем.
import { describe, expect, it } from "vitest";

import {
  J_SPISOK_INPUT,
  M3_JOURNAL_TEXTS,
  PARTNER_NONE,
  jSpisokDefaultView,
  journalListView,
  pagesOf,
  type JournalInput,
} from "./fixtures/lk/m3/j-spisok";

const copy = (): JournalInput => JSON.parse(JSON.stringify(J_SPISOK_INPUT)) as JournalInput;
const row = (n: number) => ({ at: `${n} янв, 10:00`, who: "Владелец", what: "Открыл карточку", upload: "AAAA-00", partner: "Партнёр" });
const rowsOf = (n: number) => Array.from({ length: n }, (_, i) => row(i + 1));

describe("M3 «Журнал просмотров»: состояние j-spisok", () => {
  it("из известного входа получается ровно этот вид (слова макета, «1–20 из 342», страница 1 из 18)", () => {
    const v = journalListView(copy());
    expect(v.state).toBe("j-spisok");
    expect(v.screen).toBe("m3");
    expect(v.heading).toBe("Журнал просмотров");
    expect(v.lead).toBe("Кто и когда смотрел ссылки.");
    expect(v.filter).toEqual({ placeholder: "Загрузка или партнёр", actionLabel: "Действие: все" });
    expect(v.counter).toBe("1–20 из 342");
    expect(v.table.headers).toEqual(["Когда ↓", "Кто", "Что сделал", "Загрузка", "Партнёр"]);
    expect(v.table.rows.map((r) => [r.at, r.who, r.what, r.upload, r.partnerLabel])).toEqual([
      ["30 дек, 15:02", "Владелец", "Показал ссылку менеджера", "7F3K-2Q", "Этажи"],
      ["30 дек, 15:01", "Владелец", "Скопировал ссылку покупателя", "7F3K-2Q", "Этажи"],
      ["30 дек, 15:00", "Владелец", "Открыл карточку", "7F3K-2Q", "Этажи"],
      ["30 дек, 11:47", "Админ · Ольга", "Выгрузил список в Excel", "Весь список", "—"],
      ["29 дек, 18:20", "Владелец", "Открыл ссылку покупателя", "9MDX-4T", "Пробная страница сайта"],
    ]);
    expect(v.pager).toEqual({
      prev: { label: "Назад", disabled: true },
      position: "1 из 18",
      next: { label: "Вперёд", disabled: false },
    });
    expect(v.demoNote).toBe("Макет · данные условные");
    expect(v.counts).toEqual({ pages: 18, from: 1, to: 20, rows: 5, columns: 5 });
    expect(jSpisokDefaultView()).toEqual(journalListView(J_SPISOK_INPUT));
  });

  it("страницы считаются по записям: 342 по 20 — 18 страниц, последняя неполная (2 записи); ровно 40 — 2", () => {
    expect([1, 19, 20, 21, 40, 41, 342].map((t) => pagesOf(t, 20))).toEqual([1, 1, 1, 2, 2, 3, 18]);
    const last = journalListView({ ...copy(), page: 18, rows: rowsOf(2) });
    expect(last.counter).toBe("341–342 из 342");
    expect(last.pager).toEqual({ prev: { label: "Назад", disabled: false }, position: "18 из 18", next: { label: "Вперёд", disabled: true } });
    expect(() => journalListView({ ...copy(), page: 18, rows: rowsOf(3) })).toThrow("rows");
    const mid = journalListView({ ...copy(), page: 2, rows: rowsOf(20) });
    expect(mid.counter).toBe("21–40 из 342");
    expect(mid.pager.prev.disabled).toBe(false);
    expect(mid.pager.next.disabled).toBe(false);
    const only = journalListView({ total: 1, page: 1, pageSize: 20, actionName: "все", rows: rowsOf(1) });
    expect(only.counter).toBe("1–1 из 1");
    expect(only.pager).toEqual({ prev: { label: "Назад", disabled: true }, position: "1 из 1", next: { label: "Вперёд", disabled: true } });
  });

  it("запись без партнёра показывается прочерком, с партнёром — его именем (с обрезкой пробелов)", () => {
    const v = journalListView({
      ...copy(),
      rows: [{ ...row(1), partner: null }, { ...row(2), partner: "  Этажи " }],
    });
    expect(v.table.rows.map((r) => r.partnerLabel)).toEqual([PARTNER_NONE, "Этажи"]);
    expect(PARTNER_NONE).toBe("—");
    expect(v.table.rows[0]?.partner).toBeNull();
  });

  it("выбранное действие попадает в подпись списка; пустое — ошибка", () => {
    expect(journalListView({ ...copy(), actionName: "открыл карточку" }).filter.actionLabel).toBe("Действие: открыл карточку");
    for (const bad of ["", "  "]) expect(() => journalListView({ ...copy(), actionName: bad }), JSON.stringify(bad)).toThrow("actionName");
  });

  it("плохой вход — ошибка, а не кривой экран: числа, страница за краем, пустые записи и пустые поля", () => {
    for (const total of [0, -1, 1.5, Number.NaN]) expect(() => journalListView({ ...copy(), total }), `total ${total}`).toThrow("total");
    for (const pageSize of [0, -5, 2.5]) expect(() => journalListView({ ...copy(), pageSize }), `pageSize ${pageSize}`).toThrow("pageSize");
    for (const page of [0, -1, 1.2]) expect(() => journalListView({ ...copy(), page }), `page ${page}`).toThrow("page");
    expect(() => journalListView({ ...copy(), page: 19 })).toThrow("страниц всего 18");
    expect(() => journalListView({ ...copy(), rows: [] })).toThrow("rows");
    expect(() => journalListView({ ...copy(), rows: rowsOf(21) })).toThrow("rows");
    for (const key of ["at", "who", "what", "upload"] as const) {
      expect(() => journalListView({ ...copy(), rows: [{ ...row(1), [key]: "  " }] }), key).toThrow(key);
    }
    expect(() => journalListView({ ...copy(), rows: [{ ...row(1), partner: "" }] })).toThrow("partner");
  });

  it("воспроизводимо: тот же вход — тот же вид; вход не меняется; вид не делит массивы с прошлым вызовом", () => {
    const input = copy();
    const before = JSON.stringify(input);
    const a = journalListView(input);
    expect(a).toEqual(journalListView(input));
    expect(JSON.stringify(input)).toBe(before);
    a.table.rows.length = 0;
    a.table.headers.push("лишний");
    a.pager.prev.disabled = false;
    const b = journalListView(input);
    expect(b.table.rows).toHaveLength(5);
    expect(b.table.headers).toHaveLength(5);
    expect(b.pager.prev.disabled).toBe(true);
    expect(M3_JOURNAL_TEXTS.headers).toHaveLength(5);
  });

  it("на экране нет ссылок, @, телефонов, ключей; каждое слово словаря на месте", () => {
    const all = JSON.stringify(jSpisokDefaultView());
    expect(all).not.toMatch(/https?:|@|\+\d|\d{6,}|token|secret/i);
    for (const [key, text] of Object.entries(M3_JOURNAL_TEXTS)) {
      for (const t of Array.isArray(text) ? text : [text]) expect(all, `${key}: ${t}`).toContain(t);
    }
  });
});
