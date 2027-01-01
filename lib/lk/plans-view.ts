// Экран «Задания» кабинета партнёра (макет T-20261223-lk-dizajn, кадры 2–2г): подписи, фильтры, срок тура словами, «Ваш номер».
// Чистые функции без базы — файл уходит и в браузер, и на сервер (тест `tests/unit/lk-partner-plans.test.ts`).

import { CHANNEL_LABEL, type JobChannel } from "@/lib/admin/uploads-view";
import type { Perm } from "@/lib/access/roles";

export type PlanStatus = "done" | "running" | "queued" | "failed" | "cancelled" | "expired" | "revoked";
export type PlanFilter = "all" | "done" | "busy" | "failed" | "expired";

export const PER_PAGE = 20;
export const LABEL_MAX = 64;

export const STATUS_LABEL: Record<PlanStatus, string> = {
  done: "Готово",
  running: "В работе",
  queued: "В очереди",
  failed: "Ошибка",
  cancelled: "Отменено",
  expired: "Истёк срок",
  revoked: "Снято",
};

export const FILTER_LABEL: Record<PlanFilter, string> = { all: "Все", done: "Готово", busy: "В работе", failed: "Ошибка", expired: "Истёк срок" };
export const FILTERS = Object.keys(FILTER_LABEL) as PlanFilter[];

export type PlansQuery = { filter: PlanFilter; q: string; page: number };
export const DEFAULT_QUERY: PlansQuery = { filter: "all", q: "", page: 1 };

/** Адрес запроса → фильтры; незнакомое значение — по умолчанию (в базу ничего чужого не уходит). */
export function parseQuery(sp: URLSearchParams): PlansQuery {
  const f = sp.get("status") ?? "all";
  const page = Number(sp.get("page"));
  return {
    filter: (FILTERS as string[]).includes(f) ? (f as PlanFilter) : "all",
    q: (sp.get("q") ?? "").trim().slice(0, 40),
    page: Number.isInteger(page) && page >= 1 && page <= 100000 ? page : 1,
  };
}

export function toParams(q: PlansQuery): URLSearchParams {
  const sp = new URLSearchParams();
  if (q.filter !== "all") sp.set("status", q.filter);
  if (q.q) sp.set("q", q.q);
  if (q.page > 1) sp.set("page", String(q.page));
  return sp;
}

export const isFiltered = (q: PlansQuery): boolean => q.filter !== "all" || q.q !== "";

/** «Номер задания» на экране — первые 6 знаков нашего номера (как в админке «Все загрузки»); партнёр называет его нам в поддержку. */
export const shortId = (id: string): string => id.slice(0, 6);

/** Класс переноса по знакам — только когда в тексте есть слитное слово длиннее 18 знаков (`try-1-<ключ>`, имя без пробелов): обычные слова и телефоны не рвутся. */
export const wrapLong = (s: string | null | undefined): string => (/\S{19,}/.test(s ?? "") ? "[overflow-wrap:anywhere]" : "");

/** «Ваш номер»: своё слово партнёра, пусто — не задано. Один пробел-разделитель, без управляющих знаков и переносов; длиннее 64 — отказ (null). */
export function cleanLabel(v: unknown): string | null | undefined {
  if (v === null) return null;
  if (typeof v !== "string") return undefined;
  const s = v.replace(/\s+/g, " ").trim();
  if (s === "") return null;
  if (s.length > LABEL_MAX || /[\u0000-\u001f\u007f<>]/.test(s)) return undefined;
  return s;
}

/** Число + слово: 1 день, 2 дня, 5 дней, 21 день. */
export function daysWord(n: number): string {
  const a = Math.abs(n) % 100;
  const b = a % 10;
  if (a > 10 && a < 20) return "дней";
  if (b === 1) return "день";
  if (b >= 2 && b <= 4) return "дня";
  return "дней";
}

/** «осталось 28 дней» / «последний день» / «срок вышел». */
export function leftText(daysLeft: number | null): string | null {
  if (daysLeft === null) return null;
  if (daysLeft <= 0) return "срок вышел";
  if (daysLeft === 1) return "остался 1 день";
  const w = daysWord(daysLeft);
  const left = daysLeft % 10 === 1 && daysLeft % 100 !== 11 ? "остался" : "осталось";
  return `${left} ${daysLeft} ${w}`;
}

export { fmtCreated, fmtDate, fmtStamp } from "@/lib/lk/dates";

