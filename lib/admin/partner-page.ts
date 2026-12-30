// Страница партнёра «Админ → Партнёры → <партнёр>» (Z177-n56): вкладки в адресе `?tab=`, скрытие телефона на странице,
// числа шапки, «Обзора» и счётчиков вкладок — из одного места (цикл 2 по приёмке a1, 29.12).

import { MONTHS, fmtDay } from "@/lib/admin/dates";

export const PARTNER_TABS = [
  { id: "obzor", label: "Обзор" },
  { id: "paket", label: "Пакет" },
  { id: "scheta", label: "Счета" },
  { id: "dogovor", label: "Договор" },
  { id: "dostup", label: "Доступ" },
  { id: "api", label: "Подключение сайта" },
  { id: "zagruzki", label: "Загрузки" },
  { id: "zhurnal", label: "Журнал" },
] as const;

export type PartnerTab = (typeof PARTNER_TABS)[number]["id"];

/** `?tab=` → вкладка; пусто или незнакомое — «Обзор». */
export function partnerTab(v: string | null | undefined): PartnerTab {
  return PARTNER_TABS.find((t) => t.id === v)?.id ?? "obzor";
}

/** Календарный день «2026-12-29» → «29 дек 2026» (вид дат «Админа», `lib/admin/dates.ts`; без пояса — это день, не миг); не дата — как есть. */
export function ruDate(iso: string): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso);
  return m ? `${Number(m[3])} ${MONTHS[Number(m[2]) - 1]} ${m[1]}` : iso;
}

/** Миг «2026-12-20T10:00:00Z» → «20 дек» по Лондону, как все даты «Админа» (когда выдан код, загружен скан); не дата — «—». */
export function shortDay(iso: string | null | undefined): string {
  return iso && Number.isFinite(Date.parse(iso)) ? fmtDay(iso) : "—";
}

/** Телефон на странице: код страны, первая цифра номера и две последние пары, остальное — точками.
 *  Номер страны — последние 10 цифр, код страны — что до них: +7 (РФ, 11 цифр) и +44 (UK, 12 цифр) маскируются одинаково. */
export function maskPhone(phone: string): string {
  const d = phone.replace(/\D/g, "");
  if (d.length < 11 || d.length > 13) return "•••";
  const cc = d.slice(0, d.length - 10);
  const n = d.slice(-10);
  return `+${cc} ${n[0]}•• •••-${n.slice(6, 8)}-${n.slice(8, 10)}`;
}

/** 1 ключ, 2 ключа, 5 ключей. */
export function plural(n: number, one: string, few: string, many: string): string {
  const a = Math.abs(n) % 100;
  const b = a % 10;
  if (a > 10 && a < 20) return many;
  if (b === 1) return one;
  if (b >= 2 && b <= 4) return few;
  return many;
}

/** «К оплате»: шапка, «Обзор» и счётчик вкладки «Счета» считают одно — открытые счета пополнения и подписки (a1 №9).
 *  `qty` — планировок в них (счёт подписки — на месячное число подписки), `invoices` — сколько счетов. */
export function toPay(open: { qty: number }[], subOpen: number, subQty: number | null | undefined): { invoices: number; qty: number } {
  return { invoices: open.length + subOpen, qty: open.reduce((s, i) => s + i.qty, 0) + subOpen * (subQty ?? 0) };
}

/** «Доступ и сотрудники» в «Обзоре»: «3 · код у 2» — сколько действующих сотрудников и у скольких есть постоянный код. */
export function staffLine(staff: { active: boolean; hasCode: boolean }[]): string {
  const act = staff.filter((s) => s.active);
  return `${act.length} · код у ${act.filter((s) => s.hasCode).length}`;
}

/** Статус файла договора — те же слова в окне «Договор» и на вкладке. */
export const DOGOVOR_STATUS = { razbor: "Идёт разбор", predlozheno: "Ждёт вашего решения", primeneno: "Подставлено", otkloneno: "Отклонено", oshibka: "Не разобрано" } as const;

/** Подписан ли договор на скане — словами. */
export const PODPIS_TEXT = { da: "есть", net: "нет", ne_vidno: "не видно" } as const;

/** Строка «Сверка» под сканом: что совпало с карточкой, что расходится, подпись. Сверки нет (скан не разобран) — `null`. */
export function sverka(stroki: { label: string; status: "izmenit" | "sovpalo" | "net" | "oshibka" }[] | null, podpisan: keyof typeof PODPIS_TEXT | null): string | null {
  if (!stroki) return null;
  // «Номер договора» → «номер договора», но ИНН/КПП/ОГРН остаются заглавными (кадр n56е: «инн, кпп, огрн»)
  const low = (l: string) => (/^[A-ZА-ЯЁ]{2,}/.test(l) ? l : l.charAt(0).toLowerCase() + l.slice(1));
  const by = (s: string) => stroki.filter((x) => x.status === s).map((x) => low(x.label));
  const parts = [
    by("sovpalo").length ? `совпало: ${by("sovpalo").join(", ")}` : "",
    by("izmenit").length ? `расходится: ${by("izmenit").join(", ")}` : "",
    by("oshibka").length ? `ошибка: ${by("oshibka").join(", ")}` : "",
    podpisan ? `подпись: ${PODPIS_TEXT[podpisan]}` : "",
  ].filter(Boolean);
  return parts.length ? parts.join(" · ") : null;
}
