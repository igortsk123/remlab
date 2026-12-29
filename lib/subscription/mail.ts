// Письма по подписке: подтверждение заявки (п. 2 Приложения № 2) и счёт месяца (п. 3). Чистые функции — текст проверяет тест.

import { ruDate } from "@/lib/subscription/calendar";
import { rlCode } from "@/lib/subscription/naznachenie";
import { SUB_TERMS } from "@/lib/subscription/terms";

export const SITE = (process.env.PUBLIC_SITE_URL ?? "https://remont-lab.online").replace(/\/+$/, "");
export const subNumber = (id: number): string => `П-${String(id).padStart(4, "0")}`;
const rub = (n: number): string => `${new Intl.NumberFormat("ru-RU").format(n).replace(/\u00a0/g, " ")} ₽`;

export type ConfirmIn = {
  id: number;
  partnerName: string;
  partnerId: string;
  qty: number;
  unit: number;
  sum: number;
  day: number;
  /** Дата ближайшего (первого) счёта, ГГГГ-ММ-ДД. */
  firstInvoice: string;
  /** С какого счёта действует (для изменения); для первой заявки — null. */
  changeFrom?: string | null;
  cancel?: boolean;
};

/** Подтверждение: номер подписки, объём, цена ступени, сумма, число, первый счёт (п. 2); при изменении — дата, с которой оно действует (п. 4). */
export function confirmationMail(v: ConfirmIn): { subject: string; text: string } {
  const head = v.cancel ? `Подписка ${subNumber(v.id)} отменена` : v.changeFrom ? `Подписка ${subNumber(v.id)}: изменение принято` : `Подписка ${subNumber(v.id)} подтверждена`;
  const lines = v.cancel
    ? [`Мы приняли вашу заявку: подписка отменяется${v.changeFrom ? `, счета перестанут выставляться с ${ruDate(v.changeFrom)}` : ""}.`, "Договор это не прекращает, оплаченные пакеты сохраняются."]
    : [
        `Номер подписки: ${subNumber(v.id)}`,
        `Объём пакета в месяц: ${v.qty} шт.`,
        `Цена за одну планировку (по сетке для этого объёма): ${rub(v.unit)}`,
        `Сумма ежемесячного счёта: ${rub(v.sum)}`,
        `Число выставления: ${v.day}-е (если оно нерабочее — ближайший рабочий день)`,
        `${v.changeFrom ? `Действует со счёта от ${ruDate(v.changeFrom)}` : `Первый счёт: ${ruDate(v.firstInvoice)}`}`,
        `Код партнёра для платёжки: ${rlCode(v.partnerId)}`,
        "",
        "Подписка — удобство: неоплаченный счёт ничего не меняет, планировки по нему просто не зачисляются, а следующие счета выставляются, пока вы не отмените подписку.",
        `Изменить объём или число, остановить подписку можно в кабинете (${SITE}/lk/podpiska) или письмом: заявка не позднее чем за ${SUB_TERMS.changeBusinessDays} рабочих дней до ближайшего счёта действует с него, позже — со следующего.`,
      ];
  return { subject: `remont-lab: ${head}`, text: `Здравствуйте!\n\n${head} — «${v.partnerName}».\n\n${lines.join("\n")}\n\nremont-lab` };
}

export type InvoiceMailIn = { id: number; partnerName: string; invoiceNo: string; invoiceDate: string; qty: number; sumKop: number; advanceKop: number; purpose: string; attached?: boolean };

/** Предел PDF во вложении (решение владельца TG 367): больше — письмо без вложения, счёт только в кабинете. */
export const MAIL_PDF_MAX = 5 * 1024 * 1024;

/** Имя файла вложения: «Счёт № 17 от 11.01.2027.pdf»; знаки, недопустимые в имени файла (шаблон номера может дать «/»), — дефисом. */
export function invoiceFileName(invoiceNo: string, invoiceDate: string): string {
  return `Счёт № ${invoiceNo.replace(/[\\/:*?"<>|\u0000-\u001f]+/g, "-")} от ${ruDate(invoiceDate)}.pdf`;
}

/** Письмо со счётом месяца: номер, сумма, назначение платежа; PDF — вложением (`attached`) и всегда в кабинете. */
export function invoiceMail(v: InvoiceMailIn): { subject: string; text: string } {
  const sum = rub(v.sumKop / 100);
  return {
    subject: `remont-lab: счёт № ${v.invoiceNo} на пакет ${v.qty} шт. — ${sum}`,
    text: `Здравствуйте!\n\nСчёт по подписке ${subNumber(v.id)} для «${v.partnerName}»: № ${v.invoiceNo} от ${ruDate(v.invoiceDate)}, пакет ${v.qty} шт., к оплате ${sum}`
      + `${v.advanceKop > 0 ? ` (с зачётом аванса ${rub(v.advanceKop / 100)})` : ""}.\n\n`
      + `Назначение платежа:\n${v.purpose}\n\nСчёт в PDF — ${v.attached ? "во вложении и " : ""}в кабинете: ${SITE}/lk/podpiska\n`
      + "Планировки зачисляются после оплаты. Если счёт не нужен в этом месяце — ничего делать не надо: он ни к чему не обязывает.\n\nremont-lab",
  };
}