/** Поля задания от зоны А/В (c2 добавляет их в `/api/lk/plans`): пока их нет в ответе, экран живёт на прочерках и закрытых кнопках. */
export type PlanWho = {
  /** Имя сотрудника, загрузившего задание; нет — по каналу («Ключ компании», «Посетитель сайта»); до миграции 095 — null. */
  authorName?: string | null;
  channel?: JobChannel | null;
  /** Задание до агентов (миграция 095): редактор открывает только администратор компании. */
  legacy?: boolean;
  /** Агент нажал «Подтвердить планировку» (ссылка покупателя работает). */
  confirmed?: boolean;
};

export const channelText = (c: JobChannel | null | undefined): string | null => (c ? CHANNEL_LABEL[c] : null);

/** Столбец «Автор»: имя; без имени — по каналу; неизвестно (старое задание) — null (на экране прочерк). */
export function authorText(w: Pick<PlanWho, "authorName" | "channel">): string | null {
  if (w.authorName) return w.authorName;
  if (w.channel === "api") return "Ключ компании";
  if (w.channel === "try" || w.channel === "public") return "Посетитель сайта";
  return null;
}

/** Кнопки строки «Заданий» — по правам вошедшего (контракт Б § 3). `canExtend`/`canRevoke` с сервера — состояние задания (готово, не снято, компания не остановлена). */
export type RowActions = { editor: boolean; label: boolean; extend: boolean; revoke: boolean };
export function rowActions(perms: readonly Perm[], p: { status: PlanStatus; legacy?: boolean; canExtend: boolean; canRevoke: boolean }, readOnly: boolean): RowActions {
  const has = (x: Perm) => perms.includes(x);
  return {
    // «Открыть редактор»: право plans.edit (агент — только своё, список у него и так свой); старое задание — только в кабинете администратора компании
    editor: !readOnly && p.status === "done" && has("plans.edit") && (!p.legacy || has("company.manage")),
    label: !readOnly && has("plans.edit"),
    extend: p.canExtend && has("plans.extend"),
    revoke: p.canRevoke && has("plans.revoke"),
  };
}

/** Показывать ли «Загрузить планировку»: право на загрузку в кабинете, компания не остановлена. */
export const canUploadHere = (perms: readonly Perm[], readOnly: boolean): boolean => !readOnly && perms.includes("plans.create.lk");

/**
 * Красная полоса «Пакет закончился» на «Заданиях» (Z1976, находка Z545-s2): что показать и можно ли по ней что-то сделать. ЕДИНСТВЕННОЕ место правила.
 *  • `topup` — есть экран «Лимит» (право finance.view: администратор, бухгалтер) и договор есть → кнопка «Пополнить пакет» ведёт на него;
 *  • `topup-blocked` — экран «Лимит» есть, но договора нет → та же кнопка неактивна, подпись «Счёт выставим после договора» (как на самом «Лимите», Z177-n46);
 *  • `ask-admin` — экрана «Лимит» нет (агент) → без кнопки, текст «Попросите администратора компании пополнить пакет» (кнопка вела бы на редирект).
 */
export type BannerAction = "topup" | "topup-blocked" | "ask-admin";
export function bannerAction(perms: readonly Perm[], needContract: boolean): BannerAction {
  if (!perms.includes("finance.view")) return "ask-admin";
  return needContract ? "topup-blocked" : "topup";
}

/** «Автор» и «Канал» нужны тому, кто видит чужие задания (администратор, бухгалтер); у агента — только свои. */
export const showWho = (perms: readonly Perm[]): boolean => perms.includes("plans.view.all");

/** Ссылка покупателя у строки «Заданий»: ready — работает, можно копировать; waits — агент ещё не нажал «Подтвердить планировку»; none — задания нет в готовом виде.
 *  Правило ворот тура (`lib/trial/buyer-gate.ts:tourAccess`): без входа по коду (`tryLogin` выключен), у канала API, у задания без канала и у старого задания тур открыт сразу;
 *  у канала кабинета и /try (не старое) — после подтверждения. */
export type BuyerLink = "ready" | "waits" | "none";
export function buyerLink(p: { status: PlanStatus; channel: "lk" | "try" | "api" | null; legacy: boolean; confirmed: boolean }, tryLogin: boolean): BuyerLink {
  if (p.status !== "done") return "none";
  const gated = tryLogin && (p.channel === "lk" || p.channel === "try") && !p.legacy;
  return !gated || p.confirmed ? "ready" : "waits";
}

/** Куда ведёт «Открыть редактор» (зона Г). */
export const editorHref = (id: string): string => `/try/${encodeURIComponent(id)}/open`;
