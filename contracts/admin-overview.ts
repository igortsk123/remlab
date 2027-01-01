// Контракт обзора Админа (Z3817, задача плана Астры №111, О8, экран M1 «Обзор», `/admin`). Сегодня `/admin` только перенаправляет на «Партнёры»;
// здесь записано, ИЗ ЧЕГО состоит обзор и в каком виде его отдаёт будущая ручка `/api/admin/overview` (задача №115). Расчёт (№112–114) и экран (№117–118) пока не написаны:
// у контракта нет потребителей, он только фиксирует форму, чтобы три следующие задачи не разошлись.
// Блоки — по макету M1 (`obzor`, `obzor-pusto`, `obzor-oshibka`) и разделу 04 плана: «что требует внимания», «итоги за 30 дней», «ожидающие счета»,
// «последние загрузки», «система». Для каждого блока записаны три вещи, которых требует приёмка №111: ИСТОЧНИК (таблицы), ЕДИНИЦА измерения и СОСТОЯНИЕ «нет данных» (текст на экране).
// Главное правило плана: «цифры обзора и списков должны совпадать» — поэтому у каждой плитки есть ссылка на список с ТЕМ ЖЕ отбором, какой использует счёт.

import { z } from "zod";

/** Окно «итогов за период». Одно на весь обзор и на «Все загрузки → 30 дней» (`PERIOD_LABEL["30d"]`). */
export const PERIOD_DAYS = 30;
/** Порог «мало осталось»: остаток пакета МЕНЬШЕ этой доли размера (письмо партнёру уходит при том же пороге: `lib/admin/package.ts`, «письмо при 15 %»). */
export const LOW_LEFT_SHARE = 0.15;

/** Единицы измерения обзора: всё, что на экране с числом, имеет ровно одну из них. */
export const overviewUnit = z.enum(["partners", "plans", "invoices", "uploads", "minutes_ago", "alarms"]);
export type OverviewUnit = z.infer<typeof overviewUnit>;

/** Подпись единицы для пустого и обычного вида (склонение делает экран; здесь — основа в родительном падеже множ. числа). */
export const UNIT_LABEL: Record<OverviewUnit, string> = {
  partners: "партнёров",
  plans: "планировок",
  invoices: "счетов",
  uploads: "загрузок",
  minutes_ago: "минут назад",
  alarms: "тревог",
};

/** Блоки обзора в порядке на экране. */
export const OVERVIEW_BLOCK_IDS = ["attention", "period", "invoices", "limited", "recent_uploads", "system"] as const;
export const overviewBlockId = z.enum(OVERVIEW_BLOCK_IDS);
export type OverviewBlockId = z.infer<typeof overviewBlockId>;

/** Куда ведёт плитка: раздел Админа и отбор, который ТОЧНО так же считает число на плитке. Сами списки этих отборов читать пока не умеют (задача №112 определяет их). */
export const ADMIN_SECTIONS = ["partners", "scheta", "uploads", "journal"] as const;
export const adminSection = z.enum(ADMIN_SECTIONS);
export type AdminSection = z.infer<typeof adminSection>;

export const overviewLink = z.object({
  section: adminSection,
  /** Параметры отбора списка (`?status=failed&period=30d`), без ПДн и без ключей. */
  query: z.record(z.string(), z.string()),
});
export type OverviewLink = z.infer<typeof overviewLink>;

/** Карточки «Требует внимания» (макет M1): у каждой свой отбор списка, число и единица. */
export const ATTENTION_KINDS = ["package_ended", "low_left", "topup_request", "upload_errors"] as const;
export const attentionKind = z.enum(ATTENTION_KINDS);
export type AttentionKind = z.infer<typeof attentionKind>;

/** Показатели «итогов за 30 дней» (макет M1, пять плиток). */
export const PERIOD_METRICS = ["plans", "tour_opened", "running", "queued", "active_partners"] as const;
export const periodMetric = z.enum(PERIOD_METRICS);
export type PeriodMetric = z.infer<typeof periodMetric>;

