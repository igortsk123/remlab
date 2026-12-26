// Разметка PDF-вида УПД (Z139, ответ владельца 26.12: «простой PDF с теми же полями»): A4 вдоль, как настоящий УПД. Это не официальная печатная форма
// (Приложение № 1 к письму ФНС), а наглядный лист с теми же сведениями, что в XML: статус 2, стороны, строка услуги, «без НДС», основание, подписант.
// Только геометрия (список команд), рисует `pdf.ts`; отдельно — чтобы тест видел содержание и что ничто не вылезает за поля.

import { kolvoStr, rubli } from "@/lib/partner/schet/dannye";
import { perenos, type Izmerit, type Op } from "@/lib/partner/schet/razmetka";
import { dataXml, fioIzNazvaniya, type Uchastnik, type UpdVhod } from "./dannye";

export const LIST_UPD = { w: 841.89, h: 595.28 } as const; // A4 вдоль
export const POLE_UPD = { l: 30, r: 30, verh: 28, niz: 28 } as const;
const SHIR = LIST_UPD.w - POLE_UPD.l - POLE_UPD.r;
const PAD = 3;
const SZ = 8.5;
const VYS = (size: number) => size * 1.22;
/** Колонки таблицы: №, наименование, код ОКЕИ, единица, количество, цена, стоимость без НДС, ставка, сумма НДС, стоимость с налогом. Сумма — ширина листа в полях. */
const KOL = [24, 262, 44, 34, 50, 64, 92, 56, 60, 95] as const;
const GOLOVA = ["№", "Наименование услуги", "Код ОКЕИ", "Ед.", "Кол-во", "Цена", "Стоимость без НДС", "Налог. ставка", "Сумма НДС", "Стоимость с налогом"] as const;

const kop = (rub: number) => Math.round(rub * 100);
const reqStr = (u: Uchastnik): string[] => {
  const ip = u.inn.length === 12;
  return [
    u.nazvanie,
    `ИНН${ip ? "" : "/КПП"}: ${u.inn}${!ip && u.kpp ? ` / ${u.kpp}` : ""}`,
    `${ip ? "ОГРНИП" : "ОГРН"}: ${u.ogrn ?? "—"}`,
    `Адрес: ${u.adres ?? "—"}`,
  ];
};

