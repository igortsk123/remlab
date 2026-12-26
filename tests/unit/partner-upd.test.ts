// УПД по оплаченному счёту (Z139): сборка файла ФНС 5.03 (статус 2, без НДС), проверка реквизитов, регион по адресу, кодировка windows-1251.
// Образец `tests/fixtures/upd/*.xml` сверяется со схемой ФНС отдельно (`tools/ops/upd_xsd_check.py`, шаг CI); здесь — что файл ровно как образец.
// Образцы обновить: `UPD_OBRAZCY=zapisat pnpm vitest run tests/unit/partner-upd.test.ts`, затем `python3 -I tools/ops/upd_xsd_check.py`.

import { readFileSync, writeFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { dataXml, dengiXml, fioIzNazvaniya, kolvoXml, uchastnikNeHvataet, updNeHvataet, type UpdVhod } from "@/lib/partner/upd/dannye";
import { vWin1251 } from "@/lib/partner/upd/kodirovka";
import { indeksPoAdresu, regionPoAdresu } from "@/lib/partner/upd/regiony";
import { imyaFajlaUpd, updXml } from "@/lib/partner/upd/xml";

const PRODAVEC = {
  nazvanie: "ИП ШУБИНА ЮЛИЯ АЛЕКСАНДРОВНА",
  inn: "420221376189",
  ogrn: "325420500121439",
  adres: "652780, РОССИЯ, Кемеровская область - Кузбасс, Гурьевский, Гурьевск, ул, Кирова, 59, 29",
};
const VHOD_OOO: UpdVhod = {
  nomer: "12",
  data: "2026-12-26",
  vremya: "14.05.09",
  prodavec: PRODAVEC,
  pokupatel: { nazvanie: 'ООО "Этажи-Партнёр"', inn: "7707083893", kpp: "770701001", ogrn: "1027700132195", adres: "107078, г. Москва, ул. Мясницкая, д. 35, оф. 4" },
  dogovor: { nomer: "РЛ-17", data: "2026-12-10" },
  pozicii: [{ nazvanie: "Распознавание планировки по фото в векторный чертёж (Пакет 50 шт.)", kolvo: 50, ed: "шт", okei: "796", cena: 149 }],
};
const VHOD_IP: UpdVhod = {
  ...VHOD_OOO,
  nomer: "13",
  pokupatel: { nazvanie: "ИП Иванов Иван Иванович", inn: "540123456789", ogrn: "304540123400012", adres: "630099, Новосибирская обл., г. Новосибирск, Красный пр-кт, 1" },
  dogovor: null,
};
const OBRAZCY: [string, UpdVhod][] = [
  ["upd-ooo.xml", VHOD_OOO],
  ["upd-ip.xml", VHOD_IP],
];
const PAPKA = new URL("../fixtures/upd/", import.meta.url);

describe("УПД: файл по образцу", () => {
  for (const [imya, vhod] of OBRAZCY) {
    it(`${imya}: файл совпадает с образцом, схема ФНС проверяет его отдельно`, () => {
      const f = updXml(vhod);
      if (process.env.UPD_OBRAZCY === "zapisat") writeFileSync(new URL(imya, PAPKA), f.bajty);
      expect(f.bajty.equals(readFileSync(new URL(imya, PAPKA)))).toBe(true);
    });
  }

  it("статус 2: функция «ДОП», без НДС, версия 5.03, windows-1251", () => {
    const f = updXml(VHOD_OOO);
    expect(f.xml).toContain('encoding="windows-1251"');
    expect(f.xml).toContain('ВерсФорм="5.03"');
    expect(f.xml).toContain('КНД="1115131"');
    expect(f.xml).toContain('Функция="ДОП"');
    expect(f.xml).not.toContain("СЧФ");
    expect(f.xml).toContain('НалСт="без НДС"');
    expect(f.xml).toContain("<БезНДС>без НДС</БезНДС>");
    expect(f.xml).toContain('ВремИнфПр="14.05.09"');
  });

  it("суммы и количество: 50 × 149 = 7450.00; без лишних нулей; в «Всего» то же", () => {
    const f = updXml(VHOD_OOO);
    expect(f.xml).toContain('КолТов="50"');
    expect(f.xml).toContain('ЦенаТов="149.00"');
    expect(f.xml).toContain('СтТовБезНДС="7450.00"');
    expect(f.xml).toContain('СтТовУчНалВсего="7450.00"');
    expect(f.xml).toContain('СтТовБезНДСВсего="7450.00"');
  });

  it("продавец ИП: ФИО из названия, ОГРНИП; покупатель ООО: НаимОрг, КПП", () => {
    const x = updXml(VHOD_OOO).xml;
    expect(x).toContain('<СвИП ИННФЛ="420221376189" ОГРНИП="325420500121439"><ФИО Фамилия="Шубина" Имя="Юлия" Отчество="Александровна"/></СвИП>');
    expect(x).toContain('<СвЮЛУч НаимОрг="ООО &quot;Этажи-Партнёр&quot;" ИННЮЛ="7707083893" КПП="770701001"/>');
    expect(x).toContain('<АдрРФ Индекс="652780" КодРегион="42" НаимРегион="Кемеровская область - Кузбасс"');
    expect(x).toContain('<АдрРФ Индекс="107078" КодРегион="77" НаимРегион="Москва"');
  });

  it("покупатель ИП: СвИП с ФИО, КПП не пишем", () => {
    const x = updXml(VHOD_IP).xml;
    expect(x).toContain('<СвИП ИННФЛ="540123456789" ОГРНИП="304540123400012"><ФИО Фамилия="Иванов" Имя="Иван" Отчество="Иванович"/></СвИП>');
    expect(x).not.toContain('КПП="');
    expect(x).toContain('КодРегион="54" НаимРегион="Новосибирская область"');
  });

  it("основание: договор с датой — «ОснПер», без договора — «БезДокОснПер»", () => {
    expect(updXml(VHOD_OOO).xml).toContain('<ОснПер РеквНаимДок="Договор" РеквНомерДок="РЛ-17" РеквДатаДок="10.12.2026"/>');
    const bez = updXml(VHOD_IP).xml;
    expect(bez).toContain("<БезДокОснПер>1</БезДокОснПер>");
    expect(bez).not.toContain("<ОснПер");
    expect(updXml({ ...VHOD_OOO, dogovor: { nomer: "РЛ-17", data: null } }).xml).toContain("<БезДокОснПер>1</БезДокОснПер>");
  });

  it("подписант и передавший — предприниматель-продавец", () => {
    const x = updXml(VHOD_OOO).xml;
    expect(x).toContain('<Подписант Должн="Индивидуальный предприниматель" СпосПодтПолном="1">');
    expect(x).toContain('<РабОргПрод Должность="Индивидуальный предприниматель">');
  });

  it("имя файла: ON_NSCHFDOPPR_<покупатель>_<продавец>_<дата>_<GUID>, то же при повторе, другой номер — другой GUID", () => {
    const a = imyaFajlaUpd(VHOD_OOO);
    expect(a).toMatch(/^ON_NSCHFDOPPR_7707083893_420221376189_20261226_[0-9A-F]{8}(-[0-9A-F]{4}){3}-[0-9A-F]{12}$/);
    expect(imyaFajlaUpd({ ...VHOD_OOO })).toBe(a);
    expect(imyaFajlaUpd({ ...VHOD_OOO, nomer: "14" })).not.toBe(a);
    expect(updXml(VHOD_OOO).imya).toBe(`${a}.xml`);
    expect(updXml(VHOD_OOO).xml).toContain(`ИдФайл="${a}"`);
  });

  it("опасные знаки в названии экранируются, управляющие вырезаются", () => {
    const f = updXml({ ...VHOD_OOO, pokupatel: { ...VHOD_OOO.pokupatel, nazvanie: "ООО <Тест> & «Ко»\u0001" } });
    expect(f.xml).toContain('НаимОрг="ООО &lt;Тест&gt; &amp; «Ко»"');
    expect(f.xml).not.toContain("\u0001");
  });

  it("не хватает данных — исключение со списком, файла нет", () => {
    expect(() => updXml({ ...VHOD_OOO, pokupatel: { ...VHOD_OOO.pokupatel, ogrn: "", adres: "" } })).toThrow(/покупатель: ОГРН.*покупатель: адрес/);
  });
});

describe("УПД: проверка реквизитов", () => {
  it("полный комплект — пусто", () => {
    expect(updNeHvataet(VHOD_OOO)).toEqual([]);
    expect(updNeHvataet(VHOD_IP)).toEqual([]);
  });
  it("организация без КПП и ОГРН, адрес без региона и индекса", () => {
    expect(uchastnikNeHvataet({ nazvanie: "ООО А", inn: "7707083893", adres: "ул. Мясницкая, 35" }, "покупатель")).toEqual([
      "покупатель: КПП",
      "покупатель: ОГРН",
      "покупатель: регион в адресе (например «Кемеровская область»)",
    ]);
    expect(uchastnikNeHvataet({ nazvanie: "ООО А", inn: "7707083893", kpp: "770701001", ogrn: "1027700132195", adres: "г. Москва, ул. Мясницкая, 35" }, "покупатель")).toEqual([
      "покупатель: индекс в начале адреса (6 цифр)",
    ]);
  });
  it("ИП: ОГРНИП 15 цифр, ФИО в названии обязательно; ОГРН из 13 цифр ИП не подходит", () => {
    expect(uchastnikNeHvataet({ nazvanie: "ИП", inn: "540123456789", ogrn: "1027700132195", adres: "630099, Новосибирская область, 1" }, "покупатель")).toEqual([
      "покупатель: ФИО предпринимателя в названии («ИП Фамилия Имя Отчество»)",
      "покупатель: ОГРНИП",
    ]);
  });
  it("позиций нет, дата кривая, номер пустой", () => {
    expect(updNeHvataet({ ...VHOD_OOO, pozicii: [], data: "26.12.2026", nomer: " " })).toEqual(["дата документа", "номер документа", "строка услуги"]);
  });
  it("ИНН неверной длины", () => {
    expect(uchastnikNeHvataet({ nazvanie: "Х", inn: "123" }, "продавец")[0]).toBe("продавец: ИНН");
  });
});

describe("УПД: PDF с теми же полями", () => {
  const izmeritel = async () => {
    const { PDFDocument } = await import("pdf-lib");
    const { shrifty } = await import("@/lib/partner/schet");
    return (await shrifty(await PDFDocument.create())).izm;
  };
  const SCHET = { nomer: "12", data: "2026-12-20" };

  it("на листе все сведения XML: статус 2, номер и дата, стороны, строка услуги, «без НДС», основание, подписант", async () => {
    const { razmetkaUpd } = await import("@/lib/partner/upd/razmetka");
    const t = razmetkaUpd(VHOD_OOO, await izmeritel(), SCHET).flatMap((o) => (o.t === "text" ? [o.s] : [])).join(" | ");
    for (const s of ["Универсальный | передаточный | документ", "Статус: | 2", "Счет-фактура № | 12 | от | 26 декабря 2026 г. | (1)", "ИП ШУБИНА ЮЛИЯ АЛЕКСАНДРОВНА | (2)", "ООО \"Этажи-Партнёр\" | (6)",
      "7707083893/770701001 | (6б)", "ОГРНИП 325420500121439", "Оплата по счёту № 12 от 20.12.2026", "Договор № РЛ-17 от 10.12.2026 | (8)", "Договор № РЛ-17 от 10.12.2026 | [9]",
      "векторный чертёж (Пакет", "50 шт.)", "7 450,00", "без НДС", "Шубина Ю. А.", "не передан"]) {
      expect(t, s).toContain(s);
    }
  });

  it("форма по постановлению 1137: все номера строк, граф и передачи/приёмки на месте (образец владельца TG 5798)", async () => {
    const { razmetkaUpd } = await import("@/lib/partner/upd/razmetka");
    const ts = razmetkaUpd(VHOD_OOO, await izmeritel(), SCHET).flatMap((o) => (o.t === "text" ? [o.s] : []));
    for (const m of ["(1)", "(1а)", "(2)", "(2а)", "(2б)", "(3)", "(4)", "(5)", "(6)", "(6а)", "(6б)", "(7)", "(8)"]) expect(ts, m).toContain(m);
    for (let n = 9; n <= 20; n++) expect(ts, "[" + n + "]").toContain("[" + n + "]");
    for (const g of ["А", "Б", "1", "2", "2а", "3", "4", "5", "6", "7", "8", "9", "10", "10а", "11"]) expect(ts, "графа " + g).toContain(g);
    expect(ts.filter((t) => t === "7 450,00").length, "сумма: строка услуги (графы 5 и 9) и «Всего к оплате» (5 и 9)").toBe(4);
    expect(ts.filter((t) => t === "Шубина Ю. А.").length, "ФИО ИП: подпись под таблицей, [11] и [14]").toBe(3);
    for (const s of ["Всего к оплате", "M.П.".replace("M", "М"), "Приложение № 1", "от 26 декабря 2011 г. № 1137", "Документ составлен на", "Главный бухгалтер", "Руководитель организации"]) expect(ts, s).toContain(s);
  });

  it("строка (8) и основание [9] — из договора партнёра; договора нет — прочерк; пустые строки — прочерк", async () => {
    const { razmetkaUpd } = await import("@/lib/partner/upd/razmetka");
    const izm = await izmeritel();
    const chast = (v: typeof VHOD_OOO, nach: string, konec: string) => {
      const ts = razmetkaUpd(v, izm, SCHET).flatMap((o) => (o.t === "text" ? [o.s] : []));
      const i = ts.indexOf(konec);
      expect(i, konec).toBeGreaterThan(0);
      return ts[i - 1]!;
    };
    expect(chast(VHOD_OOO, "", "(8)")).toBe("Договор № РЛ-17 от 10.12.2026");
    expect(chast(VHOD_OOO, "", "[9]")).toBe("Договор № РЛ-17 от 10.12.2026");
    const bez = { ...VHOD_OOO, dogovor: null };
    expect(chast(bez, "", "(8)")).toBe("—");
    expect(chast(bez, "", "[9]")).toBe("—");
    expect(chast({ ...VHOD_OOO, dogovor: { nomer: "  ", data: "2026-12-10" } }, "", "(8)")).toBe("—");
    expect(chast({ ...VHOD_OOO, dogovor: { nomer: "А-5", data: "" } }, "", "(8)")).toBe("Договор № А-5");
    for (const m of ["(1а)", "(4)", "(5)", "[10]"]) expect(chast(VHOD_OOO, "", m), m).toBe("—");
  });

  it("ничего не вылезает за поля листа, у длинного названия — перенос строк", async () => {
    const { razmetkaUpd, LIST_UPD, POLE_UPD } = await import("@/lib/partner/upd/razmetka");
    const dlinnoe = { ...VHOD_OOO, pozicii: [{ ...VHOD_OOO.pozicii[0]!, nazvanie: "Распознавание планировки по фото в векторный чертёж ".repeat(8) }] };
    const izm = await izmeritel();
    for (const v of [VHOD_OOO, VHOD_IP, dlinnoe]) {
      for (const o of razmetkaUpd(v, izm, SCHET)) {
        if (o.t === "text") {
          expect(o.x).toBeGreaterThanOrEqual(POLE_UPD.l - 0.01);
          expect(o.x + izm(o.s, o.size, o.bold)).toBeLessThanOrEqual(LIST_UPD.w - POLE_UPD.r + 0.01);
          expect(o.y).toBeGreaterThan(POLE_UPD.niz - 12);
        }
      }
    }
  });

  it("PDF: настоящий файл, один лист вдоль; тот же вход — те же байты; нехватка данных — ошибка", async () => {
    const { updPdf } = await import("@/lib/partner/upd/pdf");
    const a = await updPdf(VHOD_OOO, SCHET);
    if (process.env.UPD_PDF_V) writeFileSync(process.env.UPD_PDF_V, a); // посмотреть глазами: UPD_PDF_V=/путь.pdf
    expect(a.subarray(0, 5).toString()).toBe("%PDF-");
    const { PDFDocument } = await import("pdf-lib");
    const doc = await PDFDocument.load(a);
    expect(doc.getPageCount()).toBe(1);
    expect(doc.getPage(0).getWidth()).toBeGreaterThan(doc.getPage(0).getHeight());
    expect((await updPdf(VHOD_OOO, SCHET)).equals(a)).toBe(true);
    await expect(updPdf({ ...VHOD_OOO, pokupatel: { ...VHOD_OOO.pokupatel, adres: "" } }, SCHET)).rejects.toThrow(/покупатель: адрес/);
  });
});

describe("УПД: мелочи", () => {
  it("число и дата для файла", () => {
    expect(dengiXml(149)).toBe("149.00");
    expect(dengiXml(0.1 + 0.2)).toBe("0.30");
    expect(kolvoXml(1.5)).toBe("1.5");
    expect(kolvoXml(50)).toBe("50");
    expect(dataXml("2026-01-05")).toBe("05.01.2026");
  });
  it("ФИО из названия ИП", () => {
    expect(fioIzNazvaniya("ИП ШУБИНА ЮЛИЯ АЛЕКСАНДРОВНА")).toEqual({ familiya: "Шубина", imya: "Юлия", otchestvo: "Александровна" });
    expect(fioIzNazvaniya("Индивидуальный предприниматель Салтыков-Щедрин Михаил")).toEqual({ familiya: "Салтыков-Щедрин", imya: "Михаил" });
    expect(fioIzNazvaniya("ИП Иван")).toBeNull();
    expect(fioIzNazvaniya("ИП Иванов Иван Иванович Петрович")).toBeNull();
    expect(fioIzNazvaniya("ИП Ivanov Ivan")).toBeNull();
  });
  it("регион и индекс по адресу", () => {
    expect(regionPoAdresu("652780, Кемеровская область - Кузбасс, Гурьевск")?.kod).toBe("42");
    expect(regionPoAdresu("г. Москва, ул. Тверская")?.kod).toBe("77");
    expect(regionPoAdresu("Московская обл., г. Химки")?.kod).toBe("50");
    expect(regionPoAdresu("Санкт-Петербург, Невский пр.")?.kod).toBe("78");
    expect(regionPoAdresu("Республика Алтай, Горно-Алтайск")?.kod).toBe("04");
    expect(regionPoAdresu("Алтайский край, Барнаул")?.kod).toBe("22");
    expect(regionPoAdresu("Ёлки-Палки")).toBeNull();
    expect(indeksPoAdresu("652780, Гурьевск")).toBe("652780");
    expect(indeksPoAdresu("Гурьевск, 652780")).toBeNull();
    expect(indeksPoAdresu("65278, Гурьевск")).toBeNull();
  });
  it("windows-1251: кириллица, «ё», №, кавычки; неизвестный знак — ошибка", () => {
    expect([...vWin1251("Аяёа№«»")]).toEqual([0xc0, 0xff, 0xb8, 0xe0, 0xb9, 0xab, 0xbb]);
    expect([...vWin1251("Ё—a1")]).toEqual([0xa8, 0x97, 0x61, 0x31]);
    expect(() => vWin1251("日")).toThrow(/не передать/);
    expect(() => vWin1251("₽")).toThrow(/руб/);
  });
});
