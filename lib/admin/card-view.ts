// «Админ → карточка загрузки» (кадры 6, 6б) и «Журнал просмотров» (кадр 9): подписи и типы для экрана. Без серверного кода — файл читает и браузер.

import type { Activation, JobChannel, UploadStatus } from "@/lib/admin/uploads-view";

/** Что владелец сделал с загрузкой; в журнале (`admin_audit_log.action`) это `uploads.<действие>`. */
export type ViewAction = "open" | "key_show" | "copy_agent" | "copy_buyer" | "open_buyer" | "export";

export const VIEW_LABEL: Record<ViewAction, string> = {
  open: "Открыл карточку",
  key_show: "Показал ссылку агента",
  copy_agent: "Скопировал ссылку агента",
  copy_buyer: "Скопировал ссылку покупателя",
  open_buyer: "Открыл ссылку покупателя",
  export: "Выгрузил список в Excel",
};

/** Что браузер может сообщить сам (остальное пишет сервер по факту: открытие карточки, показ ключа, выгрузка). */
export const CLIENT_EVENTS = ["copy_agent", "copy_buyer", "open_buyer"] as const;
export type ClientEvent = (typeof CLIENT_EVENTS)[number];
export const isClientEvent = (v: unknown): v is ClientEvent => typeof v === "string" && (CLIENT_EVENTS as readonly string[]).includes(v);

export const DB_PREFIX = "uploads.";
export const dbAction = (a: ViewAction): string => DB_PREFIX + a;
export const viewAction = (db: string): ViewAction | null => {
  const a = db.startsWith(DB_PREFIX) ? db.slice(DB_PREFIX.length) : "";
  return a in VIEW_LABEL ? (a as ViewAction) : null;
};

export type AgentLink = "saved" | "not_saved" | "open" | "gone";

export type Step = { label: string; at: string; tone: "ok" | "bad" | "gray" };
export type ViewRow = { at: string; action: ViewAction };

export type CardData = {
  id: string;
  short: string;
  createdAt: string;
  partnerId: string | null;
  partnerName: string | null;
  /** Номер объявления у партнёра (`partner_ref`); у свободной пробы нет. */
  partnerRef: string | null;
  /** Z177: кто загрузил (сотрудник / «Ключ компании» / «Посетитель сайта»), каким путём, номер ключа API; null — задание до миграции 095. */
  author: string | null;
  channel: JobChannel | null;
  keyId: string | null;
  /** «Тест» — наше задание (метка админа, тестовый партнёр или номер объявления z…/test…/proba…). */
  isTest: boolean;
  /** Метка стоит сама (тестовый партнёр, номер объявления) — кнопкой её не снять. */
  testAuto: boolean;
  status: UploadStatus;
  activation: Activation;
  activatedAt: string | null;
  /** Полный адрес ссылки покупателя; у истёкшего тура — null. */
  buyerUrl: string | null;
  agentLink: AgentLink;
  /** На сервере есть секрет шифра: без него «Показать» не работает. */
  keysReadable: boolean;
  uploadIp: string | null;
  browser: string | null;
  confirmIp: string | null;
  confirmBrowser: string | null;
  confirmAt: string | null;
  /** Тур действует до и сколько дней осталось (null — срок не задан). */
  expiresAt: string | null;
  daysLeft: number | null;
  /** Адрес и браузер хранятся до (загрузка + срок журнала); null — записи нет. */
  accessUntil: string | null;
  steps: Step[];
  views: ViewRow[];
  origin: string;
};

export type JournalItem = { id: number; at: string; action: ViewAction; jobId: string | null; short: string | null; partnerName: string | null; count: number | null };
export type JournalResult = { items: JournalItem[]; total: number; page: number; pages: number };
export type JournalQuery = { q: string; action: "all" | ViewAction; page: number };
export const JOURNAL_PER_PAGE = 20;
export const DEFAULT_JOURNAL: JournalQuery = { q: "", action: "all", page: 1 };

export function parseJournal(p: URLSearchParams): JournalQuery {
  const a = p.get("action") ?? "all";
  const page = Number(p.get("page"));
  return {
    q: (p.get("q") ?? "").trim().slice(0, 40),
    action: a in VIEW_LABEL ? (a as ViewAction) : "all",
    page: Number.isInteger(page) && page >= 1 && page <= 100000 ? page : 1,
  };
}

export function journalParams(q: JournalQuery): URLSearchParams {
  const p = new URLSearchParams();
  if (q.q) p.set("q", q.q);
  if (q.action !== "all") p.set("action", q.action);
  if (q.page > 1) p.set("page", String(q.page));
  return p;
}

/** «осталось 365 дн.» / «срок вышел». */
export const daysLeftLabel = (d: number | null): string | null => (d === null ? null : d > 0 ? `осталось ${d} дн.` : "срок вышел");

export { fmtDate } from "@/lib/admin/dates";