/** Описание блока: откуда данные, в чём считаем, что показать, когда данных нет. Проверяется тестом: у всех блоков поля заполнены. */
export type OverviewBlockSpec = {
  id: OverviewBlockId;
  /** Что это за блок словами макета. */
  title: string;
  /** Таблицы БД, из которых блок считается (план §04 «Данные и API»); не пусто. */
  sources: readonly string[];
  /** В чём измеряется главное число блока. */
  unit: OverviewUnit;
  /** Что показать, когда данных нет совсем (пустая база или пустой период). Не пусто. */
  empty: string;
  /** Что показать, когда блок не получился, а остальные обновились (макет `obzor-oshibka`). Не пусто. */
  error: string;
};

export const OVERVIEW_BLOCKS: Record<OverviewBlockId, OverviewBlockSpec> = {
  attention: {
    id: "attention",
    title: "Требует внимания",
    sources: ["partners", "partner_limit_ledger", "partner_topup_requests", "trial_jobs"],
    unit: "partners",
    empty: "Сейчас ничего не требует внимания.",
    error: "Не удалось посчитать, что требует внимания. Остальное обновлено. Повторите.",
  },
  period: {
    id: "period",
    title: "За 30 дней",
    sources: ["trial_jobs", "usage_events", "usage_daily", "partners"],
    unit: "plans",
    empty: "За 30 дней загрузок не было.",
    error: "Итоги за 30 дней не получены. Остальное обновлено. Повторите.",
  },
  invoices: {
    id: "invoices",
    title: "Ждут оплаты",
    sources: ["partner_topup_requests", "partner_sub_invoices"],
    unit: "invoices",
    empty: "Счетов, ждущих оплаты, нет.",
    error: "Счета не получены. Остальное обновлено. Повторите.",
  },
  limited: {
    id: "limited",
    title: "Ограниченные и остановленные",
    sources: ["partners", "partner_limit_ledger"],
    unit: "partners",
    empty: "Ограниченных и остановленных партнёров нет.",
    error: "Список ограниченных партнёров не получен. Остальное обновлено. Повторите.",
  },
  recent_uploads: {
    id: "recent_uploads",
    title: "Последние загрузки",
    sources: ["trial_jobs", "partners"],
    unit: "uploads",
    empty: "Загрузок пока нет.",
    error: "Загрузки не получены. Остальное обновлено. Повторите.",
  },
  system: {
    id: "system",
    title: "Система",
    sources: ["usage_events"],
    unit: "alarms",
    empty: "Тревог нет.",
    error: "Состояние системы не получено. Остальное обновлено. Повторите.",
  },
};

/** Описание карточки внимания: единица у каждой своя, ссылка — отбор списка. Карточка без данных не показывается (счёт 0 → её нет). */
export const ATTENTION_SPEC: Record<AttentionKind, { label: string; unit: OverviewUnit; source: readonly string[]; link: OverviewLink }> = {
  package_ended: { label: "Пакет закончился", unit: "partners", source: ["partners", "partner_limit_ledger"], link: { section: "partners", query: { filter: "package_ended" } } },
  low_left: { label: "Мало осталось", unit: "partners", source: ["partners", "partner_limit_ledger"], link: { section: "partners", query: { filter: "low_left" } } },
  topup_request: { label: "Заявка на пополнение", unit: "plans", source: ["partner_topup_requests"], link: { section: "partners", query: { filter: "topup_request" } } },
  upload_errors: { label: "Ошибки загрузки", unit: "uploads", source: ["trial_jobs"], link: { section: "uploads", query: { status: "failed", period: "30d" } } },
};

/** Описание плиток «За 30 дней». `test` — считается ли тестовая запись отдельно (план №113: «отдельно тестовые записи»). */
export const PERIOD_SPEC: Record<PeriodMetric, { label: string; unit: OverviewUnit; source: readonly string[] }> = {
  plans: { label: "планировок", unit: "plans", source: ["trial_jobs"] },
  tour_opened: { label: "открыли тур", unit: "plans", source: ["usage_events"] },
  running: { label: "в работе сейчас", unit: "uploads", source: ["trial_jobs"] },
  queued: { label: "в очереди", unit: "uploads", source: ["trial_jobs"] },
  active_partners: { label: "активных партнёров", unit: "partners", source: ["partners", "trial_jobs"] },
};

