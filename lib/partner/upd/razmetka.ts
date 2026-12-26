// Разметка PDF-вида УПД (Z139): печатная форма «Универсальный передаточный документ» по Приложению № 1 к постановлению Правительства РФ от 26.12.2011 № 1137,
// как образец владельца (TG 5798): статус в рамке, строки (1)–(8) счёт-фактурной части, таблица граф А, Б, 1–11, подписи, строки [9]–[20] передачи и приёмки, М.П.
// A4 вдоль. Пустое поле — прочерк «—» (кроме мест для подписи от руки). Состав граф сверен с открытым шаблоном `Stacss/laravel-upd` (Blade/dompdf) и образцом владельца.
// Только геометрия (список команд), рисует `pdf.ts`; отдельно — чтобы тест видел содержание и что ничто не вылезает за поля.

import { kolvoStr, rubli } from "@/lib/partner/schet/dannye";
import { perenos, type Izmerit, type Op } from "@/lib/partner/schet/razmetka";
import { fioIzNazvaniya, type Uchastnik, type UpdVhod } from "./dannye";

export const LIST_UPD = { w: 841.89, h: 595.28 } as const; // A4 вдоль
export const POLE_UPD = { l: 24, r: 24, verh: 22, niz: 22 } as const;
const L = POLE_UPD.l;
const R = LIST_UPD.w - POLE_UPD.r;
const SHIR = R - L;
const SZ = 7.5; // основной кегль
const MAL = 6; // подписи под линиями и шапка граф
const PRO = "—";
const kop = (rub: number) => Math.round(rub * 100);

const MESYACY = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря"];
/** «2026-12-26» → «26 декабря 2026 г.» */
export const dataSlovami = (d: string): string => {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(d);
  return m ? `${Number(m[3])} ${MESYACY[Number(m[2]) - 1]} ${m[1]} г.` : d;
};
const dataTochki = (d: string): string => (/^\d{4}-\d{2}-\d{2}$/.test(d) ? `${d.slice(8)}.${d.slice(5, 7)}.${d.slice(0, 4)}` : d);

const innKpp = (u: Uchastnik): string => `${u.inn}/${u.inn.length === 12 ? PRO : u.kpp || PRO}`;
const fioKratko = (nazvanie: string): string => {
  const f = fioIzNazvaniya(nazvanie);
  return f ? `${f.familiya} ${f.imya[0]}.${f.otchestvo ? ` ${f.otchestvo[0]}.` : ""}` : PRO;
};
/** «Договор № РЛ-17 от 10.12.2026»; договора нет — прочерк. Идёт и в строку (8), и в основание передачи [9]. */
export const dogovorStr = (v: UpdVhod): string => (v.dogovor?.nomer.trim() ? `Договор № ${v.dogovor.nomer.trim()}${v.dogovor.data ? ` от ${dataTochki(v.dogovor.data)}` : ""}` : PRO);

/** Колонки таблицы (сумма = ширина листа в полях): А, Б, 1, 2, 2а, 3, 4, 5, 6, 7, 8, 9, 10, 10а, 11. */
const KOL = [22, 44, 150, 34, 40, 46, 52, 72, 42, 42, 60, 70, 32, 44, 44] as const;
const NOMERA = ["А", "Б", "1", "2", "2а", "3", "4", "5", "6", "7", "8", "9", "10", "10а", "11"] as const;