/** Лист УПД: список команд. `schet` — номер и дата счёта, по которому оказана услуга (необязательно). */
export function razmetkaUpd(v: UpdVhod, izm: Izmerit, schet?: { nomer: string; data: string } | null): Op[] {
  const ops: Op[] = [];
  let y = POLE_UPD.verh; // сверху вниз; в команды — снизу вверх
  const text = (s: string, x: number, size: number, bold = false) => ops.push({ t: "text", s, x, y: LIST_UPD.h - y - size, size, bold });
  const stroki = (s: string, x: number, shir: number, size = SZ, bold = false): number => {
    const ls = perenos(s, shir, size, bold, izm);
    for (const l of ls) {
      text(l, x, size, bold);
      y += VYS(size);
    }
    return ls.length;
  };

  text("Универсальный передаточный документ", POLE_UPD.l, 14, true);
  const status = "Статус 2: только передаточный документ (продавец на УСН, без НДС)";
  text(status, LIST_UPD.w - POLE_UPD.r - izm(status, SZ, false), SZ, false);
  y += VYS(14) + 2;
  text(`№ ${v.nomer} от ${dataXml(v.data)}`, POLE_UPD.l, 11, true);
  y += VYS(11) + 6;

  // Продавец и покупатель — два столбца
  const polovina = (SHIR - 12) / 2;
  const blok = (zagolovok: string, u: Uchastnik, x: number): number => {
    const y0 = y;
    text(zagolovok, x, SZ, true);
    y += VYS(SZ);
    for (const [i, s] of reqStr(u).entries()) stroki(s, x, polovina, SZ, i === 0);
    const konec = y;
    y = y0;
    return konec;
  };
  const k1 = blok("Продавец", v.prodavec, POLE_UPD.l);
  const k2 = blok("Покупатель", v.pokupatel, POLE_UPD.l + polovina + 12);
  y = Math.max(k1, k2) + 4;

  const dop: string[] = ["Валюта: российский рубль (код 643)"];
  if (schet) dop.push(`Оплата по счёту № ${schet.nomer} от ${dataXml(schet.data)}`);
  if (v.dogovor?.nomer.trim()) dop.push(`Основание: договор № ${v.dogovor.nomer.trim()}${v.dogovor.data ? ` от ${dataXml(v.dogovor.data)}` : ""}`);
  stroki(dop.join(" · "), POLE_UPD.l, SHIR);
  y += 6;

  // Таблица
  const x0 = POLE_UPD.l;
  const kolX = KOL.reduce<number[]>((a, w) => [...a, a[a.length - 1]! + w], [x0]);
  const yTab = y;
  const yacheika = (cells: string[], bold: boolean, vyravn: ("l" | "r" | "c")[]): number => {
    const yTop = y;
    const lines = cells.map((c, i) => perenos(c, KOL[i]! - 2 * PAD, SZ, bold, izm));
    const vysota = Math.max(...lines.map((l) => l.length)) * VYS(SZ) + 2 * PAD;
    lines.forEach((ls, i) => {
      ls.forEach((l, k) => {
        const w = izm(l, SZ, bold);
        const x = vyravn[i] === "r" ? kolX[i + 1]! - PAD - w : vyravn[i] === "c" ? kolX[i]! + (KOL[i]! - w) / 2 : kolX[i]! + PAD;
        ops.push({ t: "text", s: l, x, y: LIST_UPD.h - (yTop + PAD + k * VYS(SZ)) - SZ, size: SZ, bold });
      });
    });
    y = yTop + vysota;
    ops.push({ t: "line", x1: x0, y1: LIST_UPD.h - y, x2: x0 + SHIR, y2: LIST_UPD.h - y, w: 0.5 });
    return vysota;
  };
  ops.push({ t: "line", x1: x0, y1: LIST_UPD.h - y, x2: x0 + SHIR, y2: LIST_UPD.h - y, w: 0.5 });
  yacheika([...GOLOVA], true, ["c", "c", "c", "c", "c", "c", "c", "c", "c", "c"]);
  let summaKop = 0;
  for (const [i, p] of v.pozicii.entries()) {
    const st = Math.round(p.kolvo * kop(p.cena));
    summaKop += st;
    yacheika(
      [String(i + 1), p.nazvanie, p.okei, p.ed, kolvoStr(p.kolvo), rubli(kop(p.cena)), rubli(st), "без НДС", "без НДС", rubli(st)],
      false,
      ["c", "l", "c", "c", "r", "r", "r", "c", "c", "r"],
    );
  }
  yacheika(["", "Всего к оплате", "", "", "", "", rubli(summaKop), "", "без НДС", rubli(summaKop)], true, ["c", "l", "c", "c", "c", "c", "r", "c", "c", "r"]);
  // рамка и вертикали таблицы
  for (const x of kolX) ops.push({ t: "line", x1: x, y1: LIST_UPD.h - yTab, x2: x, y2: LIST_UPD.h - y, w: 0.5 });
  y += 8;

  stroki(`Содержание операции: услуги оказаны в полном объёме. Дата передачи: ${dataXml(v.data)}.`, POLE_UPD.l, SHIR);
  y += 14;

  // Подписи
  const fio = fioIzNazvaniya(v.prodavec.nazvanie);
  const fioKratko = fio ? `${fio.familiya} ${fio.imya[0]}.${fio.otchestvo ? ` ${fio.otchestvo[0]}.` : ""}` : "";
  const dolzh = v.dolzhnost ?? "Индивидуальный предприниматель";
  text(`${dolzh}`, POLE_UPD.l, SZ, true);
  text("Покупатель (подпись, дата)", POLE_UPD.l + polovina + 12, SZ, true);
  y += VYS(SZ) + 16;
  ops.push({ t: "line", x1: POLE_UPD.l, y1: LIST_UPD.h - y, x2: POLE_UPD.l + 150, y2: LIST_UPD.h - y, w: 0.5 });
  text(fioKratko, POLE_UPD.l + 160, SZ);
  ops.push({ t: "line", x1: POLE_UPD.l + polovina + 12, y1: LIST_UPD.h - y, x2: POLE_UPD.l + polovina + 12 + 200, y2: LIST_UPD.h - y, w: 0.5 });
  y += VYS(SZ) + 14;
  const sluzhebnaya = "Сформирован в RemLab по оплаченному счёту. В систему электронного документооборота не передан: файл (XML по формату ФНС 5.03) загружает оператор ЭДО.";
  stroki(sluzhebnaya, POLE_UPD.l, SHIR, 7.5);
  return ops;
}
