// Z3127 (план Астры №619, тип А, M7, состояние «Есть подписка» p-est): данные состояния собираются из известных входных, результат предсказуем.
// Ожидаемый вид — литерал из макета (maket-vse/vozdukh/m7) и из izvlecheno.json (ключ m7, p-est), не вывод самой функции.
import { describe, expect, it } from "vitest";
import {
  M7_INVOICE_STATUS,
  M7_MONTH_LONG,
  M7_MONTH_SHORT,
  M7_P_EST_EXPECTED,
  M7_P_EST_INPUT,
  M7_SUB_STATUS,
  M7_TIPS,
  buildM7PEst,
  groupDigits,
  longDate,
  parseIso,
  shortDate,
  type M7PEstInput,
  type M7PEstView,
} from "@/tests/unit/fixtures/lk/m7/p-est";

const withInput = (rest: Partial<M7PEstInput>): M7PEstInput => ({ ...M7_P_EST_INPUT, ...rest });

/** Видимые подписи страницы по порядку сверху вниз (без меню), как их выгружает izvlecheno.json: строки с данными-числами из макета сюда не входят. */
function labelsOf(v: M7PEstView): string[] {
  const out: string[] = [v.title, v.lead, v.card.heading, v.card.status.label];
  // в izvlecheno.json нет только строки «200 × 150 ₽ = 30 000 ₽» (в ней нет слов) — её значение проверяется отдельно
  out.push(v.card.rows[0]!.label, v.card.rows[1]!.label, v.card.rows[1]!.value, v.card.rows[2]!.label, v.card.rows[2]!.value);
  out.push(v.card.rows[3]!.label, v.card.rows[3]!.value, v.card.rows[4]!.label, v.card.rows[4]!.value);
  if (v.card.change) out.push(v.card.change);
  out.push(...v.card.actions.map((a) => a.label));
  out.push(v.invoices.heading, v.invoices.partnerLabel, v.invoices.partnerCode, ...v.invoices.columns);
  for (const r of v.invoices.rows) {
    out.push(r.number, r.pack);
    if (r.advance) out.push(r.advance);
    out.push(r.status.label, r.action);
  }
  out.push(v.mail.label, v.demo);
  return out;
}

// Подписи страницы (без меню и без подсказок) из maket-vse/sverka-en-dannye/izvlecheno.json, m7 → p-est, menu=false, по порядку.
const IZVLECHENO_M7_P_EST = [
  "Подписка", "Счёт каждый месяц — без повторного оформления.", "Подписка П-0012", "Действует", "Пакет в месяц", "Счёт", "15-го числа", "Ближайший счёт", "15 января 2027",
  "Почта", "anna@romashka.example", "ЭДО", "Диадок, 2BE-0000", "С 15 февраля 2027: 250 в месяц, 10-го числа", "Изменить", "Отменить подписку", "Счета подписки", "Код партнёра", "RL-4F7K2",
  "Счёт", "Пакет", "Статус", "№ 27 от 15 дек.", "200 шт. · 30 000 ₽", "Оплачен", "Скачать PDF", "№ 26 от 15 нояб.", "200 шт. · 30 000 ₽", "с авансом 4 000 ₽", "Оплачен", "Скачать PDF",
  "№ 28 от 15 янв.", "150 шт. · 24 000 ₽", "Ждём оплату", "Скачать PDF", "Письма, когда пакет кончается", "Макет · данные условные",
];
// Подсказки (data-tip) из того же файла, по порядку.
const IZVLECHENO_M7_P_EST_TIPS = [
  "Выпало на выходной — счёт в ближайший рабочий день.",
  "В платёжке укажите номер счёта и код партнёра — по ним мы находим оплату и зачисляем планировки.",
  "Письмо, когда остатка хватит меньше чем на 10 дней, потом меньше чем на 3 дня и когда он кончился. Считаем по среднему расходу за 14 дней, не чаще раза в сутки.",
];

