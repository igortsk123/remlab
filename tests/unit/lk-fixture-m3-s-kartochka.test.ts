// Z3321 (план Астры №511, тип А, M3 «Ссылки покупателей» в «Админ», состояние «Карточка ссылки» s-kartochka): данные состояния собираются из известных входных, результат предсказуем.
// Ожидаемый вид — литерал из макета (maket-vse/vozdukh/m3) и izvlecheno.json (ключ m3, s-kartochka), не вывод самой функции.
import { describe, expect, it } from "vitest";
import {
  M3_BUTTONS,
  M3_DEVICE,
  M3_EVENT,
  M3_MONTH_SHORT,
  M3_S_KARTOCHKA_EXPECTED,
  M3_S_KARTOCHKA_INPUT,
  buildM3SKartochka,
  clock,
  duration,
  parseIso,
  plural,
  shortDate,
  type M3SKartochkaInput,
  type M3SKartochkaView,
  type M3Visit,
} from "@/tests/unit/fixtures/lk/m3/s-kartochka";

const withInput = (rest: Partial<M3SKartochkaInput>): M3SKartochkaInput => ({ ...M3_S_KARTOCHKA_INPUT, ...rest });
const withVisit = (rest: Partial<M3Visit>): M3SKartochkaInput => withInput({ visits: [{ ...M3_S_KARTOCHKA_INPUT.visits[0]!, ...rest }] });
const build = (i: M3SKartochkaInput) => buildM3SKartochka(i);

/** Видимые подписи карточки по порядку сверху вниз, как их выгружает izvlecheno.json для s-kartochka (без меню). */
function labelsOf(v: M3SKartochkaView): string[] {
  const out = [v.back, v.title, v.id, v.lead, v.status.label, v.card.heading];
  for (const r of v.card.rows) out.push(r.label, r.value);
  out.push(...v.card.buttons, v.visits.heading, v.visits.badge);
  for (const x of v.visits.list) {
    out.push(x.header);
    for (const e of x.events) out.push(e.label, e.detail);
  }
  out.push(v.demo);
  return out;
}

describe("Z3321 · M3 s-kartochka: вид целиком", () => {
  it("из входных макета получается вид макета, слово в слово", () => {
    expect(build(M3_S_KARTOCHKA_INPUT)).toEqual(M3_S_KARTOCHKA_EXPECTED);
  });

  it("подписи идут в порядке izvlecheno.json (ключ m3, s-kartochka) и совпадают с ним", () => {
    expect(labelsOf(build(M3_S_KARTOCHKA_INPUT))).toEqual([
      "‹ Ссылки покупателей", "Ссылка", "7F3K-2Q", "Этажи · Иванова А. · 30 дек, 14:31", "опубликована", "Ссылка",
      "Визитов", "12 · повторных 4", "Копировали", "2 раза", "Тур действует", "до 30 мар", "Загрузка", "7F3K-2Q",
      "Открыть загрузку", "Открыть тур", "Визиты", "подробно — только владельцу",
      "30 дек, 18:40 · телефон · 4 мин 10 с", "Комната", "Гостиная", "3D-прогулка", "Гостиная", "Заменил", "№ 10588 → № 20611", "Ушёл в магазин", "divan.ru",
      "30 дек, 15:12 · ПК · 1 мин 20 с", "Комната", "Спальня", "Фото", "Спальня, кадр 2",
      "Макет · данные условные",
    ]);
  });

  it("повторная сборка даёт то же самое (чистая функция), а вход не меняется", () => {
    const before = JSON.stringify(M3_S_KARTOCHKA_INPUT);
    expect(build(M3_S_KARTOCHKA_INPUT)).toEqual(build(M3_S_KARTOCHKA_INPUT));
    expect(JSON.stringify(M3_S_KARTOCHKA_INPUT)).toBe(before);
  });

  it("загрузка показана моноширинным, остальные строки — нет; кнопок две и в порядке макета", () => {
    const v = build(M3_S_KARTOCHKA_INPUT);
    expect(v.card.rows.map((r) => r.mono)).toEqual([false, false, false, true]);
    expect(v.card.buttons).toEqual(["Открыть загрузку", "Открыть тур"]);
    expect([...M3_BUTTONS]).toEqual(v.card.buttons);
  });

  it("визиты идут в порядке входа (новые сверху) и не пересортировываются", () => {
    const [a, b] = M3_S_KARTOCHKA_INPUT.visits;
    const v = build(withInput({ visits: [b!, a!] }));
    expect(v.visits.list.map((x) => x.header.slice(0, 13))).toEqual(["30 дек, 15:12", "30 дек, 18:40"]);
  });

  it("в данных нет секретов, телефонов и почты", () => {
    const text = JSON.stringify(build(M3_S_KARTOCHKA_INPUT));
    expect(text).not.toMatch(/секрет|пароль|\btoken|\bBearer|\bsk-|\brl_|api[_-]?key|secret/i);
    expect(text).not.toMatch(/(\+7|\b8)[\s(-]*\d{3}[\s)-]*\d{3}/);
    expect(text).not.toMatch(/@/);
  });
});

