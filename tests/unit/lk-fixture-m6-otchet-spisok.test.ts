import { describe, expect, it } from "vitest";
import {
  DNEJ_V_OKNE,
  MAKS_PERIOD_DNEJ,
  OTCHET_VHOD,
  STOLBIK,
  dataKratko,
  dataPolnaya,
  dnejRanshe,
  nesoglasovannosti,
  rashozhdeniyaMaketa,
  razmerDnej,
  sobratOtchet,
  tekstEkrana,
  type OtchetVhod,
} from "./fixtures/lk/m6/otchet-spisok";

// Z3357 (план Астры № 601, тип А): экран M6 «Отчёт для акта», состояние «otchet-spisok» — за период есть списания.
// Ожидаемый текст — строки из maket-vse/sverka-en-dannye/izvlecheno.json (m6 / otchet-spisok), без меню, в порядке макета.
const TEKST_MAKETA = [
  "Отчёт для акта",
  "Списания по офисам — для сверки",
  "Сколько списано из пакета за период",
  "С",
  "По",
  "Показать",
  "Планировок 18 · продлений 2 · списано 20",
  "Скачать для акта",
  "Офис «Центр»",
  "через «Сайт, основной»",
  "Планировок",
  "· продлений",
  "Офис «Север»",
  "через «Сайт, основной»",
  "Планировок",
  "Без офиса",
  "через «Загрузка из кабинета»",
  "Планировок",
  "Покупатели за 14 дней",
  "визита",
  "повторных",
  "перехода в магазин",
  "17 дек",
  "Сегодня · 6",
  "Считаем с 20 декабря",
  "Макет · данные условные",
  "Готовые планировки и продления тура — каждое считается за одну. Сутки — по Москве.",
  "Подсказка",
  "Сколько раз открывали ваши ссылки с 3D-туром.",
  "Подсказка",
  "Планировок по дням",
  "Раньше сбор визитов не включали.",
  "Подсказка",
];

const kopiya = (): OtchetVhod => structuredClone(OTCHET_VHOD);
const ispravit = (f: (v: OtchetVhod) => void): OtchetVhod => {
  const v = kopiya();
  f(v);
  return v;
};