describe("Z3127: M7, состояние p-est — данные состояния", () => {
  it("из входных данных макета собирается ровно ожидаемый вид (литерал)", () => {
    expect(buildM7PEst(M7_P_EST_INPUT)).toEqual(M7_P_EST_EXPECTED);
  });

  it("подписи совпадают с извлечённым из макета по тексту и по порядку; подсказки — тоже", () => {
    expect(labelsOf(buildM7PEst(M7_P_EST_INPUT))).toEqual(IZVLECHENO_M7_P_EST);
    expect(labelsOf(M7_P_EST_EXPECTED)).toEqual(IZVLECHENO_M7_P_EST);
    const v = buildM7PEst(M7_P_EST_INPUT);
    expect([v.card.rows[1]!.tip, v.invoices.tip, v.mail.tip]).toEqual(IZVLECHENO_M7_P_EST_TIPS);
    expect(v.card.rows.filter((r) => r.tip).length).toBe(1);
  });

  it("строка «Пакет в месяц» считается как штуки × цена = сумма, с разрядами", () => {
    expect(buildM7PEst(M7_P_EST_INPUT).card.rows[0]).toEqual({ label: "Пакет в месяц", value: "200 × 150 ₽ = 30 000 ₽", tip: null });
    expect(buildM7PEst(withInput({ perMonth: 1000, price: 120 })).card.rows[0]!.value).toBe("1 000 × 120 ₽ = 120 000 ₽");
  });

  it("счета: три строки в порядке макета (27, 26, 28), аванс — только у № 26, ждём оплату — только у № 28", () => {
    const r = buildM7PEst(M7_P_EST_INPUT).invoices.rows;
    expect(r.map((x) => x.number)).toEqual(["№ 27 от 15 дек.", "№ 26 от 15 нояб.", "№ 28 от 15 янв."]);
    expect(r.map((x) => x.advance)).toEqual([null, "с авансом 4 000 ₽", null]);
    expect(r.map((x) => [x.status.label, x.status.tone])).toEqual([["Оплачен", "success"], ["Оплачен", "success"], ["Ждём оплату", "neutral"]]);
    expect(r.every((x) => x.action === "Скачать PDF")).toBe(true);
  });

  it("изменение с даты: есть — строка «С … в месяц, …-го числа», нет — null", () => {
    expect(buildM7PEst(M7_P_EST_INPUT).card.change).toBe("С 15 февраля 2027: 250 в месяц, 10-го числа");
    expect(buildM7PEst(withInput({ change: null })).card.change).toBeNull();
    expect(buildM7PEst(withInput({ change: { from: "2027-03-01", perMonth: 1200, billingDay: 1 } })).card.change).toBe("С 1 марта 2027: 1 200 в месяц, 1-го числа");
  });

  it("другие входные дают предсказуемо другой вид", () => {
    const v = buildM7PEst(withInput({
      id: "П-0007", perMonth: 50, price: 200, billingDay: 3, nextInvoice: "2027-03-03", email: "boris@example.example",
      edo: { operator: "СБИС", id: "2AB-1111" }, partnerCode: "RL-0AAAA", mailOn: false, change: null,
      invoices: [{ no: 5, date: "2027-02-03", qty: 50, sum: 10000, advance: 1500, status: "waiting" }],
    }));
    expect(v.card.heading).toBe("Подписка П-0007");
    expect(v.card.rows.map((r) => r.value)).toEqual(["50 × 200 ₽ = 10 000 ₽", "3-го числа", "3 марта 2027", "boris@example.example", "СБИС, 2AB-1111"]);
    expect(v.invoices.partnerCode).toBe("RL-0AAAA");
    expect(v.invoices.rows).toEqual([{ number: "№ 5 от 3 февр.", pack: "50 шт. · 10 000 ₽", advance: "с авансом 1 500 ₽", status: { label: "Ждём оплату", tone: "neutral" }, action: "Скачать PDF" }]);
    expect(v.mail.checked).toBe(false);
    expect(v.card.change).toBeNull();
  });

  it("счетов нет — таблица пустая, остальное на месте", () => {
    const v = buildM7PEst(withInput({ invoices: [] }));
    expect(v.invoices.rows).toEqual([]);
    expect(v.invoices.heading).toBe("Счета подписки");
    expect(v.card.heading).toBe("Подписка П-0012");
  });

  it("плашки: «Действует» — зелёная, «Оплачен» — зелёная, «Ждём оплату» — нейтральная", () => {
    expect(M7_SUB_STATUS).toEqual({ active: { label: "Действует", tone: "success" } });
    expect(M7_INVOICE_STATUS).toEqual({ paid: { label: "Оплачен", tone: "success" }, waiting: { label: "Ждём оплату", tone: "neutral" } });
  });

  it("две кнопки карточки: «Изменить» обычная, «Отменить подписку» опасная", () => {
    expect(buildM7PEst(M7_P_EST_INPUT).card.actions).toEqual([{ label: "Изменить", kind: "secondary" }, { label: "Отменить подписку", kind: "danger" }]);
  });

  it("флажок писем: по умолчанию включён, выключенный виден", () => {
    expect(buildM7PEst(M7_P_EST_INPUT).mail).toEqual({ label: "Письма, когда пакет кончается", checked: true, tip: M7_TIPS.mail });
    expect(buildM7PEst(withInput({ mailOn: false })).mail.checked).toBe(false);
  });

  it("разряды: границы 0, 999, 1000, 1 234 567", () => {
    expect([0, 7, 999, 1000, 12345, 123456, 1234567].map(groupDigits)).toEqual(["0", "7", "999", "1 000", "12 345", "123 456", "1 234 567"]);
  });

  it("месяцы: все двенадцать, короткие и полные — литералами", () => {
    expect([...M7_MONTH_SHORT]).toEqual(["янв.", "февр.", "март", "апр.", "мая", "июня", "июля", "авг.", "сент.", "окт.", "нояб.", "дек."]);
    expect([...M7_MONTH_LONG]).toEqual(["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря"]);
    for (let m = 1; m <= 12; m++) {
      const iso = `2027-${String(m).padStart(2, "0")}-01`;
      expect(longDate(iso)).toBe(`1 ${M7_MONTH_LONG[m - 1]} 2027`);
      expect(shortDate(iso)).toBe(`1 ${M7_MONTH_SHORT[m - 1]}`);
    }
    expect(longDate("2027-01-15")).toBe("15 января 2027");
    expect(shortDate("2026-12-15")).toBe("15 дек.");
  });

  it("даты: только существующие «ГГГГ-ММ-ДД»; 29 февраля — только в високосный год; кривое — ошибка", () => {
    expect(parseIso("2028-02-29")).toEqual({ y: 2028, m: 2, d: 29 });
    expect(parseIso("2000-02-29")).toEqual({ y: 2000, m: 2, d: 29 });
    expect(parseIso("2027-04-30")).toEqual({ y: 2027, m: 4, d: 30 });
    for (const bad of ["", "2027-02-29", "2100-02-29", "2027-04-31", "2027-13-01", "2027-00-10", "2027-01-00", "2027-01-32", "27-01-15", "2027-1-5", "2027-01-15 ", "2027-01-15T00:00", "15.01.2027"]) {
      expect(() => parseIso(bad), bad).toThrow(RangeError);
      expect(() => longDate(bad), bad).toThrow(RangeError);
      expect(() => buildM7PEst(withInput({ nextInvoice: bad })), bad).toThrow(RangeError);
    }
  });

  it("плохие числа и пустые строки — ошибка, а не «NaN» на экране", () => {
    for (const bad of [-1, 0, 1.5, Number.NaN, Number.POSITIVE_INFINITY]) {
      expect(() => buildM7PEst(withInput({ perMonth: bad })), `perMonth ${bad}`).toThrow(RangeError);
      expect(() => buildM7PEst(withInput({ price: bad })), `price ${bad}`).toThrow(RangeError);
    }
    for (const bad of [0, 32, -3, 2.5]) {
      expect(() => buildM7PEst(withInput({ billingDay: bad })), `billingDay ${bad}`).toThrow(RangeError);
      expect(() => buildM7PEst(withInput({ change: { from: "2027-02-15", perMonth: 250, billingDay: bad } })), `change.billingDay ${bad}`).toThrow(RangeError);
    }
    expect(() => buildM7PEst(withInput({ change: { from: "2027-02-30", perMonth: 250, billingDay: 10 } }))).toThrow(RangeError);
    expect(() => buildM7PEst(withInput({ change: { from: "2027-02-15", perMonth: 0, billingDay: 10 } }))).toThrow(RangeError);
    expect(() => buildM7PEst(withInput({ id: "  " }))).toThrow(RangeError);
    expect(() => buildM7PEst(withInput({ partnerCode: "" }))).toThrow(RangeError);
    const inv = M7_P_EST_INPUT.invoices[0]!;
    for (const bad of [{ no: 0 }, { qty: 0 }, { sum: -1 }, { sum: 1.5 }, { advance: -5 }, { date: "2026-12-32" }]) {
      expect(() => buildM7PEst(withInput({ invoices: [{ ...inv, ...bad }] })), JSON.stringify(bad)).toThrow(RangeError);
    }
  });

  it("чистота: вход не меняется, повтор даёт то же самое, вид не делит объекты с таблицами статусов", () => {
    const frozen = JSON.parse(JSON.stringify(M7_P_EST_INPUT)) as M7PEstInput;
    const before = JSON.stringify(frozen);
    const a = buildM7PEst(frozen);
    const b = buildM7PEst(frozen);
    expect(JSON.stringify(frozen)).toBe(before);
    expect(a).toEqual(b);
    a.card.status.label = "ИЗМЕНЕНО";
    a.invoices.rows[0]!.status.label = "ИЗМЕНЕНО";
    expect(M7_SUB_STATUS.active.label).toBe("Действует");
    expect(M7_INVOICE_STATUS.paid.label).toBe("Оплачен");
    expect(buildM7PEst(M7_P_EST_INPUT)).toEqual(M7_P_EST_EXPECTED);
  });

  it("данные условные: почта на .example, ссылок и телефонов нет, сумма за месяц сходится со счетами № 27 и № 26", () => {
    expect(M7_P_EST_INPUT.email).toMatch(/^[a-z]+@[a-z]+\.example$/);
    const text = JSON.stringify([M7_P_EST_INPUT, M7_P_EST_EXPECTED, M7_TIPS]).replace(/[a-z]+@[a-z]+\.example/g, "");
    expect(text).not.toMatch(/@|https?:|\/\/|token|secret|password|passwd|api[_-]?key|bearer|\+?\d{10,}/i);
    const month = M7_P_EST_INPUT.perMonth * M7_P_EST_INPUT.price;
    expect(M7_P_EST_INPUT.invoices.filter((i) => i.qty === M7_P_EST_INPUT.perMonth).map((i) => i.sum)).toEqual([month, month]);
  });
});