describe("Z3321 · M3 s-kartochka: шапка и блок «Ссылка»", () => {
  it("строка под заголовком: компания · менеджер · день, время создания", () => {
    expect(build(withInput({ company: "Мебель-Юг", manager: "Петров Б.", created: { date: "2027-01-05", time: "09:07" } })).lead).toBe("Мебель-Юг · Петров Б. · 5 янв, 09:07");
  });

  it("визиты: число · повторных число; повторных 0 и равно всем — оба допустимы", () => {
    expect(build(withInput({ visitsTotal: 0, visitsRepeat: 0, visits: [] })).card.rows[0]!.value).toBe("0 · повторных 0");
    expect(build(withInput({ visitsTotal: 5, visitsRepeat: 5, visits: [] })).card.rows[0]!.value).toBe("5 · повторных 5");
  });

  it("«Копировали»: 0 раз, 1 раз, 2 раза, 5 раз, 11 раз, 21 раз, 22 раза", () => {
    const val = (n: number) => build(withInput({ copied: n })).card.rows[1]!.value;
    expect([0, 1, 2, 4, 5, 11, 12, 21, 22, 25, 101, 111].map(val)).toEqual([
      "0 раз", "1 раз", "2 раза", "4 раза", "5 раз", "11 раз", "12 раз", "21 раз", "22 раза", "25 раз", "101 раз", "111 раз",
    ]);
  });

  it("«Тур действует»: «до» и короткая дата; граница месяцев и года", () => {
    const val = (d: string) => build(withInput({ tourUntil: d })).card.rows[2]!.value;
    expect(val("2027-03-30")).toBe("до 30 мар");
    expect(val("2027-01-01")).toBe("до 1 янв");
    expect(val("2026-12-31")).toBe("до 31 дек");
    expect(val("2027-05-09")).toBe("до 9 мая");
  });

  it("номер загрузки берётся из входа, а не равен номеру ссылки", () => {
    expect(build(withInput({ uploadId: "9ZZZ-11" })).card.rows[3]).toEqual({ label: "Загрузка", value: "9ZZZ-11", mono: true });
  });

  it("плашка статуса: «опубликована», тон «успех»", () => {
    expect(build(M3_S_KARTOCHKA_INPUT).status).toEqual({ label: "опубликована", tone: "success" });
  });
});

describe("Z3321 · M3 s-kartochka: блок «Визиты»", () => {
  it("заголовок визита: день, время · устройство · длительность", () => {
    expect(build(withVisit({ date: "2027-02-03", start: "07:05", device: "pc", durationSec: 59 })).visits.list[0]!.header).toBe("3 фев, 07:05 · ПК · 59 с");
  });

  it("устройства: телефон и ПК", () => {
    expect(M3_DEVICE).toEqual({ phone: "телефон", pc: "ПК" });
  });

  it("подписи событий — как в макете", () => {
    expect(M3_EVENT).toEqual({ room: "Комната", walk: "3D-прогулка", photo: "Фото", replaced: "Заменил", shop: "Ушёл в магазин" });
  });

  it("«Заменил» показывает оба номера товара со стрелкой", () => {
    const v = build(withVisit({ events: [{ time: "10:00", kind: "replaced", from: 1, to: 999999 }] }));
    expect(v.visits.list[0]!.events[0]).toEqual({ time: "10:00", label: "Заменил", detail: "№ 1 → № 999999" });
  });

  it("визит без событий допустим: заголовок есть, список пуст", () => {
    const v = build(withVisit({ events: [] }));
    expect(v.visits.list[0]!.events).toEqual([]);
    expect(v.visits.list[0]!.header).toContain("телефон");
  });

  it("подробных визитов нет совсем — список пуст, заголовок и плашка «только владельцу» остаются", () => {
    const v = build(withInput({ visits: [] }));
    expect(v.visits.list).toEqual([]);
    expect(v.visits.heading).toBe("Визиты");
    expect(v.visits.badge).toBe("подробно — только владельцу");
  });

  it("события внутри визита идут в порядке входа и не пересортировываются по времени", () => {
    const v = build(withVisit({ events: [
      { time: "18:44", kind: "shop", detail: "divan.ru" },
      { time: "18:40", kind: "room", detail: "Гостиная" },
      { time: "18:43", kind: "photo", detail: "Кадр 1" },
    ] }));
    expect(v.visits.list[0]!.events.map((e) => e.time)).toEqual(["18:44", "18:40", "18:43"]);
    expect(v.visits.list[0]!.events.map((e) => e.label)).toEqual(["Ушёл в магазин", "Комната", "Фото"]);
  });

  it("время события сохраняется как есть, по порядку входа", () => {
    const v = build(M3_S_KARTOCHKA_INPUT);
    expect(v.visits.list[0]!.events.map((e) => e.time)).toEqual(["18:40", "18:41", "18:43", "18:44"]);
  });
});

