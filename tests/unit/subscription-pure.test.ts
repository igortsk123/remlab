import { describe, expect, it } from "vitest";
import PAKETY from "@/lib/partner-api/pakety.json";
import { packPrice } from "@/lib/partner-api/limit";
import { addMonths, invoiceDate, isBusinessDay, monthOf, nextBusinessDayOnOrAfter, shiftBusinessDays, validDate } from "@/lib/subscription/calendar";
import { largestForSum, subPrice } from "@/lib/subscription/price";
import { paymentPurpose, parsePurpose, rlCode } from "@/lib/subscription/naznachenie";
import { PURPOSE_MAX } from "@/lib/subscription/terms";

// Z134 подписка: календарь рабочих дней, цена пакета подписки, «наибольшее целое по ступени» (п. 7), назначение платежа (п. 5). Без базы.

describe("календарь рабочих дней", () => {
  it("суббота и воскресенье и праздники — нерабочие; число выставления в выходной → ближайший следующий рабочий", () => {
    expect(isBusinessDay("2026-12-25")).toBe(true);      // пятница
    expect(isBusinessDay("2026-12-26")).toBe(false);     // суббота
    expect(isBusinessDay("2026-12-31")).toBe(false);     // перенос с 4 января
    expect(invoiceDate("2026-12-01", 26)).toBe("2026-12-28");        // сб → пн
    expect(invoiceDate("2026-12-01", 27)).toBe("2026-12-28");        // вс → пн
    expect(invoiceDate("2026-12-01", 28)).toBe("2026-12-28");        // пн — сам день
    expect(invoiceDate("2027-01-01", 1)).toBe("2027-01-11");         // Новый год 1–8 января (2027 — по ТК), 9–10 выходные
    expect(nextBusinessDayOnOrAfter("2026-05-09")).toBe("2026-05-12");   // 9 мая — суббота, 11 мая перенос
  });

  it("за 5 рабочих дней назад и 2 вперёд пропускают выходные и праздники", () => {
    expect(shiftBusinessDays("2026-12-28", -5)).toBe("2026-12-21");   // пн−5 раб. = пн неделей раньше
    expect(shiftBusinessDays("2027-01-11", -5)).toBe("2026-12-24");   // 31.12 и 1–10.01 не считаются
    expect(shiftBusinessDays("2026-12-25", 2)).toBe("2026-12-29");    // пт + 2 раб. = вт
    expect(shiftBusinessDays("2026-12-26", 1)).toBe("2026-12-28");    // от субботы — к понедельнику
  });

  it("даты и месяцы: нет 30 февраля; добавить месяцы через границу года", () => {
    expect(validDate("2027-02-30")).toBe(false);
    expect(validDate("2027-02-28")).toBe(true);
    expect(validDate("2027-2-1")).toBe(false);
    expect(monthOf("2026-12-17")).toBe("2026-12-01");
    expect(addMonths("2026-12-01", 1)).toBe("2027-01-01");
    expect(addMonths("2026-01-01", -1)).toBe("2025-12-01");
  });
});

describe("цена Пакета подписки: одно правило с разовым счётом", () => {
  it("цена и сумма — по ступени объёма пакета, как packPrice", () => {
    expect(subPrice(9)).toEqual({ unit: 249, sum: 2241 });
    expect(subPrice(100)).toEqual({ unit: 130, sum: 13000 });
    expect(subPrice(250)).toEqual({ unit: 120, sum: 30000 });
    for (const t of PAKETY.ot) expect(subPrice(t.ot).unit).toBe(packPrice(t.ot));
  });
});

