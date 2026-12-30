// «УПД к счёту» в «Админ → Счета → Оплачены» (Z139, макет z139/maket-3): проверка реквизитов, сборка файла ФНС 5.03 (XML) и PDF, журнал выгрузок.
// Только оплаченный счёт. Продавец — из `lib/partner/schet/nastrojki.json` (тот же ИП, что в счёте); покупатель — как в счёте (название, ИНН, КПП из снимка счёта)
// плюс ОГРН и адрес из «Компании» партнёра. Мы ничего не отправляем в ЭДО: файл скачивает администратор, скачивание пишется в журнал и в `admin_audit_log`.

import { sql, type SQL } from "drizzle-orm";
import { db } from "@/lib/db";
import { rows } from "@/lib/trial/sql";
import { uslugaName } from "@/lib/lk/limit-view";
import { nastrojkiScheta } from "@/lib/partner/schet/nastrojki";
import { rubli } from "@/lib/partner/schet/dannye";
import { updNeHvataet, uchastnikNeHvataet, type UpdVhod } from "@/lib/partner/upd/dannye";
import { updPdf } from "@/lib/partner/upd/pdf";
import { updXml } from "@/lib/partner/upd/xml";
import { todayMsk } from "@/lib/admin/nachisleniya";
import { auditInsert } from "@/lib/admin/audit";

type Tx = Parameters<Parameters<ReturnType<typeof db>["transaction"]>[0]>[0];
const q = async <T>(ex: Pick<Tx, "execute">, s: SQL): Promise<T[]> => (await ex.execute(s)) as unknown as T[];

export type UpdFormat = "xml" | "pdf";
export type UpdFail = { ok: false; error: "not_found" | "not_paid" | "bad_no" | "bad_date" | "bad_format" | "not_ready"; missing?: string[] };

const realDay = (d: string): boolean => {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(d)) return false;
  const t = new Date(`${d}T00:00:00Z`).getTime();
  return Number.isFinite(t) && new Date(t).toISOString().slice(0, 10) === d; // «2026-06-00» даёт Invalid Date — это «не дата», а не 500
};
/** Номер УПД: до 40 знаков, буквы, цифры и «/ _ . -» (он идёт в файл и в журнал). */
export const NO_RE = /^[0-9A-Za-zА-Яа-яЁё][0-9A-Za-zА-Яа-яЁё/_.-]{0,39}$/;

type Zagruzka = {
  topupId: number; partnerId: string; partnerName: string; nomer: string; invoiceDate: string | null; qty: number; unit: number; sum: number; paidOn: string | null;
  buyer: { name?: string; inn?: string; kpp?: string } | null;
  legal: { name: string | null; inn: string | null; kpp: string | null; ogrn: string | null; address: string | null; contractNo: string | null; contractDate: string | null };
};

async function zagruzit(ex: Pick<Tx, "execute">, invoiceId: number): Promise<Zagruzka | "net" | "ne_oplachen"> {
  if (!Number.isSafeInteger(invoiceId) || invoiceId < 1) return "net";
  const [r] = await q<{ id: string; partner_id: string; pname: string; invoice_no: string; invoice_date: string | null; qty: number; unit_rub: number; sum_rub: number; ledger: string | null; paid_on: string | null;
    buyer: Zagruzka["buyer"]; legal_name: string | null; inn: string | null; kpp: string | null; ogrn: string | null; address: string | null; contract_no: string | null; contract_date: string | null }>(ex, sql`
    select r.id, r.partner_id, p.name as pname, r.invoice_no, to_char(r.invoice_date, 'YYYY-MM-DD') as invoice_date, r.qty, r.unit_rub, r.sum_rub, r.topup_ledger_id::text as ledger,
      to_char(r.paid_on, 'YYYY-MM-DD') as paid_on, r.buyer, p.legal_name, p.inn, p.kpp, p.ogrn, p.address, p.contract_no, to_char(p.contract_date, 'YYYY-MM-DD') as contract_date
    from partner_topup_requests r join partners p on p.id = r.partner_id where r.id = ${invoiceId} and r.invoice_no is not null`);
  if (!r) return "net";
  if (r.ledger === null) return "ne_oplachen";
  return {
    topupId: Number(r.id), partnerId: r.partner_id, partnerName: r.pname, nomer: r.invoice_no, invoiceDate: r.invoice_date, qty: r.qty, unit: r.unit_rub, sum: r.sum_rub, paidOn: r.paid_on, buyer: r.buyer,
    legal: { name: r.legal_name, inn: r.inn, kpp: r.kpp, ogrn: r.ogrn, address: r.address, contractNo: r.contract_no, contractDate: r.contract_date },
  };
}

/** Данные УПД из счёта: покупатель как в счёте, ОГРН и адрес — из «Компании»; номер и дата — как задал администратор. */
export function vhodUpd(z: Zagruzka, nomer: string, data: string, vremya?: string): UpdVhod {
  const n = nastrojkiScheta().prodavec;
  const b = z.buyer ?? {};
  return {
    nomer, data, ...(vremya ? { vremya } : {}),
    prodavec: { nazvanie: n.nazvanie, inn: n.inn, kpp: n.kpp ?? null, ogrn: n.ogrn ?? null, adres: n.adres ?? null },
    pokupatel: { nazvanie: b.name || z.legal.name || z.partnerName, inn: b.inn || z.legal.inn || "", kpp: b.kpp || z.legal.kpp || null, ogrn: z.legal.ogrn, adres: z.legal.address },
    dogovor: z.legal.contractNo ? { nomer: z.legal.contractNo, data: z.legal.contractDate } : null,
    pozicii: [{ nazvanie: uslugaName(z.qty), kolvo: z.qty, ed: "шт", okei: "796", cena: z.unit }],
  };
}

