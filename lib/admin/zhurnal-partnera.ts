// Журнал одного партнёра для вкладки «Журнал» его страницы в «Админ» (Z177-n54е, страница n56; находка a1 №8: фильтр текстом по имени «ТЕСТ-Н3» цепляет «ТЕСТ-Н38»).
// `GET /api/admin/zhurnal?partner_id=<id>&vid=vse|nastrojki|prosmotry&page=` — строки `admin_audit_log` ТОЛЬКО этого партнёра, по точному id (не по имени).
// «Просмотры» — открытие/ключ/копирование/выгрузка загрузок (`uploads.*`, кроме метки «тест»); «Настройки» — всё остальное (счета, пакет, договор, коды, пределы…).

import { sql } from "drizzle-orm";
import { rows } from "@/lib/trial/sql";
import { iso } from "@/lib/admin/uploads";
import { shortId } from "@/lib/admin/uploads-view";
import { VIEW_LABEL, dbAction, viewAction, type ViewAction } from "@/lib/admin/card-view";

export const ZHURNAL_PER_PAGE = 20;
export const ZHURNAL_VID = ["vse", "nastrojki", "prosmotry"] as const;
export type ZhurnalVid = (typeof ZHURNAL_VID)[number];

export type ZhurnalStroka = {
  id: number;
  /** ISO UTC. */
  kogda: string;
  /** Кто сделал, как записано (маска телефона входа «+7 900 ***-**-67», «админ», «кабинет: сотрудник N»); `null` — старая запись без «кто». */
  kto: string | null;
  /** Код действия как в журнале (`partner.invoice`, `uploads.open`…) — для значка. */
  kod: string;
  /** Что, словами: «Просмотр», «Счёт», «Код», «Договор», «Пакет»… */
  chto: string;
  /** Просмотр это или настройка. */
  vid: "prosmotry" | "nastrojki";
  /** Подробно, коротко: «5yTOqf», «1834 · 6», «0 → 20»; `null` — сказать нечего. */
  podrobno: string | null;
  /** Номер задания ЦЕЛИКОМ у просмотра загрузки (`uploads.*`, кроме выгрузки) — для ссылки на её карточку `/admin/uploads/<номер>`;
   *  `null` — строка не про одну загрузку. Пишет `logView` (lib/admin/card.ts, `detail.job`). */
  zadanie: string | null;
};
export type ZhurnalOtvet = { partner_id: string; vid: ZhurnalVid; items: ZhurnalStroka[]; total: number; page: number; pages: number };

/** «Что» словами для каждого кода, который пишется в журнал с партнёром (тест z177-n56r сверяет с кодом записи: новый код без подписи — красный). */
export const ZHURNAL_CHTO: Record<string, string> = {
  "partner.invoice": "Счёт", "partner.paid": "Оплата", "partner.upd": "УПД", "partner.package": "Пакет", "partner.create": "Партнёр создан",
  "partner.adjust": "Начисление", "partner.stop": "Остановка", "partner.resume": "Возобновление", "partner.predely": "Пределы", "partner.phone": "Телефон",
  "partner.code": "Код", "partner.code_revoke": "Код отозван", "partner.dogovor_zagruzka": "Договор", "partner.dogovor_podstavit": "Договор",
  "partner.dogovor_otklonen": "Договор", "partner.dogovor_ubran": "Договор", "uploads.test_mark": "Метка «тест»",
  // кабинет партнёра и доступ (lib/access/events.ts, lib/lk/company.ts), тур владельцем (app/api/admin/zagruzki/[id]/tour)
  "login.success": "Вход в кабинет", "api_key.created": "Ключ API", "api_key.revoked": "Ключ API отозван",
  "perm_code.revoked": "Постоянный код отозван", "lk.staff.add": "Сотрудник добавлен", "lk.staff.change": "Сотрудник изменён",
  "lk.company": "Реквизиты", "admin.tour_open": "Тур открыт",
  // подписки (lib/subscription/repo.ts и ручки app/api/admin/podpiski): a1 приёмка q11 16:11 — коды были без подписи, в «Что» шёл сырой код
  "subscription.create": "Подписка создана", "subscription.assign": "Подписка назначена", "subscription.cancel": "Подписка отменена",
  "subscription.change": "Подписка изменена", "subscription.to_advance": "Перевод в аванс", "subscription.largest": "Крупнейший счёт",
  "subscription.refund": "Возврат по подписке", "subscription.statement": "Выписка", "subscription.statement.file": "Файл выписки",
};

const isView = (action: string): boolean => viewAction(action) !== null;
const str = (v: unknown): string | null => (typeof v === "string" && v ? v : typeof v === "number" ? String(v) : null);

