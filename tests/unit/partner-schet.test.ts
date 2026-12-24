import { readdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import fontkit from "@pdf-lib/fontkit";
import { PDFDict, PDFDocument, PDFName, type PDFObject, type PDFRef } from "pdf-lib";
import { describe, expect, it } from "vitest";
import { dannyeSchetaPartneru, nastrojkiScheta, nomerScheta, poschitat, rubli, schet, schetPartneru, SchetSchema, shrifty, summaPropisyu } from "@/lib/partner/schet";
import { NastrojkiSchema } from "@/lib/partner/schet/nastrojki";
import { dataStr, type SchetVhod } from "@/lib/partner/schet/dannye";
import { PRIMER_SCHETA } from "@/lib/partner/schet/primer";
import { rubliSlovami } from "@/lib/partner/schet/propis";
import { LIST, POLE, razmetka, type Op } from "@/lib/partner/schet/razmetka";
import { SHRIFT_PAPKA, shriftyFajly } from "@/lib/partner/schet/shrift";

// Счёт на оплату PDF (Z120, владелец TG 5225): суммы и НДС, прописью, разметка (всё нужное есть, ничего не за полями), сам PDF.
// SCHET_PRIMER_DIR=<папка> — записать примеры счёта для кадра (образец, 70 позиций, ИП).

const izmeritel = async () => (await shrifty(await PDFDocument.create())).izm;
const teksty = (listy: Op[][]) => listy.map((ops) => ops.flatMap((o) => (o.t === "text" ? [o.s] : [])));
const s = (v: Partial<SchetVhod> = {}) => SchetSchema.parse({ ...PRIMER_SCHETA, ...v });
const DLINNOE = "Очень длинное название услуги, которое не помещается в одну строку таблицы и должно переноситься по словам ".repeat(3);
/** Худший случай: длинные названия банка и покупателя, 70 позиций по 999 999,99, три подписи с длинными ФИО, без НДС. */
const DLINNYJ: Partial<SchetVhod> = {
  bank: { ...PRIMER_SCHETA.bank, nazvanie: "Публичное акционерное общество «Очень длинное название банка получателя с филиалом в городе», г. Москва" },
  pokupatel: { ...PRIMER_SCHETA.pokupatel, nazvanie: "Общество с ограниченной ответственностью «Агентство недвижимости с очень длинным названием»", adres: DLINNOE.slice(0, 300) },
  pozicii: Array.from({ length: 70 }, (_, i) => ({ nazvanie: i % 7 ? `Планировка № ${i + 1}` : DLINNOE, kolvo: i + 1, ed: "шт", cena: 999_999.99 })),
  podpisi: [
    { dolzhnost: "Генеральный директор", fio: "Константинопольский К. К." },
    { dolzhnost: "Главный бухгалтер", fio: "Иванова-Петрова А. Б." },
    { dolzhnost: "Менеджер", fio: "Сидоров С. С." },
  ],
  nds: { stavka: null },
};
/** ИП: ИНН 12 цифр, КПП нет, подпись «Предприниматель». */
const IP: Partial<SchetVhod> = {
  postavshchik: { nazvanie: "ИП Иванов Иван Иванович", inn: "770000000000" },
  podpisi: [{ dolzhnost: "Предприниматель", fio: "Иванов И. И." }],
};

describe("сумма прописью", () => {
  it.each([
    [0, "Ноль рублей 00 копеек"],
    [100, "Один рубль 00 копеек"],
    [201, "Два рубля 01 копейка"],
    [522, "Пять рублей 22 копейки"],
    [1100, "Одиннадцать рублей 00 копеек"],
    [2_100, "Двадцать один рубль 00 копеек"],
    [100_000, "Одна тысяча рублей 00 копеек"],
    [200_200, "Две тысячи два рубля 00 копеек"],
    [1_100_000, "Одиннадцать тысяч рублей 00 копеек"],
    [4_853_350, "Сорок восемь тысяч пятьсот тридцать три рубля 50 копеек"],
    [100_000_000, "Один миллион рублей 00 копеек"],
    [212_300_111_15, "Двести двенадцать миллионов триста тысяч сто одиннадцать рублей 15 копеек"],
    [100_000_000_001, "Один миллиард рублей 01 копейка"],
  ])("%i коп. → %s", (kop, ozhid) => expect(summaPropisyu(kop)).toBe(ozhid));
  it("за пределами — ошибка, а не неправда", () => {
    expect(() => summaPropisyu(-1)).toThrow();
    expect(() => summaPropisyu(1.5)).toThrow();
    expect(() => rubliSlovami(1e12)).toThrow();
  });
});

describe("суммы и НДС", () => {
  it("образец: 45 000 + 37 × 95,50 = 48 533,50, НДС 20 % в цене = 8 088,92", () => {
    const it_ = poschitat(s());
    expect(it_.stroki.map((r) => r.summaKop)).toEqual([4_500_000, 353_350]);
    expect([it_.itogoKop, it_.ndsKop, it_.vsegoKop]).toEqual([4_853_350, 808_892, 4_853_350]);
  });
  it("НДС сверху — прибавляется к итогу; без НДС — null; 0 % — ноль", () => {
    const sverhu = poschitat(s({ nds: { stavka: 10, vCene: false } }));
    expect([sverhu.ndsKop, sverhu.vsegoKop]).toEqual([485_335, 5_338_685]);
    expect(poschitat(s({ nds: { stavka: null } })).ndsKop).toBeNull();
    expect(poschitat(s({ nds: { stavka: 0 } })).ndsKop).toBe(0);
    expect(poschitat(s({ nds: { stavka: 5 } })).ndsKop).toBe(Math.round((4_853_350 * 5) / 105));
  });
  it("дробное количество и копейки — без ошибок округления", () => {
    const it_ = poschitat(s({ pozicii: [{ nazvanie: "x", kolvo: 1.5, ed: "ч", cena: 0.1 }, { nazvanie: "y", kolvo: 3, ed: "шт", cena: 0.1 }] }));
    expect(it_.stroki.map((r) => r.summaKop)).toEqual([15, 30]);
  });
  it("числа и даты — как в 1С", () => {
    expect(rubli(4_853_350)).toBe("48 533,50");
    expect(rubli(5)).toBe("0,05");
    expect(rubli(100_000_000_00)).toBe("100 000 000,00");
    expect(dataStr("2026-12-24")).toBe("24 декабря 2026 г.");
    expect(dataStr("2027-01-01")).toBe("1 января 2027 г.");
  });
  it("плохие реквизиты не проходят: ИНН, БИК, счёт, цена дробнее копейки, ставка НДС, пустой список", () => {
    const bad = (v: Partial<SchetVhod>) => SchetSchema.safeParse({ ...PRIMER_SCHETA, ...v }).success;
    expect(bad({ postavshchik: { ...PRIMER_SCHETA.postavshchik, inn: "123" } })).toBe(false);
    expect(bad({ bank: { ...PRIMER_SCHETA.bank, bik: "04452522" } })).toBe(false);
    expect(bad({ bank: { ...PRIMER_SCHETA.bank, schet: "4070281" } })).toBe(false);
    expect(bad({ pozicii: [{ nazvanie: "x", kolvo: 1, ed: "шт", cena: 1.005 }] })).toBe(false);
    expect(bad({ nds: { stavka: 18 as 20 } })).toBe(false);
    expect(bad({ pozicii: [] })).toBe(false);
    expect(bad({ data: "2026-02-30" })).toBe(false);
    expect(bad({ data: "2028-02-29" })).toBe(true);
    expect(bad({ postavshchik: { nazvanie: "ИП Иванов Иван Иванович", inn: "770000000000" }, podpisi: [{ dolzhnost: "Предприниматель", fio: "Иванов И. И." }] })).toBe(true);
  });
});

describe("разметка листа", () => {
  it("всё, что есть в образце счёта РФ: банк, БИК, счета, заголовок, стороны, таблица, итоги, прописью, подписи", async () => {
    const izm = await izmeritel();
    const listy = razmetka(s(), izm);
    expect(listy).toHaveLength(1);
    const t = teksty(listy)[0]!;
    for (const nuzhno of [
      "Банк получателя",
      "БИК",
      "044500000",
      "30101810000000000000",
      "40702810000000000000",
      "ИНН 7700000000",
      "КПП 770001001",
      "Получатель",
      "Счет на оплату № ЛК-2026-0001 от 24 декабря 2026 г.",
      "Поставщик",
      "Покупатель",
      "Основание:",
      "Товары (работы, услуги)",
      "Кол-во",
      "Цена",
      "Сумма",
      "45 000,00",
      "95,50",
      "3 533,50",
      "Итого:",
      "В том числе НДС (20%):",
      "8 088,92",
      "Всего к оплате:",
      "Всего наименований 2, на сумму 48 533,50 руб.",
      "Сорок восемь тысяч пятьсот тридцать три рубля 50 копеек",
      "Оплатить не позднее 31.12.2026.",
      "Руководитель",
      "Иванов И. И.",
      "Бухгалтер",
      "Петрова П. П.",
    ])
      expect(t, nuzhno).toContain(nuzhno);
  });

  it("ни одна надпись и линия не выходит за поля листа — на любом счёте (длинные названия, много позиций, три подписи)", async () => {
    const izm = await izmeritel();
    const nashSchet = SchetSchema.parse(dannyeSchetaPartneru({ poryadkovyj: 1, data: "2026-12-24", pokupatel: PRIMER_SCHETA.pokupatel, pozicii: PRIMER_SCHETA.pozicii }));
    const varianty = [s(), s(DLINNYJ), s(IP), nashSchet];
    for (const v of varianty) {
      const listy = razmetka(v, izm);
      for (const ops of listy)
        for (const o of ops) {
          if (o.t === "text") {
            expect(o.x, o.s).toBeGreaterThanOrEqual(POLE.l - 0.01);
            expect(o.x + izm(o.s, o.size, o.bold), o.s).toBeLessThanOrEqual(LIST.w - POLE.r + 0.01);
            expect(o.y, o.s).toBeGreaterThanOrEqual(POLE.niz - 4);
            expect(o.y + o.size, o.s).toBeLessThanOrEqual(LIST.h - POLE.verh + 0.01);
          } else if (o.t === "line") {
            for (const x of [o.x1, o.x2]) expect(x).toBeLessThanOrEqual(LIST.w - POLE.r + 0.01);
            for (const y of [o.y1, o.y2]) expect(y).toBeGreaterThanOrEqual(POLE.niz - 4);
          } else {
            expect(o.x + o.w).toBeLessThanOrEqual(LIST.w - POLE.r + 0.01);
            expect(o.y).toBeGreaterThanOrEqual(POLE.niz - 4);
          }
        }
    }
    // Надписи не наезжают друг на друга (рамки текста по ширине шрифта и высоте кегля) — урок: длинная фамилия в подписи залезала на соседнюю.
    for (const v of varianty)
      for (const ops of razmetka(v, izm)) {
        const ramki = ops.flatMap((o) => (o.t === "text" ? [{ s: o.s, x1: o.x, x2: o.x + izm(o.s, o.size, o.bold), y1: o.y - o.size * 0.2, y2: o.y + o.size * 0.75 }] : []));
        for (let i = 0; i < ramki.length; i++)
          for (let j = i + 1; j < ramki.length; j++) {
            const a = ramki[i]!;
            const b = ramki[j]!;
            const peresek = a.x1 < b.x2 - 0.5 && b.x1 < a.x2 - 0.5 && a.y1 < b.y2 - 0.5 && b.y1 < a.y2 - 0.5;
            expect(peresek, `«${a.s}» наезжает на «${b.s}»`).toBe(false);
          }
      }
    // 70 позиций — несколько листов, на втором — заголовок «лист 2» и снова шапка таблицы; итоги — один раз, на последнем.
    const mnogo = teksty(razmetka(varianty[1]!, izm));
    expect(mnogo.length).toBeGreaterThan(1);
    expect(mnogo[1]!.some((x) => x.endsWith("— лист 2"))).toBe(true);
    expect(mnogo[1]!).toContain("Товары (работы, услуги)");
    expect(mnogo.flat().filter((x) => x === "Всего к оплате:")).toHaveLength(1);
    expect(mnogo.at(-1)!).toContain("Всего к оплате:");
    expect(mnogo.flat()).toContain("Без налога (НДС)");
    expect(mnogo.flat().filter((x) => /^\d+$/.test(x) && Number(x) >= 1 && Number(x) <= 70).length).toBeGreaterThanOrEqual(70);
  });
});

describe("настройка счёта партнёру — один источник (nastrojki.json)", () => {
  const POKUPATEL = PRIMER_SCHETA.pokupatel;
  const POZICII = [{ nazvanie: "Услуга «Планировка в 3D» (доступ партнёра)", kolvo: 120, ed: "шт", cena: 150 }];

  it("файл настройки проходит проверку; решение владельца (❓353) — «Без НДС» (ИП), нумерация с 1", () => {
    const n = nastrojkiScheta();
    expect(n.nds.stavka).toBeNull();
    expect(n.nomer.nachalo).toBe(1);
    expect(n.prodavec.kpp).toBeUndefined(); // ИП — без КПП
    expect(n.prodavec.inn).toHaveLength(12);
  });

  it("реквизиты не зашиты в код: ИНН, ОГРНИП, БИК и счета есть только в nastrojki.json", () => {
    const n = nastrojkiScheta();
    const znachenija = [n.prodavec.inn, n.prodavec.ogrn!, n.bank.bik, n.bank.korSchet, n.bank.schet];
    const dir = path.join(process.cwd(), "lib/partner/schet");
    const kod = readdirSync(dir).filter((f) => f.endsWith(".ts"));
    expect(kod.length).toBeGreaterThanOrEqual(6);
    for (const f of kod) for (const z of znachenija) expect(readFileSync(path.join(dir, f), "utf8"), `${f}: ${z}`).not.toContain(z);
    for (const z of znachenija) expect(readFileSync(path.join(dir, "nastrojki.json"), "utf8")).toContain(z);
  });

  it("номер счёта: с первого номера настройки, по шаблону; меньше первого — ошибка", () => {
    const n = nastrojkiScheta();
    expect(nomerScheta(1, "2026-12-24")).toBe("1");
    expect(nomerScheta(42, "2026-12-24")).toBe("42");
    expect(() => nomerScheta(0, "2026-12-24")).toThrow(/меньше первого/);
    const svoj = NastrojkiSchema.parse({ ...n, nomer: { nachalo: 100, shablon: "RL-{god}-{n}" } });
    expect(nomerScheta(100, "2027-01-05", svoj)).toBe("RL-2027-100");
    expect(() => nomerScheta(99, "2027-01-05", svoj)).toThrow();
    expect(NastrojkiSchema.safeParse({ ...n, nomer: { nachalo: 1, shablon: "RL-2026" } }).success).toBe(false);
    expect(NastrojkiSchema.safeParse({ ...n, bank: { ...n.bank, bik: "123" } }).success).toBe(false);
  });

  it("счёт партнёру: продавец, банк, «Без налога (НДС)», подпись ИП — из настройки; ставка из настройки меняет счёт", async () => {
    const izm = await izmeritel();
    const n = nastrojkiScheta();
    const vhod = { poryadkovyj: 1, data: "2026-12-24", pokupatel: POKUPATEL, pozicii: POZICII };
    const t = teksty(razmetka(SchetSchema.parse(dannyeSchetaPartneru(vhod)), izm)).flat();
    for (const nuzhno of ["Счет на оплату № 1 от 24 декабря 2026 г.", "Без налога (НДС)", n.bank.bik, n.bank.korSchet, n.bank.schet, `ИНН ${n.prodavec.inn}`, "Предприниматель", "Всего наименований 1, на сумму 18 000,00 руб.", "Восемнадцать тысяч рублей 00 копеек"])
      expect(t, nuzhno).toContain(nuzhno);
    expect(t.join(" ")).toContain(`ОГРНИП ${n.prodavec.ogrn}`);
    expect(t.some((x) => x.startsWith("В том числе НДС"))).toBe(false);
    const s20 = poschitat(SchetSchema.parse(dannyeSchetaPartneru(vhod, { ...n, nds: { stavka: 20, vCene: true } })));
    expect(s20.ndsKop).toBe(300_000);
    const buf = await schetPartneru(vhod);
    expect((await PDFDocument.load(buf)).getTitle()).toBe("Счет на оплату № 1");
    if (process.env.SCHET_PRIMER_DIR) writeFileSync(`${process.env.SCHET_PRIMER_DIR}/schet-partneru.pdf`, buf);
  });
});

describe("PDF", () => {
  it("шрифт знает все буквы счёта: кириллица, Ё, №, «», — (знака ₽ в Liberation нет — пишем «руб.», как 1С)", () => {
    const { obych, zhir } = shriftyFajly();
    for (const bajty of [obych, zhir]) {
      const f = fontkit.create(bajty);
      const nado = "АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯабвгдеёжзийклмнопрстуфхцчшщъыьэюя№«»—–…0123456789,.:;()%-/+ ";
      for (const ch of nado) expect(f.hasGlyphForCodePoint(ch.codePointAt(0)!), `${f.postscriptName}: ${ch}`).toBe(true);
    }
  });

  it("шрифты — файлами .ttf (не строкой в коде), в git и в сборке standalone (outputFileTracingIncludes)", () => {
    const ttf = readdirSync(path.join(process.cwd(), SHRIFT_PAPKA)).filter((f) => f.endsWith(".ttf")).sort();
    expect(ttf).toEqual(["LiberationSans-Bold-schet.ttf", "LiberationSans-Regular-schet.ttf"]);
    const kod = readFileSync(path.join(process.cwd(), "lib/partner/schet/shrift.ts"), "utf8");
    for (const f of ttf) expect(kod).toContain(`${SHRIFT_PAPKA}/${f}`);
    expect(kod).not.toMatch(/[A-Za-z0-9+/]{200,}/); // base64 в коде conveyor_ids принимает за ID туров
    expect(readFileSync(path.join(process.cwd(), "next.config.mjs"), "utf8")).toContain(`"./${SHRIFT_PAPKA}/*.ttf"`);
    expect(readFileSync(path.join(process.cwd(), ".dockerignore"), "utf8")).not.toMatch(/^(\*\.ttf|lib\/?|lib\/partner.*)$/m);
  });

  it("schet() → настоящий PDF A4 со встроенным шрифтом; тот же вход — тот же файл; меньше 100 КБ", async () => {
    const buf = await schet(PRIMER_SCHETA);
    expect(buf.subarray(0, 5).toString()).toBe("%PDF-");
    expect(buf.length).toBeLessThan(100_000);
    const doc = await PDFDocument.load(buf);
    expect(doc.getPageCount()).toBe(1);
    const { width, height } = doc.getPage(0).getSize();
    expect([Math.round(width), Math.round(height)]).toEqual([595, 842]);
    expect(doc.getTitle()).toBe("Счет на оплату № ЛК-2026-0001");
    expect(doc.getCreationDate()?.toISOString()).toBe("2026-12-24T00:00:00.000Z");
    const vstroeno = doc.context.enumerateIndirectObjects().filter(([, o]: [PDFRef, PDFObject]) => o instanceof PDFDict && o.has(PDFName.of("FontFile2")));
    expect(vstroeno).toHaveLength(2); // обычный и жирный — внутри файла, у получателя не подменятся
    expect((await schet(PRIMER_SCHETA)).equals(buf)).toBe(true);
    const dir = process.env.SCHET_PRIMER_DIR;
    if (dir) {
      writeFileSync(`${dir}/primer-scheta.pdf`, buf);
      writeFileSync(`${dir}/schet-mnogo-listov.pdf`, await schet({ ...PRIMER_SCHETA, ...DLINNYJ }));
      writeFileSync(`${dir}/schet-ip.pdf`, await schet({ ...PRIMER_SCHETA, ...IP }));
    }
  });

  it("70 позиций — несколько листов в одном файле", async () => {
    const doc = await PDFDocument.load(await schet({ ...PRIMER_SCHETA, ...DLINNYJ }));
    expect(doc.getPageCount()).toBeGreaterThan(1);
  });

  it("плохие данные — исключение с понятной причиной, файла нет", async () => {
    await expect(schet({ ...PRIMER_SCHETA, bank: { ...PRIMER_SCHETA.bank, bik: "1" } })).rejects.toThrow(/БИК/);
  });
});
