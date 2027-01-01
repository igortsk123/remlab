import { describe, expect, it } from "vitest";
import {
  PSTOP_VHOD,
  gruppa,
  nesoglasovannosti,
  rashozhdeniyaMaketa,
  sobratPStop,
  tekstEkrana,
  type PStopVhod,
  type Schet,
} from "./fixtures/lk/m7/p-stop";

// Z3129 (план Астры № 625, тип А): экран M7 «Подписка», состояние «p-stop» — компания остановлена.
// Ожидаемый текст — строки из maket-vse/sverka-en-dannye/izvlecheno.json (m7 / p-stop), без меню, в порядке макета.
const TEKST_MAKETA = [
  "Подписка",
  "Счёт каждый месяц — без повторного оформления.",
  "Компания остановлена — оформить подписку нельзя.",
  "Счета подписки",
  "Код партнёра",
  "RL-4F7K2",
  "Счёт",
  "Пакет",
  "Статус",
  "№ 27 от 15 дек.",
  "200 шт. · 30 000 ₽",
  "Оплачен",
  "Скачать PDF",
  "№ 26 от 15 нояб.",
  "200 шт. · 30 000 ₽",
  "с авансом 4 000 ₽",
  "Оплачен",
  "Скачать PDF",
  "№ 28 от 15 янв.",
  "150 шт. · 24 000 ₽",
  "Ждём оплату",
  "Скачать PDF",
  "Макет · данные условные",
  "В платёжке укажите номер счёта и код партнёра — по ним мы находим оплату и зачисляем планировки.",
  "Подсказка",
];

const kopiya = (): PStopVhod => structuredClone(PSTOP_VHOD);
const s0 = (p: Partial<Schet>): PStopVhod => {
  const v = kopiya();
  v.scheta[0] = { ...v.scheta[0]!, ...p };
  return v;
};

describe("M7 p-stop: вид из входа", () => {
  it("текст экрана совпадает с макетом строка в строку", () => {
    expect(tekstEkrana(sobratPStop(PSTOP_VHOD))).toEqual(TEKST_MAKETA);
  });

  it("предупреждение — рамка с ролью alert, не подсказка и не поле", () => {
    const v = sobratPStop(PSTOP_VHOD);
    expect(v.predupr).toEqual({ rol: "alert", c: "wa", t: "Компания остановлена — оформить подписку нельзя." });
  });

  it("счета остаются видны: три строки со «Скачать PDF», формы оформления нет", () => {
    const v = sobratPStop(PSTOP_VHOD);
    expect(v.scheta.stroki).toHaveLength(3);
    expect(v.scheta.stroki.every((r) => r.pdf === "Скачать PDF")).toBe(true);
    expect(tekstEkrana(v)).not.toContain("Оформить подписку");
  });

  it("статусы: оплаченные — ok, ждущие оплату — gr; аванс только у счёта № 26", () => {
    const r = sobratPStop(PSTOP_VHOD).scheta.stroki;
    expect(r.map((x) => x.status)).toEqual([
      { t: "Оплачен", c: "ok" },
      { t: "Оплачен", c: "ok" },
      { t: "Ждём оплату", c: "gr" },
    ]);
    expect(r.map((x) => x.pometka)).toEqual([null, "с авансом 4 000 ₽", null]);
  });

  it("предсказуемость: вид из одного и того же входа одинаков, а от входа зависит", () => {
    expect(sobratPStop(kopiya())).toEqual(sobratPStop(PSTOP_VHOD));
    const drugoj = sobratPStop(s0({ nomer: 30, summaRub: 45000 }));
    expect(drugoj.scheta.stroki[0]!.schet).toBe("№ 30 от 15 дек.");
    expect(drugoj.scheta.stroki[0]!.paket).toBe("200 шт. · 45 000 ₽");
  });

  it("число с пробелом тысяч", () => {
    expect([gruppa(999), gruppa(1000), gruppa(24000), gruppa(1234567)]).toEqual(["999", "1 000", "24 000", "1 234 567"]);
  });
});

describe("M7 p-stop: несогласованный вход отклоняется с причиной", () => {
  it("исходный вход согласован", () => {
    expect(nesoglasovannosti(PSTOP_VHOD)).toEqual([]);
  });

  const plohie: Array<[string, PStopVhod, RegExp]> = [
    ["компания не остановлена", { ...PSTOP_VHOD, ostanovlena: false }, /не остановлена/],
    ["код партнёра не того вида", { ...PSTOP_VHOD, kodPartnera: "rl-4f7k2" }, /не вида RL-XXXXX/],
    ["код партнёра короткий", { ...PSTOP_VHOD, kodPartnera: "RL-4F7" }, /не вида RL-XXXXX/],
    ["код партнёра с мусором впереди", { ...PSTOP_VHOD, kodPartnera: "xRL-4F7K2" }, /не вида RL-XXXXX/],
    ["код партнёра с мусором позади", { ...PSTOP_VHOD, kodPartnera: "RL-4F7K2X" }, /не вида RL-XXXXX/],
    ["счетов нет", { ...PSTOP_VHOD, scheta: [] }, /счетов нет/],
    ["номер счёта 0", s0({ nomer: 0 }), /целое не меньше 1/],
    ["номер повторяется", s0({ nomer: 26 }), /повторяется/],
    ["месяц 13", s0({ mesyac: 13 }), /от 1 до 12/],
    ["месяц 0", s0({ mesyac: 0 }), /от 1 до 12/],
    ["день 31 в ноябре", s0({ mesyac: 11, den: 31 }), /не бывает/],
    ["день 0", s0({ den: 0 }), /не бывает/],
    ["планировок 0", s0({ shtuk: 0 }), /планировок 0/],
    ["планировок дробное", s0({ shtuk: 1.5 }), /планировок 1.5/],
    ["сумма 0", s0({ summaRub: 0 }), /сумма 0/],
    ["аванс не меньше суммы", s0({ avansRub: 30000 }), /аванс 30000/],
    ["аванс 0", s0({ avansRub: 0 }), /аванс 0/],
    ["неизвестный статус", s0({ status: "otmenen" as never }), /неизвестный статус/],
    ["месяц без подписи в макете", s0({ mesyac: 5 }), /подпись в макете есть только/],
  ];
  it.each(plohie)("%s", (_nazvanie, vhod, ozhidanie) => {
    const bed = nesoglasovannosti(vhod);
    expect(bed.length).toBeGreaterThan(0);
    expect(bed.join(" | ")).toMatch(ozhidanie);
    expect(() => sobratPStop(vhod)).toThrow(/не согласован/);
  });
});

describe("M7 p-stop: расхождения макета названы", () => {
  it("счета идут № 27, № 26, № 28 — не по порядку; «Скачать PDF» — span", () => {
    const r = rashozhdeniyaMaketa(PSTOP_VHOD);
    expect(r.some((x) => x.includes("№ 27, № 26, № 28"))).toBe(true);
    expect(r.some((x) => x.includes("span"))).toBe(true);
  });

  it("счета по убыванию номера — расхождения по порядку нет", () => {
    const v = kopiya();
    v.scheta = [v.scheta[2]!, v.scheta[0]!, v.scheta[1]!];
    expect(rashozhdeniyaMaketa(v).some((x) => x.includes("не по номеру"))).toBe(false);
  });
});