describe("Z3321 · M3 s-kartochka: длительность, падеж, даты", () => {
  it("длительность: секунды, минуты с секундами, ровные минуты, часы", () => {
    expect([0, 1, 59, 60, 80, 250, 300, 3599, 3600, 3660, 7200, 7320].map(duration)).toEqual([
      "0 с", "1 с", "59 с", "1 мин", "1 мин 20 с", "4 мин 10 с", "5 мин", "59 мин 59 с", "1 ч", "1 ч 1 мин", "2 ч", "2 ч 2 мин",
    ]);
  });

  it("длительность: дробная, отрицательная и нечисло — ошибка", () => {
    for (const bad of [1.5, -1, Number.NaN, Infinity]) expect(() => duration(bad)).toThrow(RangeError);
  });

  it("падеж: 1 / 2–4 / 5–20 / 21 / 22 / 11–14", () => {
    const f = (n: number) => plural(n, "раз", "раза", "раз");
    expect([1, 2, 3, 4, 5, 10, 11, 12, 13, 14, 20, 21, 22, 24, 25, 100, 101, 102, 111, 112].map(f)).toEqual([
      "раз", "раза", "раза", "раза", "раз", "раз", "раз", "раз", "раз", "раз", "раз", "раз", "раза", "раза", "раз", "раз", "раз", "раза", "раз", "раз",
    ]);
    expect(plural(3, "a", "b", "c")).toBe("b");
    expect(plural(7, "a", "b", "c")).toBe("c");
    expect(plural(21, "a", "b", "c")).toBe("a");
  });

  it("падеж: круглые числа (0, 10, 20, 30, 100, 110) — «много», а не «один» (слова разные, чтобы «один» и «много» не совпали)", () => {
    for (const n of [0, 10, 20, 30, 40, 100, 110, 1000]) expect(plural(n, "a", "b", "c"), String(n)).toBe("c");
  });

  it("падеж: отрицательное число склоняется как по модулю (−1, −2, −5, −11, −21, −22)", () => {
    expect(plural(-1, "a", "b", "c")).toBe("a");
    expect(plural(-2, "a", "b", "c")).toBe("b");
    expect(plural(-5, "a", "b", "c")).toBe("c");
    expect(plural(-11, "a", "b", "c")).toBe("c");
    expect(plural(-21, "a", "b", "c")).toBe("a");
    expect(plural(-22, "a", "b", "c")).toBe("b");
  });

  it("месяцы: двенадцать коротких названий по порядку", () => {
    expect([...M3_MONTH_SHORT]).toEqual(["янв", "фев", "мар", "апр", "мая", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"]);
    expect(M3_MONTH_SHORT).toHaveLength(12);
  });

  it("короткая дата: все месяцы, без нуля у дня", () => {
    expect(shortDate("2027-01-01")).toBe("1 янв");
    expect(shortDate("2027-12-09")).toBe("9 дек");
    expect(shortDate("2028-02-29")).toBe("29 фев");
  });

  it("parseIso: 29 февраля — только в високосный год; несуществующие даты и не тот вид — ошибка", () => {
    expect(parseIso("2028-02-29")).toEqual({ y: 2028, m: 2, d: 29 });
    for (const bad of ["2027-02-29", "2027-13-01", "2027-00-10", "2027-04-31", "2027-1-1", "30.12.2026", "2027-01-01T00:00", "", "вчера"]) expect(() => parseIso(bad)).toThrow(RangeError);
  });

  it("parseIso: мусор перед датой или после неё и пятизначный год — ошибка (проверка всей строки)", () => {
    for (const bad of ["12027-01-01", "x2027-01-01", " 2027-01-01", "2027-01-01x", "2027-01-011"]) expect(() => parseIso(bad)).toThrow(RangeError);
    expect(() => shortDate("12027-01-01")).toThrow(RangeError);
  });

  it("clock: 00:00 и 23:59 годятся, 24:00, 7:05, 12:60 и мусор — ошибка", () => {
    expect(clock("00:00")).toBe("00:00");
    expect(clock("23:59")).toBe("23:59");
    for (const bad of ["24:00", "7:05", "12:60", "12:5", "", "полдень", "12:00:00"]) expect(() => clock(bad)).toThrow(RangeError);
  });
});

describe("Z3321 · M3 s-kartochka: плохой вход — ошибка, а не тихая подмена", () => {
  it("номер ссылки и загрузки — 4 + 2 знака через дефис", () => {
    for (const bad of ["", "7f3k-2q", "7F3K2Q", "7F3K-2", "7F3K-2QQ", "7F3-K2Q", "XX7F3K-2Q", "-7F3K-2Q", " 7F3K-2Q", "7F3K-2Q "]) {
      expect(() => build(withInput({ id: bad }))).toThrow(RangeError);
      expect(() => build(withInput({ uploadId: bad }))).toThrow(RangeError);
    }
  });

  it("неизвестный статус — ошибка", () => {
    expect(() => build(withInput({ status: "draft" as never }))).toThrow(RangeError);
    expect(() => build(withInput({ status: "constructor" as never }))).toThrow(RangeError);
  });

  it("пустая компания или менеджер — ошибка", () => {
    expect(() => build(withInput({ company: "" }))).toThrow(RangeError);
    expect(() => build(withInput({ company: "  " }))).toThrow(RangeError);
    expect(() => build(withInput({ manager: "" }))).toThrow(RangeError);
    expect(() => build(withInput({ manager: "   " }))).toThrow(RangeError);
    expect(() => build(withInput({ manager: "\t" }))).toThrow(RangeError);
  });

  it("счётчики: дробные, отрицательные — ошибка; повторных больше всех — ошибка; подробных визитов больше всех — ошибка", () => {
    expect(() => build(withInput({ visitsTotal: -1, visitsRepeat: 0 }))).toThrow(RangeError);
    expect(() => build(withInput({ visitsTotal: 1.5 }))).toThrow(RangeError);
    expect(() => build(withInput({ visitsRepeat: -1 }))).toThrow(RangeError);
    expect(() => build(withInput({ copied: -1 }))).toThrow(RangeError);
    expect(() => build(withInput({ copied: 0.5 }))).toThrow(RangeError);
    expect(() => build(withInput({ visitsTotal: 3, visitsRepeat: 4, visits: [] }))).toThrow(RangeError);
    expect(() => build(withInput({ visitsTotal: 1, visitsRepeat: 0 }))).toThrow(RangeError); // во входе два подробных визита, всего один
  });

  it("плохая дата создания, окончания тура и визита — ошибка", () => {
    expect(() => build(withInput({ created: { date: "2026-02-30", time: "10:00" } }))).toThrow(RangeError);
    expect(() => build(withInput({ created: { date: "2026-12-30", time: "25:00" } }))).toThrow(RangeError);
    expect(() => build(withInput({ tourUntil: "30.03.2027" }))).toThrow(RangeError);
    expect(() => build(withVisit({ date: "2026-13-01" }))).toThrow(RangeError);
    expect(() => build(withVisit({ start: "18:70" }))).toThrow(RangeError);
    expect(() => build(withVisit({ durationSec: -5 }))).toThrow(RangeError);
  });

  it("неизвестное устройство и неизвестное событие — ошибка", () => {
    expect(() => build(withVisit({ device: "tablet" as never }))).toThrow(RangeError);
    expect(() => build(withVisit({ device: "toString" as never }))).toThrow(RangeError);
    expect(() => build(withVisit({ events: [{ time: "10:00", kind: "click" as never, detail: "x" }] }))).toThrow(RangeError);
    expect(() => build(withVisit({ events: [{ time: "10:00", kind: "constructor" as never, detail: "x" }] }))).toThrow(RangeError);
  });

  it("у события: плохое время, пустая подпись, плохой адрес магазина, плохие номера товаров — ошибка", () => {
    expect(() => build(withVisit({ events: [{ time: "9:00", kind: "room", detail: "Гостиная" }] }))).toThrow(RangeError);
    expect(() => build(withVisit({ events: [{ time: "10:00", kind: "room", detail: " " }] }))).toThrow(RangeError);
    for (const host of ["", "divan", "https://divan.ru", "divan.ru/x", "DIVAN.RU", "div an.ru", "divan.r", "divan.", ".ru", "a.b", "divan.12", "divan.r2", "10.0.0.11"]) expect(() => build(withVisit({ events: [{ time: "10:00", kind: "shop", detail: host }] }))).toThrow(RangeError);
    for (const [from, to] of [[0, 5], [5, 0], [1.5, 2], [-1, 2], [Number.NaN, 2]] as const) expect(() => build(withVisit({ events: [{ time: "10:00", kind: "replaced", from, to }] }))).toThrow(RangeError);
  });

  it("адрес магазина с поддоменом и дефисом годится", () => {
    const v = build(withVisit({ events: [{ time: "10:00", kind: "shop", detail: "shop.mebel-yug.ru" }] }));
    expect(v.visits.list[0]!.events[0]!.detail).toBe("shop.mebel-yug.ru");
  });
});