describe("Z3357 · M6 «Отчёт для акта» · otchet-spisok", () => {
  it("известный вход согласован и даёт один и тот же вид", () => {
    expect(nesoglasovannosti(OTCHET_VHOD)).toEqual([]);
    expect(sobratOtchet(OTCHET_VHOD)).toEqual(sobratOtchet(kopiya()));
  });

  it("текст экрана совпадает с izvlecheno.json строка в строку (33 строки)", () => {
    const tekst = tekstEkrana(sobratOtchet(OTCHET_VHOD));
    expect(tekst).toHaveLength(33);
    expect(tekst).toEqual(TEKST_MAKETA);
  });

  it("шапка и период: подписи, даты «01.12.2026» и «30.12.2026»", () => {
    const v = sobratOtchet(OTCHET_VHOD);
    expect(v.period.s).toEqual({ podpis: "С", znachenie: "01.12.2026" });
    expect(v.period.po).toEqual({ podpis: "По", znachenie: "30.12.2026" });
    expect(v.itog.diapazon).toBe("01.12.2026 — 30.12.2026");
  });

  it("итог считается по офисам: 18 планировок, 2 продления, списано 20", () => {
    const v = sobratOtchet(OTCHET_VHOD);
    expect(v.itog.svodka).toBe("Планировок 18 · продлений 2 · списано 20");
    const y = sobratOtchet(ispravit((x) => { x.ofisy[1]!.planirovok = 6; x.ofisy[1]!.prodlenij = 1; }));
    expect(y.itog.svodka).toBe("Планировок 19 · продлений 3 · списано 22");
  });

  it("офисы в порядке входа, «Без офиса» последним, канал в «через «…»»", () => {
    const o = sobratOtchet(OTCHET_VHOD).ofisy;
    expect(o.map((x) => x.nazvanie)).toEqual(["Офис «Центр»", "Офис «Север»", "Без офиса"]);
    expect(o.map((x) => x.kanal)).toEqual(["через «Сайт, основной»", "через «Сайт, основной»", "через «Загрузка из кабинета»"]);
    expect(o.map((x) => [x.planirovokChislo, x.prodlenijChislo])).toEqual([[11, 2], [5, 0], [2, 0]]);
  });

  it("«· продлений» есть только у офиса, где продления были", () => {
    const o = sobratOtchet(OTCHET_VHOD).ofisy;
    expect(o.map((x) => x.prodlenij)).toEqual(["· продлений", null, null]);
    const y = sobratOtchet(ispravit((x) => { x.ofisy[2]!.prodlenij = 1; })).ofisy;
    expect(y[2]!.prodlenij).toBe("· продлений");
    expect(y[2]!.prodlenijChislo).toBe(1);
  });

  it("покупатели: визитов — сумма по дням (62), повторные 36, переходы 24", () => {
    const k = sobratOtchet(OTCHET_VHOD).pokupateli;
    expect(k.chisla).toEqual([
      { znachenie: 62, podpis: "визита" },
      { znachenie: 36, podpis: "повторных" },
      { znachenie: 24, podpis: "перехода в магазин" },
    ]);
    const y = sobratOtchet(ispravit((x) => { x.vizity.poDnyam[13] = 7; })).pokupateli;
    expect(y.chisla[0]!.znachenie).toBe(63);
    expect(y.dni.os.konec).toBe("Сегодня · 7");
  });

  it("столбики по дням: 14 штук, подпись пустая у нулевого, высота 2 / от 16 до 80", () => {
    const d = sobratOtchet(OTCHET_VHOD).pokupateli.dni;
    expect(d.podpis).toBe("Планировок по дням");
    expect(d.stolbiki).toHaveLength(DNEJ_V_OKNE);
    expect(d.stolbiki.map((s) => s.n)).toEqual([0, 0, 0, 3, 5, 8, 7, 4, 3, 6, 9, 7, 4, 6]);
    expect(d.stolbiki.map((s) => s.podpis)).toEqual(["", "", "", "3", "5", "8", "7", "4", "3", "6", "9", "7", "4", "6"]);
    expect(d.stolbiki[0]!.vysota).toBe(STOLBIK.nol);
    expect(d.stolbiki[10]!.vysota).toBe(STOLBIK.max);     // самый высокий день — 9
    expect(d.stolbiki[3]!.vysota).toBeCloseTo((3 / 9) * 80, 5);
  });

  it("низкий столбик не ниже 16: день с 1 при максимуме 20", () => {
    const y = sobratOtchet(ispravit((x) => { x.vizity.poDnyam = [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 20, 1]; x.vizity.povtornyh = 5; x.vizity.perehodov = 5; }));
    const s = y.pokupateli.dni.stolbiki;
    expect(s[11]!.vysota).toBe(STOLBIK.min);
    expect(s[12]!.vysota).toBe(STOLBIK.max);
  });

  it("ось дней: начало = сегодня минус 13 дней, конец — «Сегодня · <число за сегодня>»", () => {
    const os = sobratOtchet(OTCHET_VHOD).pokupateli.dni.os;
    expect(os).toEqual({ nachalo: "17 дек", konec: "Сегодня · 6" });
    const y = sobratOtchet(ispravit((x) => { x.segodnya = { god: 2026, mes: 12, den: 30 }; x.period.po = { god: 2026, mes: 12, den: 29 }; })).pokupateli.dni.os;
    expect(y.nachalo).toBe("17 дек");
    const z = sobratOtchet(ispravit((x) => {
      x.segodnya = { god: 2027, mes: 1, den: 5 };
      x.period.po = { god: 2027, mes: 1, den: 5 };
      x.sborSDnya = { god: 2026, mes: 12, den: 30 };
      x.vizity.poDnyam = [0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 2, 3, 4, 5];
      x.vizity.povtornyh = 1;
      x.vizity.perehodov = 1;
    })).pokupateli;
    expect(z.dni.os.nachalo).toBe("23 дек");
    expect(z.sbor.tekst).toBe("Считаем с 30 декабря");
  });

  it("подпись «Считаем с 20 декабря» берётся из даты начала сбора (родительный падеж)", () => {
    expect(sobratOtchet(OTCHET_VHOD).pokupateli.sbor.tekst).toBe("Считаем с 20 декабря");
    const y = sobratOtchet(ispravit((x) => { x.sborSDnya = { god: 2026, mes: 12, den: 25 }; x.vizity.poDnyam = [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 2, 3, 4]; x.vizity.povtornyh = 2; x.vizity.perehodov = 2; }));
    expect(y.pokupateli.sbor.tekst).toBe("Считаем с 25 декабря");
  });

  it("подсказки и подписи: тексты как в макете", () => {
    const v = sobratOtchet(OTCHET_VHOD);
    expect(v.period.podskazka).toBe("Готовые планировки и продления тура — каждое считается за одну. Сутки — по Москве.");
    expect(v.pokupateli.podskazka).toBe("Сколько раз открывали ваши ссылки с 3D-туром.");
    expect(v.pokupateli.sbor.podskazka).toBe("Раньше сбор визитов не включали.");
    expect(v.period.knopka).toBe("Показать");
    expect(v.itog.skachat).toBe("Скачать для акта");
    expect(v.demo).toBe("Макет · данные условные");
  });

  describe("несогласованный вход отклоняется с причиной", () => {
    const sluchai: [string, (x: OtchetVhod) => void, string][] = [
      ["«С» позже «По»", (x) => { x.period.s = { god: 2026, mes: 12, den: 31 }; }, "«С» позже «По»"],
      ["период больше года", (x) => { x.period.s = { god: 2025, mes: 12, den: 29 }; }, "больше года"],
      ["«По» в будущем", (x) => { x.period.po = { god: 2026, mes: 12, den: 31 }; }, "«По» в будущем"],
      ["несуществующая дата", (x) => { x.period.s = { god: 2026, mes: 2, den: 30 }; }, "не существует"],
      ["нет офисов", (x) => { x.ofisy = []; }, "офисов нет"],
      ["пустое название офиса", (x) => { x.ofisy[0]!.imya = "  "; }, "название пустое"],
      ["пустой канал", (x) => { x.ofisy[1]!.kanal = ""; }, "канал пустой"],
      ["дробное число", (x) => { x.ofisy[0]!.planirovok = 1.5; }, "целые не меньше 0"],
      ["отрицательное число", (x) => { x.ofisy[0]!.prodlenij = -1; }, "целые не меньше 0"],
      ["офис без списаний", (x) => { x.ofisy[1]!.planirovok = 0; }, "списаний нет"],
      ["«Без офиса» не последним", (x) => { x.ofisy.reverse(); }, "только последней строкой"],
      ["две строки «Без офиса»", (x) => { x.ofisy.push({ imya: null, kanal: "Сайт, основной", planirovok: 1, prodlenij: 0 }); }, "одна строка"],
      ["повтор названий офисов", (x) => { x.ofisy[1]!.imya = "Центр"; }, "повторяются"],
      ["13 дней вместо 14", (x) => { x.vizity.poDnyam = x.vizity.poDnyam.slice(1); }, "дней 13"],
      ["визиты — не число", (x) => { x.vizity.poDnyam[2] = -1; }, "целые не меньше 0"],
      ["визитов нет совсем", (x) => { x.vizity.poDnyam = x.vizity.poDnyam.map(() => 0); x.vizity.povtornyh = 0; x.vizity.perehodov = 0; }, "визитов нет"],
      ["повторных больше визитов", (x) => { x.vizity.povtornyh = 63; }, "повторных 63"],
      ["переходов больше визитов", (x) => { x.vizity.perehodov = 63; }, "переходов в магазин 63"],
      ["визиты до начала сбора", (x) => { x.vizity.poDnyam[2] = 1; x.vizity.povtornyh = 30; }, "до начала сбора"],
      ["сбор начат вне окна", (x) => { x.sborSDnya = { god: 2026, mes: 12, den: 10 }; }, "вне окна"],
    ];
    for (const [imya, izmenit, prichina] of sluchai) {
      it(imya, () => {
        const v = ispravit(izmenit);
        expect(nesoglasovannosti(v).join(" | ")).toContain(prichina);
        expect(() => sobratOtchet(v)).toThrow(/не согласован/);
      });
    }
  });

  it("границы допустимого принимаются: период ровно год, повторных = визитов, сбор в первый день окна", () => {
    const god = ispravit((x) => { x.period.s = { god: 2025, mes: 12, den: 30 }; });
    expect(razmerDnej(god.period.s, god.period.po)).toBe(MAKS_PERIOD_DNEJ);
    expect(nesoglasovannosti(god)).toEqual([]);
    const vse = ispravit((x) => { x.vizity.povtornyh = 62; x.vizity.perehodov = 62; });
    expect(nesoglasovannosti(vse)).toEqual([]);
    const pervyj = ispravit((x) => { x.sborSDnya = { god: 2026, mes: 12, den: 17 }; });
    expect(nesoglasovannosti(pervyj)).toEqual([]);
    const den = ispravit((x) => { x.period.s = x.period.po; });
    expect(nesoglasovannosti(den)).toEqual([]);
  });

  it("границы, найденные поломками: начало сбора ровно 14 дней назад и завтра, 15 дней, пробелы в канале, дробные повторные, месяц 13, день 0", () => {
    // сбор начат 16 дек — это уже 14-й день назад (окно 0…13): отклоняется; 17 дек — ещё годно
    const sboru14 = ispravit((x) => { x.sborSDnya = { god: 2026, mes: 12, den: 16 }; });
    expect(nesoglasovannosti(sboru14).join(" | ")).toContain("вне окна");
    expect(nesoglasovannosti(ispravit((x) => { x.sborSDnya = { god: 2026, mes: 12, den: 17 }; }))).toEqual([]);
    // сбор начат завтра
    const zavtra = ispravit((x) => { x.sborSDnya = { god: 2026, mes: 12, den: 31 }; });
    expect(nesoglasovannosti(zavtra).join(" | ")).toContain("вне окна");
    // канал из одних пробелов
    expect(nesoglasovannosti(ispravit((x) => { x.ofisy[0]!.kanal = "   "; })).join(" | ")).toContain("канал пустой");
    // 15 дней вместо 14
    expect(nesoglasovannosti(ispravit((x) => { x.vizity.poDnyam = [0, ...x.vizity.poDnyam]; })).join(" | ")).toContain("дней 15");
    // повторные и переходы: дробное и отрицательное
    expect(nesoglasovannosti(ispravit((x) => { x.vizity.povtornyh = 1.5; })).join(" | ")).toContain("повторных 1.5");
    expect(nesoglasovannosti(ispravit((x) => { x.vizity.povtornyh = -1; })).join(" | ")).toContain("повторных -1");
    expect(nesoglasovannosti(ispravit((x) => { x.vizity.perehodov = -1; })).join(" | ")).toContain("переходов в магазин -1");
    // месяц 13 и день 0 не существуют
    expect(nesoglasovannosti(ispravit((x) => { x.period.s = { god: 2026, mes: 13, den: 1 }; })).join(" | ")).toContain("не существует");
    expect(nesoglasovannosti(ispravit((x) => { x.period.s = { god: 2026, mes: 12, den: 0 }; })).join(" | ")).toContain("не существует");
    expect(nesoglasovannosti(ispravit((x) => { x.period.s = { god: 2026, mes: 0, den: 5 }; })).join(" | ")).toContain("не существует");
  });

  it("високосный год: 29 февраля существует, в обычном году — нет", () => {
    const v = ispravit((x) => { x.period.s = { god: 2028, mes: 2, den: 29 }; x.period.po = { god: 2028, mes: 3, den: 1 }; x.segodnya = { god: 2028, mes: 3, den: 1 }; x.sborSDnya = { god: 2028, mes: 2, den: 27 }; x.vizity.poDnyam = [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 2, 3]; x.vizity.povtornyh = 1; x.vizity.perehodov = 1; });
    expect(nesoglasovannosti(v)).toEqual([]);
    expect(sobratOtchet(v).pokupateli.dni.os.nachalo).toBe("17 фев");
    expect(nesoglasovannosti(ispravit((x) => { x.period.s = { god: 2027, mes: 2, den: 29 }; })).join(" ")).toContain("не существует");
  });

  it("даты: формат, короткие названия месяцев и сдвиг назад через границу месяца и года", () => {
    expect(dataPolnaya({ god: 2026, mes: 1, den: 5 })).toBe("05.01.2026");
    expect(dataKratko({ god: 2026, mes: 5, den: 3 })).toBe("3 мая");
    expect(dataKratko({ god: 2026, mes: 12, den: 17 })).toBe("17 дек");
    expect(dnejRanshe({ god: 2027, mes: 1, den: 3 }, 13)).toEqual({ god: 2026, mes: 12, den: 21 });
    expect(dnejRanshe({ god: 2026, mes: 3, den: 1 }, 1)).toEqual({ god: 2026, mes: 2, den: 28 });
    expect(dnejRanshe({ god: 2026, mes: 12, den: 30 }, 0)).toEqual({ god: 2026, mes: 12, den: 30 });
    expect(razmerDnej({ god: 2026, mes: 12, den: 1 }, { god: 2026, mes: 12, den: 30 })).toBe(29);
  });

  it("расхождения макета названы (4) и не пустые", () => {
    const r = rashozhdeniyaMaketa();
    expect(r).toHaveLength(4);
    for (const s of r) expect(s.length).toBeGreaterThan(20);
  });

  it("в виде нет секретов и настоящих людей: только условные значения макета", () => {
    const json = JSON.stringify(sobratOtchet(OTCHET_VHOD));
    expect(json).not.toMatch(/@|https?:|\+7|\bk_\w/);
  });
});
