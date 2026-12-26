// Данные УПД (Z139, ответ владельца 26.12: «делать, чтобы понимать, что отправлять в ЭДО»): что нужно для универсального передаточного документа
// по оплаченному счёту и как проверяем, что хватает. Продавец — ИП на УСН без НДС (реквизиты — `lib/partner/schet/nastrojki.json`), поэтому
// статус УПД 2 (только передаточный документ, без счёта-фактуры), НДС — «без НДС». В ЭДО файл не уходит: его берёт человек.

import { indeksPoAdresu, regionPoAdresu } from "./regiony";

/** Участник: организация (ИНН 10 цифр) или ИП (ИНН 12). У ИП ФИО берётся из названия («ИП Иванов Иван Иванович»). */
export type Uchastnik = { nazvanie: string; inn: string; kpp?: string | null; ogrn?: string | null; adres?: string | null };

export type PozitsiyaUpd = { nazvanie: string; kolvo: number; ed: string; okei: string; cena: number };

export type UpdVhod = {
  /** Номер УПД — номер счёта. */
  nomer: string;
  /** Дата УПД и передачи услуги (день зачисления пакета), ГГГГ-ММ-ДД. */
  data: string;
  /** Время формирования файла, ЧЧ.ММ.СС (по Москве). */
  vremya?: string;
  prodavec: Uchastnik;
  pokupatel: Uchastnik;
  /** Договор-основание, если номер известен. */
  dogovor?: { nomer: string; data?: string | null } | null;
  pozicii: PozitsiyaUpd[];
  /** Должность подписанта у продавца — «Индивидуальный предприниматель» у ИП. */
  dolzhnost?: string;
};

export type Fio = { familiya: string; imya: string; otchestvo?: string };

const TSIFRY = (s: string, n: number[]) => /^\d+$/.test(s) && n.includes(s.length);

/** ФИО предпринимателя из названия «ИП ШУБИНА ЮЛИЯ АЛЕКСАНДРОВНА» / «Индивидуальный предприниматель Иванов Иван»; не вышло — null. */
export function fioIzNazvaniya(nazvanie: string): Fio | null {
  const t = nazvanie
    .replace(/индивидуальный\s+предприниматель/i, " ")
    .replace(/(^|\s)(ИП|И\.П\.)(?=\s)/i, " ")
    .replace(/[«»"]/g, " ")
    .trim();
  const w = t.split(/\s+/).filter(Boolean);
  if (w.length < 2 || w.length > 3 || !w.every((x) => /^[А-Яа-яЁё-]+$/.test(x))) return null;
  const nazv = (x: string) => x.toLowerCase().replace(/(^|-)([а-яё])/g, (_m, a: string, b: string) => a + b.toUpperCase());
  return { familiya: nazv(w[0]!), imya: nazv(w[1]!), ...(w[2] ? { otchestvo: nazv(w[2]) } : {}) };
}

const imeetFio = (u: Uchastnik) => u.inn.length === 12 && fioIzNazvaniya(u.nazvanie) !== null;

/** Чего не хватает участнику для УПД (подписи для окна «Проверка реквизитов»); пусто — всё есть. */
export function uchastnikNeHvataet(u: Partial<Uchastnik>, kto: string): string[] {
  const out: string[] = [];
  const inn = (u.inn ?? "").trim();
  if (!(u.nazvanie ?? "").trim()) out.push(`${kto}: название`);
  if (!TSIFRY(inn, [10, 12])) out.push(`${kto}: ИНН`);
  else if (inn.length === 10 && !TSIFRY((u.kpp ?? "").trim(), [9])) out.push(`${kto}: КПП`);
  else if (inn.length === 12 && !imeetFio({ nazvanie: u.nazvanie ?? "", inn })) out.push(`${kto}: ФИО предпринимателя в названии («ИП Фамилия Имя Отчество»)`);
  const ogrn = (u.ogrn ?? "").trim();
  if (!TSIFRY(ogrn, inn.length === 12 ? [15] : [13])) out.push(`${kto}: ${inn.length === 12 ? "ОГРНИП" : "ОГРН"}`);
  const adres = (u.adres ?? "").trim();
  if (!adres) out.push(`${kto}: адрес`);
  else if (!regionPoAdresu(adres)) out.push(`${kto}: регион в адресе (например «Кемеровская область»)`);
  else if (!indeksPoAdresu(adres)) out.push(`${kto}: индекс в начале адреса (6 цифр)`);
  return out;
}

/** Все нехватки: продавец, покупатель, позиции. Пусто — файл можно собирать. */
export function updNeHvataet(v: UpdVhod): string[] {
  const out = [...uchastnikNeHvataet(v.prodavec, "продавец"), ...uchastnikNeHvataet(v.pokupatel, "покупатель")];
  if (!/^\d{4}-\d{2}-\d{2}$/.test(v.data)) out.push("дата документа");
  if (!v.nomer.trim()) out.push("номер документа");
  if (v.pozicii.length === 0) out.push("строка услуги");
  return out;
}

/** Деньги в файле ФНС: десятичное число с точкой и двумя знаками. */
export const dengiXml = (n: number): string => (Math.round(n * 100) / 100).toFixed(2);

/** Количество: до трёх знаков, без лишних нулей справа («2», «1.5»). */
export const kolvoXml = (n: number): string => String(Math.round(n * 1000) / 1000);

/** Дата для файла: ГГГГ-ММ-ДД → ДД.ММ.ГГГГ. */
export const dataXml = (iso: string): string => `${iso.slice(8, 10)}.${iso.slice(5, 7)}.${iso.slice(0, 4)}`;