/** Номер задания целиком для ссылки на карточку — только у просмотра одной загрузки (у выгрузки списка задания нет). */
export function zadanieOf(action: string, d: Record<string, unknown>): string | null {
  const va = viewAction(action);
  return va && va !== "export" ? str(d.job) : null;
}

/** Короткая подробность из `detail` по действию; секретов и телефонов целиком в `detail` нет (правило журнала). */
export function podrobnoOf(action: string, d: Record<string, unknown>): string | null {
  const va = viewAction(action);
  if (va) {
    const job = str(d.job);
    return va === "export" && d.rows !== undefined ? `${str(d.rows) ?? ""} строк` : job ? shortId(job) : null;
  }
  const join = (...p: Array<string | null>): string | null => p.filter(Boolean).join(" · ") || null;
  switch (action) {
    case "partner.invoice": return join(str(d.invoiceNo), str(d.qty));
    case "partner.paid": return join(str(d.invoiceNo), str(d.qty));
    case "partner.upd": return join(str(d.updNo), str(d.invoiceNo));
    case "partner.package": return typeof d.delta === "number" ? `${d.delta >= 0 ? "+" : ""}${d.delta}` : str(d.size);
    case "partner.adjust": return join(typeof d.qty === "number" ? `${d.qty >= 0 ? "+" : ""}${d.qty}` : null, str(d.reason));
    case "partner.stop": return str(d.reason);
    case "partner.code": case "partner.code_revoke": return d.staffId !== undefined ? `сотрудник ${str(d.staffId)}` : null;
    case "partner.dogovor_zagruzka": return str(d.file);
    case "partner.dogovor_podstavit": return "скан → поля";
    case "partner.dogovor_otklonen": case "partner.dogovor_ubran": return "скан";
    case "uploads.test_mark": return d.test === true ? "поставлена" : "снята";
    default: return null;
  }
}

/** jsonb приходит объектом или строкой — зависит от драйвера. */
function detailOf(v: Record<string, unknown> | string | null): Record<string, unknown> {
  if (typeof v === "string") {
    try {
      const o: unknown = JSON.parse(v);
      return o && typeof o === "object" ? (o as Record<string, unknown>) : {};
    } catch {
      return {};
    }
  }
  return v ?? {};
}

const norm = (vid: string | null): ZhurnalVid => ((ZHURNAL_VID as readonly string[]).includes(vid ?? "") ? (vid as ZhurnalVid) : "vse");

export function parseZhurnal(p: URLSearchParams): { partnerId: string | null; vid: ZhurnalVid; page: number } {
  const page = Number(p.get("page"));
  const id = p.get("partner_id");
  return { partnerId: id && id.length <= 64 ? id : null, vid: norm(p.get("vid")), page: Number.isInteger(page) && page >= 1 && page <= 100000 ? page : 1 };
}

/** `null` — такого партнёра нет. */
export async function zhurnalPartnera(partnerId: string, vidIn: string | null, pageIn: number): Promise<ZhurnalOtvet | null> {
  const vid = norm(vidIn);
  const [p] = await rows<{ id: string }>(sql`select id from partners where id = ${partnerId}`);
  if (!p) return null;
  const view = sql`a.action in (${sql.join((Object.keys(VIEW_LABEL) as ViewAction[]).map((k) => sql`${dbAction(k)}`), sql`, `)})`;
  const cond = vid === "prosmotry" ? sql`and ${view}` : vid === "nastrojki" ? sql`and not ${view}` : sql``;
  const from = sql`from admin_audit_log a where a.partner_id = ${partnerId} ${cond}`;
  const [{ n } = { n: 0 }] = await rows<{ n: number }>(sql`select count(*)::int as n ${from}`);
  const pages = Math.max(1, Math.ceil(n / ZHURNAL_PER_PAGE));
  const page = Math.min(Math.max(1, pageIn), pages);
  const r = await rows<{ id: string; at: string; actor: string | null; action: string; detail: Record<string, unknown> | string | null }>(
    sql`select a.id::text as id, ${iso(sql`a.at`)} as at, a.actor, a.action, a.detail ${from}
        order by a.at desc, a.id desc limit ${ZHURNAL_PER_PAGE} offset ${(page - 1) * ZHURNAL_PER_PAGE}`,
  );
  const items = r.map((x): ZhurnalStroka => {
    const v = isView(x.action);
    const va = viewAction(x.action);
    const d = detailOf(x.detail);
    return {
      id: Number(x.id), kogda: x.at, kto: x.actor, kod: x.action,
      chto: va ? (va === "export" ? "Выгрузка" : "Просмотр") : (ZHURNAL_CHTO[x.action] ?? x.action.replace(/^partner\./, "")),
      vid: v ? "prosmotry" : "nastrojki",
      podrobno: podrobnoOf(x.action, d),
      zadanie: zadanieOf(x.action, d),
    };
  });
  return { partner_id: partnerId, vid, items, total: n, page, pages };
}