const count = z.number().int().nonnegative();
const iso = z.string().datetime({ offset: true });
const partnerRef = z.object({ id: z.string().min(1), name: z.string().min(1) });

/** Число + разбивка на настоящие и тестовые записи (тестовые не смешиваются с итогом). */
export const countWithTest = z.object({ value: count, test: count });
export type CountWithTest = z.infer<typeof countWithTest>;

export const attentionCard = z.object({
  kind: attentionKind,
  /** Сколько партнёров / заявок / ошибок. 0 — карточки нет в ответе. */
  count: count.min(1),
  /** Имена для подписи («Мебель-Юг, Домовой»): не больше трёх, остальное скрыто счётом. */
  partners: z.array(partnerRef).max(3),
  /** Последнее событие по карточке (для «Последняя — 2 ч назад»), если есть. */
  last_at: iso.nullable(),
  link: overviewLink,
});
export type AttentionCard = z.infer<typeof attentionCard>;

/** Статусы загрузки — те же, что в «Все загрузки» (`UploadStatus`, `lib/admin/uploads-view.ts`); совпадение держит тест. */
export const UPLOAD_STATUSES = ["queued", "running", "done", "failed", "cancelled", "expired", "revoked"] as const;

export const recentUpload = z.object({
  id: z.string().min(1),
  partner: z.string().nullable(), // null — проба без партнёра (`FREE_PROBE`)
  status: z.enum(UPLOAD_STATUSES),
  at: iso,
  is_test: z.boolean(),
});
export type RecentUpload = z.infer<typeof recentUpload>;

export const overviewAlarm = z.object({ id: z.string().min(1), text: z.string().min(1), since: iso });
export type OverviewAlarm = z.infer<typeof overviewAlarm>;

/** Состояние блока: данные есть / данных нет / блок не получился (остальные обновились — макет `obzor-oshibka`). */
export const blockState = z.enum(["ok", "empty", "error"]);

const block = <T extends z.ZodTypeAny>(data: T) =>
  z.discriminatedUnion("state", [
    z.object({ state: z.literal("ok"), data }),
    z.object({ state: z.literal("empty") }),
    z.object({ state: z.literal("error") }),
  ]);

export const adminOverview = z.object({
  /** Когда посчитано (ISO). */
  generated_at: iso,
  /** Границы окна «30 дней» — общие для всех блоков (план №113). */
  period: z.object({ from: iso, to: iso, days: z.literal(PERIOD_DAYS) }),
  /** Партнёров в базе вообще. 0 → весь обзор — экран «Партнёров пока нет» (макет `obzor-pusto`), блоки не считаются. */
  partners_total: count,
  attention: block(z.array(attentionCard).min(1)),
  period_totals: block(z.record(periodMetric, countWithTest)),
  invoices: block(z.object({ count: count.min(1), qty: count, link: overviewLink })),
  limited: block(
    z
      .object({ limited: z.array(partnerRef), stopped: z.array(partnerRef), link: overviewLink })
      .refine((d) => d.limited.length + d.stopped.length > 0, { message: "нет ни ограниченных, ни остановленных — это состояние empty" }),
  ),
  recent_uploads: block(z.array(recentUpload).min(1).max(5)),
  system: block(z.array(overviewAlarm).min(1)),
});
export type AdminOverview = z.infer<typeof adminOverview>;

export type BlockState = z.infer<typeof blockState>;

/** Блок, которого нет ни в одном из `OVERVIEW_BLOCK_IDS` → ответ расходится с описанием; ключи ответа обязаны совпадать с `OVERVIEW_BLOCK_IDS` (их сверяет тест). */
export const RESPONSE_BLOCK_KEYS: Record<OverviewBlockId, keyof AdminOverview> = {
  attention: "attention",
  period: "period_totals",
  invoices: "invoices",
  limited: "limited",
  recent_uploads: "recent_uploads",
  system: "system",
};

/** Пустой экран: партнёров нет совсем (макет `obzor-pusto`). */
export const NO_PARTNERS = { title: "Партнёров пока нет", hint: "Первый партнёр — это название, телефон и пакет планировок." } as const;