export type UpdPreview = {
  ok: true; invoiceId: number; partnerId: string; partnerName: string; invoiceNo: string; qty: number; sum: number; paidOn: string | null;
  /** Предложенные номер и дата; дату можно менять от дня оплаты до сегодня. */
  nomer: string; data: string; minData: string | null; maxData: string;
  /** Строка услуги как в договоре и в файле: «… — 150 шт. × 120 ₽ = 18 000 ₽, без НДС». */
  line: string;
  /** Чего не хватает (по сторонам); пусто — можно скачивать. */
  missingSeller: string[]; missingBuyer: string[]; ready: boolean;
  history: { at: string; format: UpdFormat; nomer: string; date: string }[];
};

export async function updPreview(invoiceId: number, today = todayMsk()): Promise<UpdPreview | UpdFail> {
  const z = await zagruzit(db(), invoiceId);
  if (z === "net") return { ok: false, error: "not_found" };
  if (z === "ne_oplachen") return { ok: false, error: "not_paid" };
  const v = vhodUpd(z, z.nomer, today);
  const history = await rows<{ at: string; format: UpdFormat; upd_no: string; upd_date: string }>(sql`
    select to_char(exported_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as at, format, upd_no, to_char(upd_date, 'YYYY-MM-DD') as upd_date
    from partner_upd_exports where topup_id = ${z.topupId} order by id desc limit 20`);
  const missingSeller = uchastnikNeHvataet(v.prodavec, "продавец");
  const missingBuyer = uchastnikNeHvataet(v.pokupatel, "покупатель");
  return {
    ok: true, invoiceId: z.topupId, partnerId: z.partnerId, partnerName: z.legal.name || z.partnerName, invoiceNo: z.nomer, qty: z.qty, sum: z.sum, paidOn: z.paidOn,
    nomer: z.nomer, data: z.paidOn && z.paidOn > today ? z.paidOn : today, minData: z.paidOn, maxData: today,
    line: `${uslugaName(z.qty)} — ${z.qty} шт. × ${rubli(z.unit * 100).replace(",00", "")} ₽ = ${rubli(z.sum * 100).replace(",00", "")} ₽, без НДС`,
    missingSeller, missingBuyer, ready: missingSeller.length === 0 && missingBuyer.length === 0,
    history: history.map((h) => ({ at: h.at, format: h.format, nomer: h.upd_no, date: h.upd_date })),
  };
}

export type UpdFile = { ok: true; imya: string; tip: string; bajty: Buffer };

const hhmmss = (now: Date): string =>
  new Intl.DateTimeFormat("ru-RU", { timeZone: "Europe/Moscow", hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" }).format(now).replaceAll(":", ".");
const bezRusskih = (s: string): string => s.replace(/[^0-9A-Za-z_.-]/g, "_");

/** Собрать и отдать файл; удачная выгрузка — строка в журнале и в `admin_audit_log` (в одной транзакции со сборкой, чтобы «скачан» без записи не бывало). */
export async function updBuild(invoiceId: number, input: { nomer?: unknown; data?: unknown; format?: unknown }, actor: string, now = new Date()): Promise<UpdFile | UpdFail> {
  if (!actor) throw new Error("updBuild: нужен actor — кто сделал");
  const format = input.format;
  if (format !== "xml" && format !== "pdf") return { ok: false, error: "bad_format" };
  const today = todayMsk(now);
  return db().transaction(async (tx): Promise<UpdFile | UpdFail> => {
    const z = await zagruzit(tx, invoiceId);
    if (z === "net") return { ok: false, error: "not_found" };
    if (z === "ne_oplachen") return { ok: false, error: "not_paid" };
    const nomer = input.nomer === undefined ? z.nomer : typeof input.nomer === "string" ? input.nomer.trim() : "";
    if (!NO_RE.test(nomer)) return { ok: false, error: "bad_no" };
    const data = input.data === undefined ? today : typeof input.data === "string" ? input.data.trim() : "";
    if (!realDay(data) || data > today || (z.paidOn !== null && data < z.paidOn)) return { ok: false, error: "bad_date" };
    const v = vhodUpd(z, nomer, data, hhmmss(now));
    const net = updNeHvataet(v);
    if (net.length > 0) return { ok: false, error: "not_ready", missing: net };
    const schet = z.invoiceDate ? { nomer: z.nomer, data: z.invoiceDate } : null;
    let f: { imya: string; tip: string; bajty: Buffer };
    if (format === "xml") {
      const x = updXml(v);
      f = { imya: bezRusskih(x.imya), tip: "application/xml; charset=windows-1251", bajty: x.bajty };
    } else {
      f = { imya: `upd-${bezRusskih(nomer)}-${data}.pdf`, tip: "application/pdf", bajty: await updPdf(v, schet) };
    }
    await tx.execute(sql`insert into partner_upd_exports (topup_id, partner_id, upd_no, upd_date, format, file_name) values (${z.topupId}, ${z.partnerId}, ${nomer}, ${data}::date, ${format}, ${f.imya})`);
    await tx.execute(auditInsert("partner.upd", z.partnerId, { invoiceId: z.topupId, invoiceNo: z.nomer, updNo: nomer, updDate: data, format, file: f.imya }, actor));
    return { ok: true, ...f };
  });
}