/** Лист УПД: список команд. `schet` — номер и дата счёта, по которому оказана услуга (идёт в «иные сведения»). */
export function razmetkaUpd(v: UpdVhod, izm: Izmerit, schet?: { nomer: string; data: string } | null): Op[] {
  const ops: Op[] = [];
  const H = LIST_UPD.h;
  /** Все координаты — сверху вниз. */
  const text = (s: string, x: number, yTop: number, size = SZ, bold = false) => ops.push({ t: "text", s, x, y: H - yTop - size, size, bold });
  const line = (x1: number, y1: number, x2: number, y2: number, w = 0.5) => ops.push({ t: "line", x1, y1: H - y1, x2, y2: H - y2, w });
  const shirina = (s: string, size = SZ, bold = false) => izm(s, size, bold);
  const centr = (s: string, x1: number, x2: number, yTop: number, size = SZ, bold = false) => text(s, x1 + (x2 - x1 - shirina(s, size, bold)) / 2, yTop, size, bold);
  /** Значение на линии: сжимается, чтобы влезть. Линия — под значением. */
  const znachenie = (s: string, x1: number, yTop: number, x2: number, bold = false) => {
    let size = SZ;
    while (size > 5 && shirina(s, size, bold) > x2 - x1 - 4) size -= 0.5;
    text(s, x1 + 2, yTop, size, bold);
    line(x1, yTop + SZ + 2, x2, yTop + SZ + 2);
  };
  const abzac = (s: string, x: number, yTop: number, shir: number, size = SZ, bold = false): number => {
    const ls = perenos(s, shir, size, bold, izm);
    ls.forEach((l, i) => text(l, x, yTop + i * size * 1.2, size, bold));
    return ls.length * size * 1.2;
  };

  const IP = v.prodavec.inn.length === 12;
  const fioP = fioKratko(v.prodavec.nazvanie);
  let y = POLE_UPD.verh;

  // ── Шапка: слева название и статус, справа строки (1)–(8) ──────────────────────────────────────────────
  const X_LEFT = L;
  const X_VERT = 118; // толстая вертикаль
  const X_LAB = 124;
  const X_VAL = 292;
  const X_END = R - 26;
  const X_MARK = R - 22;
  const marker = (s: string, yTop: number) => text(s, X_MARK, yTop);

  const yTop0 = y;
  abzac("Универсальный передаточный документ", X_LEFT + 2, y + 4, X_VERT - X_LEFT - 8, 9, true);
  text("Статус:", X_LEFT + 2, y + 60, 8);
  ops.push({ t: "rect", x: X_LEFT + 38, y: H - (y + 70), w: 22, h: 14, lw: 0.9 });
  centr("2", X_LEFT + 38, X_LEFT + 60, y + 60, 9, true);
  abzac("1 — счёт-фактура и передаточный документ (акт)", X_LEFT + 2, y + 76, X_VERT - X_LEFT - 8, MAL);
  abzac("2 — передаточный документ (акт)", X_LEFT + 2, y + 100, X_VERT - X_LEFT - 8, MAL);

  const strokaMetki = (label: string, value: string, mark: string, bold = false, dvoinaya = false) => {
    if (dvoinaya) abzac(label, X_LAB, y, X_VAL - X_LAB - 4, SZ);
    else text(label, X_LAB, y, SZ, false);
    const yv = y + (dvoinaya ? SZ * 1.2 : 0);
    znachenie(value, X_VAL, yv, X_END, bold);
    marker(mark, yv);
    y += dvoinaya ? 24 : 12;
  };
  // (1) номер и дата, справа — ссылка на приложение
  text("Счет-фактура №", X_LAB, y);
  znachenie(v.nomer, X_VAL, y, X_VAL + 120, true);
  text("от", X_VAL + 126, y);
  znachenie(dataSlovami(v.data), X_VAL + 138, y, X_VAL + 270);
  text("(1)", X_VAL + 276, y);
  const prilozhenie = ["Приложение № 1", "к постановлению Правительства Российской Федерации", "от 26 декабря 2011 г. № 1137"];
  prilozhenie.forEach((s, i) => text(s, R - shirina(s, 6.5), yTop0 + i * 8, 6.5));
  y += 12;
  text("Исправление №", X_LAB, y);
  znachenie(PRO, X_VAL, y, X_VAL + 120);
  text("от", X_VAL + 126, y);
  znachenie(PRO, X_VAL + 138, y, X_VAL + 270);
  text("(1а)", X_VAL + 276, y);
  y += 12;
  strokaMetki("Продавец", v.prodavec.nazvanie, "(2)", true);
  strokaMetki("Адрес", v.prodavec.adres ?? PRO, "(2а)");
  strokaMetki("ИНН/КПП продавца", innKpp(v.prodavec), "(2б)");
  strokaMetki("Грузоотправитель и его адрес", "он же", "(3)");
  strokaMetki("Грузополучатель и его адрес", PRO, "(4)");
  text("К платёжно-расчётному документу", X_LAB, y);
  text("№", X_VAL, y);
  znachenie(PRO, X_VAL + 12, y, X_VAL + 140);
  text("от", X_VAL + 146, y);
  znachenie(PRO, X_VAL + 158, y, X_END);
  marker("(5)", y);
  y += 12;
  strokaMetki("Покупатель", v.pokupatel.nazvanie, "(6)", true);
  strokaMetki("Адрес", v.pokupatel.adres ?? PRO, "(6а)");
  strokaMetki("ИНН/КПП покупателя", innKpp(v.pokupatel), "(6б)");
  strokaMetki("Валюта: наименование, код", "российский рубль, 643", "(7)");
  strokaMetki("Идентификатор государственного контракта, договора (соглашения) (при наличии):", dogovorStr(v), "(8)", false, true);
  const yTabl = y + 6;
  line(X_VERT, yTop0, X_VERT, yTabl, 1.4);

  // ── Таблица ────────────────────────────────────────────────────────────────────────────────────────────
  const kolX = KOL.reduce<number[]>((a, w) => [...a, a[a.length - 1]! + w], [L]);
  const yH1 = yTabl;
  const VYS_GOL = 40;
  const yPodpis = yH1 + 24;
  const kletka = (i: number, j: number, s: string, yA: number, yB: number, size = MAL) => {
    const x1 = kolX[i]!;
    const x2 = kolX[j + 1]!;
    const ls = perenos(s, x2 - x1 - 3, size, false, izm);
    const hh = ls.length * size * 1.15;
    ls.forEach((l, k) => centr(l, x1, x2, yA + (yB - yA - hh) / 2 + k * size * 1.15, size));
  };
  const gol: [number, number, string][] = [
    [0, 0, "№ п/п"], [1, 1, "Код товара / работ, услуг"], [2, 2, "Наименование товара (описание выполненных работ, оказанных услуг), имущественного права"],
    [5, 5, "Количество (объём)"], [6, 6, "Цена (тариф) за единицу измерения"], [7, 7, "Стоимость товаров (работ, услуг), имущественных прав без налога — всего"],
    [8, 8, "В том числе сумма акциза"], [9, 9, "Налоговая ставка"], [10, 10, "Сумма налога, предъявляемая покупателю"],
    [11, 11, "Стоимость товаров (работ, услуг), имущественных прав с налогом — всего"], [14, 14, "Номер таможенной декларации"],
  ];
  for (const [i, j, s] of gol) kletka(i, j, s, yH1, yH1 + VYS_GOL);
  kletka(3, 4, "Единица измерения", yH1, yPodpis);
  kletka(12, 13, "Страна происхождения товара", yH1, yPodpis);
  kletka(3, 3, "код", yPodpis, yH1 + VYS_GOL);
  kletka(4, 4, "условное обознач.", yPodpis, yH1 + VYS_GOL, 5.5);
  kletka(12, 12, "цифровой код", yPodpis, yH1 + VYS_GOL);
  kletka(13, 13, "краткое наименование", yPodpis, yH1 + VYS_GOL);
  const yN = yH1 + VYS_GOL;
  const VYS_N = 10;
  NOMERA.forEach((n, i) => centr(n, kolX[i]!, kolX[i + 1]!, yN + 1.5, SZ));
  let yR = yN + VYS_N;
  const yacheika = (i: number, s: string, yA: number, vysota: number, vyr: "c" | "l" | "r" = "c", bold = false, size = SZ) => {
    const x1 = kolX[i]!;
    const x2 = kolX[i + 1]!;
    const ls = perenos(s, x2 - x1 - 4, size, bold, izm);
    ls.forEach((l, k) => {
      const yy = yA + (vysota - ls.length * size * 1.2) / 2 + k * size * 1.2;
      if (vyr === "r") text(l, x2 - 2 - shirina(l, size, bold), yy, size, bold);
      else if (vyr === "l") text(l, x1 + 2, yy, size, bold);
      else centr(l, x1, x2, yy, size, bold);
    });
  };
  let summaKop = 0;
  for (const [n, p] of v.pozicii.entries()) {
    const st = Math.round(p.kolvo * kop(p.cena));
    summaKop += st;
    // длинное название не растит лист: после 3 строк кегль уменьшается (до 5), чтобы всё осталось на одном листе
    let szN = SZ;
    while (szN > 5 && perenos(p.nazvanie, KOL[2] - 4, szN, false, izm).length > 3) szN -= 0.5;
    const strok = perenos(p.nazvanie, KOL[2] - 4, szN, false, izm).length;
    const vys = Math.max(14, strok * szN * 1.2 + 4);
    const cells: [string, "c" | "l" | "r"][] = [
      [String(n + 1), "c"], [PRO, "c"], [p.nazvanie, "l"], [p.okei, "c"], [p.ed, "c"], [kolvoStr(p.kolvo), "r"], [rubli(kop(p.cena)), "r"], [rubli(st), "r"],
      ["без акциза", "c"], ["без НДС", "c"], ["без НДС", "c"], [rubli(st), "r"], [PRO, "c"], [PRO, "c"], [PRO, "c"],
    ];
    cells.forEach(([s, vyr], i) => yacheika(i, s, yR, vys, vyr, false, i === 2 ? szN : SZ));
    yR += vys;
    line(L, yR, R, yR);
  }
  const VYS_ITOG = 14;
  yacheika(2, "Всего к оплате", yR, VYS_ITOG, "l", true);
  yacheika(7, rubli(summaKop), yR, VYS_ITOG, "r", true);
  yacheika(8, "X", yR, VYS_ITOG);
  yacheika(10, "без НДС", yR, VYS_ITOG, "c", true);
  yacheika(11, rubli(summaKop), yR, VYS_ITOG, "r", true);
  yR += VYS_ITOG;
  line(L, yH1, R, yH1, 0.9);
  line(L, yN, R, yN);
  line(L, yR, R, yR, 0.9);
  line(kolX[3]!, yPodpis, kolX[5]!, yPodpis);
  line(kolX[12]!, yPodpis, kolX[15]!, yPodpis);
  const vnutri = new Set([4, 13]); // границы подграф — только ниже линии групп
  kolX.forEach((x, i) => line(x, vnutri.has(i) ? yPodpis : yH1, x, yR, 0.7));
  y = yR + 6;

  // ── Подписи под таблицей ────────────────────────────────────────────────────────────────────────────────
  const yP0 = y;
  abzac("Документ составлен на 1 листах", X_LEFT + 2, y + 2, X_VERT - X_LEFT - 8, SZ);
  const podpis = (x1: number, x2: number, yTop: number, fio: string) => {
    const xp = x1;
    line(xp, yTop + SZ + 2, xp + 70, yTop + SZ + 2);
    centr("(подпись)", xp, xp + 70, yTop + SZ + 3, MAL);
    const xf = xp + 78;
    const xe = Math.min(x2, xf + 110);
    line(xf, yTop + SZ + 2, xe, yTop + SZ + 2);
    centr(fio, xf, xe, yTop, SZ);
    centr("(ф.и.о.)", xf, xe, yTop + SZ + 3, MAL);
  };
  const SER = 470;
  text("Руководитель организации", X_LAB, y + 2);
  text("или иное уполномоченное лицо", X_LAB, y + 10);
  podpis(X_LAB + 120, SER - 8, y + 2, PRO);
  text("Главный бухгалтер", SER + 6, y + 2);
  text("или иное уполномоченное лицо", SER + 6, y + 10);
  podpis(SER + 120, R, y + 2, PRO);
  y += 30;
  text("Индивидуальный предприниматель", X_LAB, y + 2);
  podpis(X_LAB + 136, SER - 8, y + 2, IP ? fioP : PRO);
  const xS = SER + 6;
  line(xS, y + SZ + 4, R, y + SZ + 4);
  centr(IP ? `ОГРНИП ${v.prodavec.ogrn ?? PRO}` : PRO, xS, R, y + 2, SZ);
  centr("(реквизиты свидетельства о государственной регистрации индивидуального предпринимателя)", xS, R, y + SZ + 5, 5.5);
  y += 24;
  line(X_VERT, yP0 - 4, X_VERT, y, 1.4);
  line(L, y, R, y, 1.4);
  y += 4;

  // ── [9], [10] ───────────────────────────────────────────────────────────────────────────────────────────
  const stroka = (zag: string, value: string, mark: string, podp: string) => {
    text(zag, L + 2, y + 2);
    const x1 = L + 2 + shirina(zag) + 8;
    znachenie(value, x1, y + 2, R - 28);
    text(mark, R - 24, y + 2);
    centr(podp, x1, R - 28, y + SZ + 4, 5.5);
    y += 19;
  };
  stroka("Основание передачи (сдачи) / получения (приёмки)", dogovorStr(v), "[9]", "(договор; доверенность и др.)");
  stroka("Данные о транспортировке и грузе", PRO, "[10]", "(транспортная накладная, поручение экспедитору, экспедиторская / складская расписка и др. / масса нетто / брутто груза, если не приведены ссылки на транспортные документы)");

  // ── [11]–[20]: слева передал, справа получил ──────────────────────────────────────────────────────────────
  const yB = y;
  const MID = L + SHIR / 2;
  const levo = { x1: L + 2, x2: MID - 8 };
  const pravo = { x1: MID + 8, x2: R - 2 };
  const trio = (kol: { x1: number; x2: number }, zag: string, yTop: number, dolzh: string, fio: string, mark: string) => {
    text(zag, kol.x1, yTop);
    const yL = yTop + 20;
    const w = kol.x2 - kol.x1 - 26;
    const a = kol.x1 + w * 0.42;
    const b = a + 8;
    const c = b + w * 0.2;
    const d = c + 8;
    if (dolzh) centr(dolzh, kol.x1, a, yL - SZ - 1, SZ);
    line(kol.x1, yL, a, yL);
    line(b, yL, c, yL);
    line(d, yL, kol.x1 + w, yL);
    if (fio) centr(fio, d, kol.x1 + w, yL - SZ - 1, SZ);
    centr("(должность)", kol.x1, a, yL + 1, MAL);
    centr("(подпись)", b, c, yL + 1, MAL);
    centr("(ф.и.о.)", d, kol.x1 + w, yL + 1, MAL);
    text(mark, kol.x2 - 24, yL - SZ - 1);
  };
  const pole = (kol: { x1: number; x2: number }, zag: string, value: string, yTop: number, mark: string, podp: string | null) => {
    const ls = perenos(zag, kol.x2 - kol.x1 - 150, SZ, false, izm);
    ls.forEach((l, i) => text(l, kol.x1, yTop + i * SZ * 1.2));
    const xv = kol.x1 + Math.max(...ls.map((l) => shirina(l))) + 6;
    const yv = yTop + (ls.length - 1) * SZ * 1.2;
    znachenie(value, xv, yv, kol.x2 - 28);
    if (podp) abzac(podp, xv, yv + SZ + 3, kol.x2 - 28 - xv, 5.5);
    text(mark, kol.x2 - 24, yv);
  };
  const sostavitel = (kol: { x1: number; x2: number }, zag: string, value: string, yTop: number, mark: string) => {
    const vys = abzac(zag, kol.x1, yTop, kol.x2 - kol.x1 - 30);
    znachenie(value, kol.x1, yTop + vys + 1, kol.x2 - 28);
    centr("(может быть указан ИНН / КПП)", kol.x1, kol.x2 - 28, yTop + vys + SZ + 4, 5.5);
    text(mark, kol.x2 - 24, yTop + vys + 1);
  };
  const dolzhP = IP ? "Индивидуальный предприниматель" : "";
  const soderzhanie = schet ? `Оплата по счёту № ${schet.nomer} от ${dataTochki(schet.data)}` : PRO;
  const sostavitelP = `${v.prodavec.nazvanie}, ИНН/КПП ${innKpp(v.prodavec)}`;
  const sostavitelV = `${v.pokupatel.nazvanie}, ИНН/КПП ${innKpp(v.pokupatel)}`;

  let yy = yB;
  trio(levo, "Товар (груз) передал / услуги, результаты работ, права сдал", yy, dolzhP, fioP, "[11]");
  trio(pravo, "Товар (груз) получил / услуги, результаты работ, права принял", yy, "", "", "[16]");
  yy += 33;
  pole(levo, "Дата отгрузки, передачи (сдачи)", dataSlovami(v.data), yy, "[12]", null);
  pole(pravo, "Дата получения (приёмки)", "", yy, "[17]", null);
  yy += 15;
  pole(levo, "Иные сведения об отгрузке, передаче", soderzhanie, yy, "[13]", "(ссылки на неотъемлемые приложения, сопутствующие документы, иные документы и т.п.)");
  pole(pravo, "Иные сведения о получении, приёмке", PRO, yy, "[18]", "(информация о наличии/отсутствии претензии; ссылки на неотъемлемые приложения, и другие данные)");
  yy += 26;
  trio(levo, "Ответственный за правильность оформления факта хозяйственной жизни", yy, dolzhP, fioP, "[14]");
  trio(pravo, "Ответственный за правильность оформления факта хозяйственной жизни", yy, "", "", "[19]");
  yy += 33;
  sostavitel(levo, "Наименование экономического субъекта — составителя документа (в т.ч. комиссионера / агента)", sostavitelP, yy, "[15]");
  sostavitel(pravo, "Наименование экономического субъекта — составителя документа", sostavitelV, yy, "[20]");
  yy += 30;
  text("М.П.", L + 40, yy);
  text("М.П.", MID + 40, yy);
  line(MID, yB - 2, MID, yy + 12, 1.4);
  text("Сформирован в RemLab по оплаченному счёту. В систему электронного документооборота не передан: файл (XML по формату ФНС 5.03) загружает оператор ЭДО.", L, LIST_UPD.h - POLE_UPD.niz - 6, 5.5);
  return ops;
}
