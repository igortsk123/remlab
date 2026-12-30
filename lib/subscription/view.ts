// Экран «Подписка»: чистые куски, общие для браузера и теста — тексты ошибок, список месяцев первого счёта, расчёт суммы на экране.
// Без базы: файл уходит в браузер (цена — `unitPrice` из `lib/admin/partners-view.ts`, та же лестница `pakety.json`, что у счёта).

import { MAX_SIZE, num, unitPrice } from "@/lib/admin/partners-view";
import { addMonths, invoiceDate, monthOf, ruDate, validDate } from "@/lib/subscription/calendar";
import { SUB_TERMS } from "@/lib/subscription/terms";

export const SUB_ERRORS: Record<string, string> = {
  bad_qty: `Введите число планировок в месяц: целое от 1 до ${num(MAX_SIZE)}.`,
  bad_day: `Число месяца — от ${SUB_TERMS.dayMin} до ${SUB_TERMS.dayMax}.`,
  bad_month: "Выберите месяц первого счёта.",
  bad_email: "Проверьте адрес электронной почты для счетов.",
  bad_edo: "Оператор и идентификатор ЭДО — не длиннее 60 знаков, без служебных символов.",
  first_in_past: "Первый счёт получился бы в прошлом — выберите следующий месяц.",
  exists: "Подписка уже оформлена — измените её ниже.",
  buyer_required: "Укажите организацию и ИНН для счёта.",
  bad_name: "Введите название организации или ИП (от 2 знаков).",
  bad_inn: "Проверьте ИНН: 10 цифр у организации, 12 у ИП.",
  bad_kpp: "КПП — 9 цифр, и только у организации.",
  bad_contract: "Номер договора — до 40 знаков, дата — «ГГГГ-ММ-ДД».",
  no_contract: "Нет договора — обратитесь к менеджеру: подписка оформляется по договору.",
  nothing: "Ничего не изменено.",
  not_active: "Подписка уже отменена.",
  not_found: "Подписка не найдена.",
  rate: "Слишком много запросов подряд. Подождите несколько минут.",
  unauthorized: "Вы вышли из кабинета — войдите снова.",
  server: "Не получилось. Попробуйте ещё раз.",
};

/** Расчёт на экране — тот же, что на сервере: цена по ступени объёма пакета, сумма счёта. */
/** Z173 п.3: почему «Оформить подписку» / «Сохранить изменения» не нажимается — те же три условия, что отключают кнопку. null — всё заполнено. */
export function chegoNeHvataet(v: { qtyOk: boolean; dayOk: boolean; firstOk: boolean; mode: "new" | "edit" }): string | null {
  const net = [
    !v.qtyOk && "сколько планировок в месяц",
    !v.dayOk && "число месяца для счёта",
    v.mode === "new" && !v.firstOk && "месяц первого счёта",
  ].filter((x): x is string => !!x);
  return net.length ? `Чтобы ${v.mode === "new" ? "оформить" : "сохранить"}, заполните: ${net.join(", ")}.` : null;
}

export const subQuote = (qty: number): { unit: number; sum: number } => {
  const unit = unitPrice(qty);
  return { unit, sum: qty * unit };
};

/** Месяцы для «Первый счёт»: ближайшие 6, у которых счёт с этим числом ещё впереди (не раньше сегодня). Подпись — когда придёт счёт. */
const DEN_MESYACA = new Intl.DateTimeFormat("ru-RU", { day: "numeric", month: "long", timeZone: "UTC" });
const denMesyaca = (d: string): string => DEN_MESYACA.format(new Date(`${d}T00:00:00Z`));

/**
 * Подпись про перенос счёта (Z177-n49, владелец «ок» 10:20): выбранное число месяца `month` (ГГГГ-ММ или ГГГГ-ММ-ДД) нерабочее —
 * «5 января — нерабочий день, счёт выставим 11 января (первый рабочий день)». Число рабочее — null (строки нет).
 * День счёта — та же `invoiceDate` из `lib/subscription/calendar.ts`, что выставляет счёт; второй копии календаря нет.
 */
export function shiftNote(month: string, day: number): string | null {
  if (!/^\d{4}-\d{2}/.test(month) || !Number.isInteger(day) || day < SUB_TERMS.dayMin || day > SUB_TERMS.dayMax) return null;
  const want = `${month.slice(0, 7)}-${String(day).padStart(2, "0")}`;
  if (!validDate(want)) return null;
  const real = invoiceDate(`${month.slice(0, 7)}-01`, day);
  return real === want ? null : `${denMesyaca(want)} — нерабочий день, счёт выставим ${denMesyaca(real)} (первый рабочий день)`;
}

export function firstMonthOptions(today: string, day: number): { value: string; label: string }[] {
  const out: { value: string; label: string }[] = [];
  for (let i = 0, m = monthOf(today); out.length < 6 && i < 8; i++, m = addMonths(m, 1)) {
    const d = invoiceDate(m, day);
    if (d >= today) out.push({ value: m.slice(0, 7), label: `${new Intl.DateTimeFormat("ru-RU", { month: "long", year: "numeric", timeZone: "UTC" }).format(new Date(`${m}T00:00:00Z`))} — счёт ${ruDate(d)}` });
  }
  return out;
}
