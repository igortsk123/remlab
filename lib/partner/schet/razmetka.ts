// Разметка листа счёта на оплату (Z120): образец счёта РФ как в 1С — таблица банка получателя, «Счет на оплату № … от …», поставщик,
// покупатель, основание, таблица позиций, итого и НДС, «Всего наименований …, на сумму … руб.», сумма прописью, условия, подписи.
// Только геометрия: список команд (текст, линия, рамка) по листам A4, в точках PDF (начало — левый нижний угол). Рисует `index.ts`.
// Отдельно от PDF — чтобы тест проверял содержание и что ни одна надпись не вылезает за поля, без разбора готового файла.

import { dataStr, kolvoStr, poschitat, rubli, type Schet, type Storona } from "./dannye";
import { summaPropisyu } from "./propis";

export type Op =
  | { t: "text"; s: string; x: number; y: number; size: number; bold: boolean }
  | { t: "line"; x1: number; y1: number; x2: number; y2: number; w: number }
  | { t: "rect"; x: number; y: number; w: number; h: number; lw: number };

/** Ширина надписи в точках — даёт шрифт (pdf-lib `widthOfTextAtSize`). */
export type Izmerit = (s: string, size: number, bold: boolean) => number;

export const LIST = { w: 595.28, h: 841.89 } as const; // A4
export const POLE = { l: 42, r: 42, verh: 40, niz: 40 } as const;
const SHIR = LIST.w - POLE.l - POLE.r;
const PAD = 3;
const SZ = 9; // основной кегль
const SZ_MET = 7.5; // подписи ячеек банка
const VYS = (size: number) => size * 1.22; // высота строки

/** Перенос по словам в ширину; слово длиннее строки режется по буквам. Пустая строка → [""]. */
export function perenos(s: string, shir: number, size: number, bold: boolean, izm: Izmerit): string[] {
  const out: string[] = [];
  let cur = "";
  const push = (w: string) => {
    const probe = cur ? `${cur} ${w}` : w;
    if (izm(probe, size, bold) <= shir) {
      cur = probe;
      return;
    }
    if (cur) out.push(cur);
    cur = "";
    let ost = w;
    while (izm(ost, size, bold) > shir) {
      let k = ost.length - 1;
      while (k > 1 && izm(ost.slice(0, k), size, bold) > shir) k--;
      out.push(ost.slice(0, k));
      ost = ost.slice(k);
    }
    cur = ost;
  };
  for (const w of s.split(/\s+/).filter(Boolean)) push(w);
  out.push(cur);
  return out;
}

/** «ООО «Ромашка», ИНН …, КПП …, адрес, тел.: …» — строка стороны, как в 1С. */
export function storonaStr(s: Storona): string {
  const ogrn = s.ogrn ? `${s.ogrn.length === 15 ? "ОГРНИП" : "ОГРН"} ${s.ogrn}` : null;
  return [s.nazvanie, `ИНН ${s.inn}`, s.kpp ? `КПП ${s.kpp}` : null, ogrn, s.adres ?? null, s.telefon ? `тел.: ${s.telefon}` : null].filter(Boolean).join(", ");
}

