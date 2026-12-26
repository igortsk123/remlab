// УПД в формате ФНС 5.03 (приказ ЕД-7-26/970@, схема ON_NSCHFDOPPR_1_997_01_05_03_05, с 01.01.2026) — Z139, ответ владельца 26.12.
// Статус УПД 2: «Функция = ДОП» (только передаточный документ), продавец на УСН — НДС «без НДС». Файл — windows-1251, как требует формат.
// Сверка с официальной схемой ФНС — `tools/ops/upd_xsd_check.py` (в CI): образцы лежат в `tests/fixtures/upd/`. Идентификаторы ЭДО (ИдПолуч/ИдОтпр)
// у нас нет, в имя файла кладём ИНН сторон — оператор ЭДО при отправке заменит на свои.

import { createHash } from "node:crypto";
import { dataXml, dengiXml, fioIzNazvaniya, kolvoXml, updNeHvataet, type Fio, type Uchastnik, type UpdVhod } from "./dannye";
import { vWin1251 } from "./kodirovka";
import { indeksPoAdresu, regionPoAdresu } from "./regiony";

export const VERSIYA_PROGRAMMY = "RemLab 1.0";
export const KND_UPD = "1115131";

const esc = (s: string): string =>
  s
    .replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f]/g, "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");

type Atr = Record<string, string | undefined>;
const atr = (a: Atr): string =>
  Object.entries(a)
    .filter(([, v]) => v !== undefined && v !== "")
    .map(([k, v]) => ` ${k}="${esc(v!)}"`)
    .join("");
const tag = (imya: string, a: Atr, deti?: string): string => (deti ? `<${imya}${atr(a)}>${deti}</${imya}>` : `<${imya}${atr(a)}/>`);

const fioTag = (f: Fio): string => tag("ФИО", { Фамилия: f.familiya, Имя: f.imya, Отчество: f.otchestvo });

function adresTag(adres: string): string {
  const r = regionPoAdresu(adres)!;
  const tekst = adres.replace(/^\s*\d{6}[\s,]*/, "").trim();
  return tag("Адрес", {}, tag("АдрРФ", { Индекс: indeksPoAdresu(adres) ?? undefined, КодРегион: r.kod, НаимРегион: r.naim, ИныеСвед: tekst }));
}

function uchastnikTag(imya: "СвПрод" | "СвПокуп", u: Uchastnik): string {
  const idSv =
    u.inn.length === 12
      ? tag("СвИП", { ИННФЛ: u.inn, ОГРНИП: u.ogrn ?? undefined }, fioTag(fioIzNazvaniya(u.nazvanie)!))
      : tag("СвЮЛУч", { НаимОрг: u.nazvanie, ИННЮЛ: u.inn, КПП: u.kpp ?? undefined });
  return tag(imya, { СокрНаим: u.nazvanie }, tag("ИдСв", {}, idSv) + adresTag(u.adres!));
}

/** Детерминированный GUID из ключевых полей: тот же документ — то же имя файла. */
export function guidUpd(v: Pick<UpdVhod, "nomer" | "data"> & { prodavecInn: string; pokupatelInn: string }): string {
  const h = createHash("sha1").update(`upd|${v.prodavecInn}|${v.pokupatelInn}|${v.nomer}|${v.data}`).digest("hex").toUpperCase();
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20, 32)}`;
}

/** Имя файла без расширения (оно же ИдФайл): ON_NSCHFDOPPR_<получатель>_<отправитель>_<дата>_<GUID>. */
export function imyaFajlaUpd(v: UpdVhod): string {
  const guid = guidUpd({ nomer: v.nomer, data: v.data, prodavecInn: v.prodavec.inn, pokupatelInn: v.pokupatel.inn });
  return `ON_NSCHFDOPPR_${v.pokupatel.inn}_${v.prodavec.inn}_${v.data.replaceAll("-", "")}_${guid}`;
}

export type UpdFajl = { imya: string; xml: string; bajty: Buffer };

/** УПД (статус 2) → файл ФНС 5.03. Не хватает реквизитов — исключение со списком (экран проверяет это заранее и показывает человеку). */
export function updXml(v: UpdVhod): UpdFajl {
  const net = updNeHvataet(v);
  if (net.length > 0) throw new Error(`для УПД не хватает: ${net.join("; ")}`);
  const imya = imyaFajlaUpd(v);
  const summa = v.pozicii.reduce((s, p) => s + Math.round(p.kolvo * p.cena * 100), 0) / 100;
  const stroki = v.pozicii
    .map((p, i) => {
      const st = dengiXml(p.kolvo * p.cena);
      return tag(
        "СведТов",
        { НомСтр: String(i + 1), НаимТов: p.nazvanie, ОКЕИ_Тов: p.okei, НаимЕдИзм: p.ed, КолТов: kolvoXml(p.kolvo), ЦенаТов: dengiXml(p.cena), СтТовБезНДС: st, НалСт: "без НДС", СтТовУчНал: st },
        tag("ДопСведТов", { ПрТовРаб: "3" }) + tag("СумНал", {}, tag("БезНДС", {}, "без НДС")),
      );
    })
    .join("");
  const d = v.dogovor && v.dogovor.nomer.trim() && v.dogovor.data ? v.dogovor : null;
  const osnovanie = d ? tag("ОснПер", { РеквНаимДок: "Договор", РеквНомерДок: d.nomer.trim(), РеквДатаДок: dataXml(d.data!) }) : tag("БезДокОснПер", {}, "1");
  const fioProd = fioIzNazvaniya(v.prodavec.nazvanie);
  const dolzhnost = v.dolzhnost ?? "Индивидуальный предприниматель";
  const podpisant = fioProd ? tag("Подписант", { Должн: dolzhnost, СпосПодтПолном: "1" }, fioTag(fioProd)) : "";
  const peredal = fioProd ? tag("СвЛицПер", {}, tag("РабОргПрод", { Должность: dolzhnost }, fioTag(fioProd))) : "";
  const doc = tag(
    "Документ",
    {
      КНД: KND_UPD,
      Функция: "ДОП",
      ПоФактХЖ: "Документ об оказании услуг",
      НаимДокОпр: "Универсальный передаточный документ",
      ДатаИнфПр: dataXml(v.data),
      ВремИнфПр: v.vremya ?? "00.00.00",
      НаимЭконСубСост: v.prodavec.nazvanie,
    },
    tag(
      "СвСчФакт",
      { НомерДок: v.nomer, ДатаДок: dataXml(v.data) },
      uchastnikTag("СвПрод", v.prodavec) + uchastnikTag("СвПокуп", v.pokupatel) + tag("ДенИзм", { КодОКВ: "643", НаимОКВ: "Российский рубль" }),
    ) +
      tag(
        "ТаблСчФакт",
        {},
        stroki + tag("ВсегоОпл", { СтТовБезНДСВсего: dengiXml(summa), СтТовУчНалВсего: dengiXml(summa) }, tag("СумНалВсего", {}, tag("БезНДС", {}, "без НДС"))),
      ) +
      tag("СвПродПер", {}, tag("СвПер", { СодОпер: "Услуги оказаны в полном объеме", ДатаПер: dataXml(v.data) }, osnovanie + peredal)) +
      podpisant,
  );
  const xml = `<?xml version="1.0" encoding="windows-1251"?>\n${tag("Файл", { ИдФайл: imya, ВерсФорм: "5.03", ВерсПрог: VERSIYA_PROGRAMMY }, doc)}\n`;
  return { imya: `${imya}.xml`, xml, bajty: vWin1251(xml) };
}