describe("наибольшее целое число Планировок по сумме (п. 7)", () => {
  /** Перебор: самое большое n (до предела пакета), у которого n × цена(n) не больше суммы. Цены считаем один раз. */
  const cost: number[] = [0];
  for (let n = 1; n <= 100000; n++) cost.push(n * packPrice(n) * 100);
  const brute = (sumKop: number): number => {
    for (let n = 100000; n >= 1; n--) if (cost[n]! <= sumKop) return n;
    return 0;
  };

  it("пример договора: 19 900 ₽ → 153 шт. по 130 = 19 890, остаток 10 ₽", () => {
    expect(largestForSum(19_900_00)).toEqual({ qty: 153, unit: 130, costKop: 19_890_00, restKop: 10_00 });
  });

  it("на границах каждой ступени: ровно цена первой штуки, на копейку меньше, и стоимость последней штуки ступени", () => {
    const tiers = [...PAKETY.ot].sort((a, b) => a.ot - b.ot);
    for (let i = 0; i < tiers.length; i++) {
      const t = tiers[i]!;
      const first = t.ot * t.rub * 100;                                  // ровно первая штука ступени
      for (const s of [first - 1, first, first + 1]) {
        const got = largestForSum(s);
        const want = brute(s);
        expect(got?.qty ?? 0, `сумма ${s}`).toBe(want);
        if (got) {
          expect(got.costKop).toBeLessThanOrEqual(s);
          expect(got.restKop).toBe(s - got.costKop);
          expect(got.unit).toBe(packPrice(got.qty));
        }
      }
      if (i + 1 < tiers.length) {
        const last = (tiers[i + 1]!.ot - 1) * t.rub * 100;               // последняя штука ступени
        for (const s of [last - 1, last, last + 1]) expect(largestForSum(s)?.qty ?? 0, `сумма ${s}`).toBe(brute(s));
      }
    }
  });

  it("меньше цены одной штуки — null; ноль — null; плохая сумма — ошибка", () => {
    expect(largestForSum(248_99)).toBeNull();
    expect(largestForSum(249_00)?.qty).toBe(1);
    expect(largestForSum(0)).toBeNull();
    expect(() => largestForSum(-1)).toThrow("bad_sum");
    expect(() => largestForSum(1.5)).toThrow("bad_sum");
  });

  it("случайные суммы совпадают с перебором", () => {
    let seed = 12345;
    const rnd = () => (seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648;
    for (let i = 0; i < 200; i++) {
      const s = Math.floor(rnd() * 400_000_00);
      expect(largestForSum(s)?.qty ?? 0, `сумма ${s}`).toBe(brute(s));
    }
  });
});

describe("назначение платежа (п. 5)", () => {
  const base = { invoiceNo: "15", invoiceDate: "2026-12-28", contractNo: "ЭТ-12/26", contractDate: "2026-12-20", partnerId: "etazhi", qty: 250 };

  it("в строке номер счёта, код партнёра RL-…, договор и «НДС не облагается»; длина не больше 210", () => {
    const s = paymentPurpose(base);
    expect(s).toBe("Оплата по счёту № 15 от 28.12.2026 по договору № ЭТ-12/26 от 20.12.2026, код партнёра RL-etazhi. Лицензионное вознаграждение, Пакет 250 шт. НДС не облагается");
    expect(s.length).toBeLessThanOrEqual(PURPOSE_MAX);
    expect(s).toContain("НДС не облагается");
    expect(rlCode("etazhi")).toBe("RL-etazhi");
  });

  it("самый длинный код партнёра (34 знака) и длинный договор — всё ещё в пределах; больше предела — ошибка, а не обрезанная строка", () => {
    const long = paymentPurpose({ ...base, partnerId: "a".repeat(34), contractNo: "ЭТ-12/26-ДОГ", invoiceNo: "123456" });
    expect(long.length).toBeLessThanOrEqual(PURPOSE_MAX);
    expect(() => paymentPurpose({ ...base, contractNo: "X".repeat(120) })).toThrow("purpose_too_long");
  });

  it("договора в базе нет — строки «по договору» нет", () => {
    expect(paymentPurpose({ ...base, contractNo: null, contractDate: null })).not.toContain("по договору");
  });

  it("разбор: номер счёта и код достаются из строки банка; «договор № 3» за счёт не принимается", () => {
    expect(parsePurpose(paymentPurpose(base))).toEqual({ invoiceNo: "15", code: "etazhi" });
    expect(parsePurpose("Оплата по сч. 7 от 01.12.2026")).toEqual({ invoiceNo: "7", code: null });
    expect(parsePurpose("оплата по договору № 3, код партнёра RL-Etazhi-2")).toEqual({ invoiceNo: null, code: "etazhi-2" });
    expect(parsePurpose("За услуги по счету №42/1 НДС не облагается").invoiceNo).toBe("42/1");
    expect(parsePurpose("перевод между своими")).toEqual({ invoiceNo: null, code: null });
  });
});