/** Счёт → команды рисования по листам. */
export function razmetka(s: Schet, izm: Izmerit): Op[][] {
  const it = poschitat(s);
  const listy: Op[][] = [[]];
  let ops = listy[0]!;
  let y = LIST.h - POLE.verh;
  const L = POLE.l;
  const R = LIST.w - POLE.r;

  const text = (str: string, x: number, yy: number, size = SZ, bold = false) => ops.push({ t: "text", s: str, x, y: yy, size, bold });
  const vpravo = (str: string, xr: number, yy: number, size = SZ, bold = false) => text(str, xr - izm(str, size, bold), yy, size, bold);
  const centr = (str: string, x1: number, x2: number, yy: number, size = SZ, bold = false) => text(str, (x1 + x2 - izm(str, size, bold)) / 2, yy, size, bold);
  const line = (x1: number, y1: number, x2: number, y2: number, w = 0.5) => ops.push({ t: "line", x1, y1, x2, y2, w });
  const rect = (x: number, yy: number, w: number, h: number, lw = 0.5) => ops.push({ t: "rect", x, y: yy, w, h, lw });
  const zagolovok = `Счет на оплату № ${s.nomer} от ${dataStr(s.data)}`;
  const novyjList = () => {
    ops = [];
    listy.push(ops);
    y = LIST.h - POLE.verh;
    text(`${zagolovok} — лист ${listy.length}`, L, y - SZ_MET, SZ_MET);
    y -= SZ_MET + 10;
  };

  // 1. Банк получателя (как в 1С): слева банк / ИНН | КПП / получатель, посередине «БИК», «Сч. №», справа значения.
  const c1 = SHIR * 0.56;
  const c2 = SHIR * 0.1;
  const xA = L + c1;
  const xB = xA + c2;
  const bankStroki = perenos(s.bank.nazvanie, c1 - 2 * PAD, SZ, false, izm);
  const polStroki = perenos(s.postavshchik.nazvanie, c1 - 2 * PAD, SZ, false, izm);
  const hA = Math.max(32, PAD + bankStroki.length * VYS(SZ) + VYS(SZ_MET) + PAD + 2);
  const hB = VYS(SZ) + 2 * PAD;
  const hC = Math.max(28, PAD + polStroki.length * VYS(SZ) + VYS(SZ_MET) + PAD + 2);
  const verh = y;
  const niz = verh - hA - hB - hC;
  rect(L, niz, SHIR, verh - niz);
  line(xA, verh, xA, niz);
  line(xB, verh, xB, niz);
  line(L, verh - hA, R, verh - hA); // под банком — через всю ширину
  line(L, verh - hA - hB, xA, verh - hA - hB); // под ИНН/КПП — только слева
  line(L + c1 / 2, verh - hA, L + c1 / 2, verh - hA - hB);
  const yBik = verh - hB; // «БИК» — одна строка сверху, ниже — корр. счёт
  line(xA, yBik, R, yBik);
  bankStroki.forEach((str, i) => text(str, L + PAD, verh - PAD - SZ - i * VYS(SZ)));
  text("Банк получателя", L + PAD, verh - hA + PAD + 1, SZ_MET);
  text("БИК", xA + PAD, verh - PAD - SZ);
  text(s.bank.bik, xB + PAD, verh - PAD - SZ);
  text("Сч. №", xA + PAD, yBik - PAD - SZ);
  text(s.bank.korSchet, xB + PAD, yBik - PAD - SZ);
  text(`ИНН ${s.postavshchik.inn}`, L + PAD, verh - hA - PAD - SZ + 1);
  text(`КПП ${s.postavshchik.kpp ?? ""}`.trim(), L + c1 / 2 + PAD, verh - hA - PAD - SZ + 1);
  text("Сч. №", xA + PAD, verh - hA - PAD - SZ + 1);
  text(s.bank.schet, xB + PAD, verh - hA - PAD - SZ + 1);
  polStroki.forEach((str, i) => text(str, L + PAD, verh - hA - hB - PAD - SZ - i * VYS(SZ)));
  text("Получатель", L + PAD, niz + PAD + 1, SZ_MET);
  y = niz - 26;

  // 2. Заголовок и жирная черта.
  for (const str of perenos(zagolovok, SHIR, 14, true, izm)) {
    text(str, L, y, 14, true);
    y -= VYS(14);
  }
  line(L, y + 6, R, y + 6, 1.6);
  y -= 10;

  // 3. Поставщик, покупатель, основание: метка слева, значение жирным.
  const met = 82;
  const storona = (metka: string[], znach: string) => {
    const zs = perenos(znach, SHIR - met, SZ, true, izm);
    const rows = Math.max(metka.length, zs.length);
    metka.forEach((m, i) => text(m, L, y - SZ - i * VYS(SZ)));
    zs.forEach((z, i) => text(z, L + met, y - SZ - i * VYS(SZ), SZ, true));
    y -= rows * VYS(SZ) + 7;
  };
  storona(["Поставщик", "(Исполнитель):"], storonaStr(s.postavshchik));
  storona(["Покупатель", "(Заказчик):"], storonaStr(s.pokupatel));
  if (s.osnovanie) storona(["Основание:"], s.osnovanie);
  y -= 4;

  // 4. Таблица позиций. Переносится на новый лист с повтором шапки.
  const kol = [
    { imya: "№", w: 24, ravn: "c" as const },
    { imya: "Товары (работы, услуги)", w: 0, ravn: "l" as const },
    { imya: "Кол-во", w: 50, ravn: "r" as const },
    { imya: "Ед.", w: 34, ravn: "c" as const },
    { imya: "Цена", w: 76, ravn: "r" as const },
    { imya: "Сумма", w: 82, ravn: "r" as const },
  ];
  kol[1]!.w = SHIR - kol.reduce((a, k) => a + k.w, 0);
  const xs: number[] = [];
  kol.reduce<number>((x, k) => (xs.push(x), x + k.w), L);
  const yacheyka = (i: number, str: string, yy: number, bold = false) => {
    const k = kol[i]!;
    const x1 = xs[i]! + PAD;
    const x2 = xs[i]! + k.w - PAD;
    if (k.ravn === "l") text(str, x1, yy, SZ, bold);
    else if (k.ravn === "r") vpravo(str, x2, yy, SZ, bold);
    else centr(str, x1, x2, yy, SZ, bold);
  };
  const hShapki = VYS(SZ) + 2 * PAD + 2;
  const shapka = () => {
    rect(L, y - hShapki, SHIR, hShapki, 1);
    kol.forEach((k, i) => {
      if (i) line(xs[i]!, y, xs[i]!, y - hShapki);
      centr(k.imya, xs[i]! + PAD, xs[i]! + k.w - PAD, y - PAD - SZ - 1, SZ, true);
    });
    y -= hShapki;
  };

  // Подвал (итоги, прописью, условия, подписи) — одним куском: считаем высоту заранее, чтобы не разрывать.
  const ndsMetka =
    it.ndsKop === null ? "Без налога (НДС)" : s.nds.vCene ? `В том числе НДС (${s.nds.stavka}%):` : `НДС (${s.nds.stavka}%):`;
  const itogStroki: [string, string][] = [
    ["Итого:", rubli(it.itogoKop)],
    [ndsMetka, it.ndsKop === null ? "-" : rubli(it.ndsKop)],
    ["Всего к оплате:", rubli(it.vsegoKop)],
  ];
  const naimen = `Всего наименований ${it.stroki.length}, на сумму ${rubli(it.vsegoKop)} руб.`;
  const propis = perenos(summaPropisyu(it.vsegoKop), SHIR, SZ, true, izm);
  const uslov = s.usloviya.flatMap((u) => perenos(u, SHIR, 8, false, izm));
  // Подписи по две в ряд, если каждая («Должность ____ Фамилия И. О.» с чертой ≥ 60) влезает в половину ширины; иначе — по одной.
  const nuzhno = (p: { dolzhnost: string; fio: string }) => izm(p.dolzhnost, SZ, true) + 6 + 60 + 6 + izm(p.fio, SZ, false);
  const vRyad = s.podpisi.length > 1 && s.podpisi.every((p) => nuzhno(p) <= SHIR / 2 - 16) ? 2 : 1;
  const podpRyadov = Math.ceil(s.podpisi.length / vRyad);
  const hPodvala = 6 + itogStroki.length * VYS(SZ) + 8 + VYS(SZ) + propis.length * VYS(SZ) + 6 + uslov.length * VYS(8) + 18 + podpRyadov * 26 + 4;

  shapka();
  const stolbNazv = kol[1]!.w - 2 * PAD;
  let nachaloTabl = y + hShapki;
  for (const r of it.stroki) {
    const nz = perenos(r.nazvanie, stolbNazv, SZ, false, izm);
    const h = nz.length * VYS(SZ) + 2 * PAD + 1;
    if (y - h < POLE.niz) {
      rect(L, y, SHIR, nachaloTabl - y, 1);
      novyjList();
      nachaloTabl = y;
      shapka();
    }
    const yt = y - PAD - SZ;
    yacheyka(0, String(r.n), yt);
    nz.forEach((str, i) => text(str, xs[1]! + PAD, yt - i * VYS(SZ)));
    yacheyka(2, kolvoStr(r.kolvo), yt);
    yacheyka(3, r.ed, yt);
    yacheyka(4, rubli(r.cenaKop), yt);
    yacheyka(5, rubli(r.summaKop), yt);
    line(L, y - h, R, y - h);
    kol.forEach((_, i) => i && line(xs[i]!, y, xs[i]!, y - h));
    y -= h;
  }
  rect(L, y, SHIR, nachaloTabl - y, 1);
  if (y - hPodvala < POLE.niz) novyjList();

  // 5. Итоги справа.
  y -= 6;
  for (const [m, v] of itogStroki) {
    vpravo(m, R - kol[5]!.w - PAD, y - SZ, SZ, true);
    vpravo(v, R - PAD, y - SZ, SZ, true);
    y -= VYS(SZ);
  }
  y -= 8;
  // 6. «Всего наименований …» и прописью.
  text(naimen, L, y - SZ);
  y -= VYS(SZ);
  for (const str of propis) {
    text(str, L, y - SZ, SZ, true);
    y -= VYS(SZ);
  }
  y -= 6;
  for (const str of uslov) {
    text(str, L, y - 8, 8);
    y -= VYS(8);
  }
  // 7. Черта и подписи: «Должность ________ Фамилия И. О.», по две или по одной в ряд (см. vRyad).
  y -= 6;
  line(L, y, R, y, 1.6);
  y -= 12;
  const kolW = SHIR / vRyad;
  s.podpisi.forEach((p, i) => {
    const x = L + (i % vRyad) * kolW;
    const yy = y - Math.floor(i / vRyad) * 26 - SZ - 4;
    const wD = izm(p.dolzhnost, SZ, true);
    const wF = izm(p.fio, SZ, false);
    const cherta = Math.max(60, Math.min(110, kolW - 16 - wD - wF - 12));
    text(p.dolzhnost, x, yy, SZ, true);
    line(x + wD + 6, yy - 2, x + wD + 6 + cherta, yy - 2);
    text(p.fio, x + wD + 12 + cherta, yy);
  });
  return listy;
}
