// «Итоги за 30 дней» обзора Админа (Z3904, задача плана Астры №113, О8, экран M1 «Обзор»; контракт — `contracts/admin-overview.ts`, Z3817/№111).
// Чистый расчёт без базы: читающая ручка `/api/admin/overview` (задача №115) достаёт строки из `trial_jobs` (+ `partners.mode`) и `usage_events` (`buyer.open`) и отдаёт их сюда.
// Две вещи, которых требует приёмка №113:
//  1) ОБЩИЕ ГРАНИЦЫ 30 ДНЕЙ — одно окно `[сейчас − 30 суток; сейчас]` на весь обзор, то же, что фильтр «30 дней» в «Все загрузки» (`lib/admin/uploads.ts`: `created_at >= now() - interval '30 days'`);
//  2) ТЕСТОВЫЕ ЗАПИСИ — отдельно: в `value` только настоящие, тестовые — в `test` (в итог не смешиваются). «Тестовая» — то же правило, что в списке «Все загрузки»: режим компании `test`, признак задания `is_test`
//     или номер объявления вида `z130-…`, `test-…` (`TEST_REF_RE`). Правило не переписано здесь, а взято оттуда — «цифры обзора и списков должны совпадать».

import { PERIOD_DAYS, PERIOD_METRICS, type CountWithTest, type PeriodMetric } from "@/contracts/admin-overview";
import { TEST_REF_RE, type UploadStatus } from "@/lib/admin/uploads-view";

export const DAY_MS = 86_400_000;

/** Окно периода: включительно с обеих сторон (ISO, UTC). Границы — `period` ответа обзора (`adminOverview.period`). */
export type PeriodWindow = { from: string; to: string; days: typeof PERIOD_DAYS };

/** Окно «30 дней» от момента `now`: с `now − 30 суток` по `now`. Одно на все плитки. */
export function periodWindow(now: Date): PeriodWindow {
  const t = now.getTime();
  if (!Number.isFinite(t)) throw new RangeError("periodWindow: now — не дата");
  return { from: new Date(t - PERIOD_DAYS * DAY_MS).toISOString(), to: new Date(t).toISOString(), days: PERIOD_DAYS };
}

/** Момент внутри окна (обе границы входят). Не дата — не внутри. */
export function inWindow(at: string | Date, w: PeriodWindow): boolean {
  const t = typeof at === "string" ? Date.parse(at) : at.getTime();
  return Number.isFinite(t) && t >= Date.parse(w.from) && t <= Date.parse(w.to);
}

/** Поля, по которым запись считается тестовой (те же колонки, что в SQL списка «Все загрузки»). */
export type TestFields = {
  /** `partners.mode` компании задания; у пробы без компании — null. */
  partnerMode: string | null;
  /** `trial_jobs.is_test`. */
  jobIsTest: boolean;
  /** `trial_jobs.partner_ref` — номер объявления, которым подписывают свои проверки. */
  partnerRef: string | null;
};

const TEST_REF = new RegExp(TEST_REF_RE, "i");   // Postgres `~*` — без учёта регистра
/** Тестовая ли запись: как `(coalesce(p.mode, '') = 'test' or j.is_test or coalesce(j.partner_ref, '') ~* TEST_REF_RE)` в `lib/admin/uploads.ts`. */
export const isTestRecord = (r: TestFields): boolean => r.partnerMode === "test" || r.jobIsTest === true || TEST_REF.test(r.partnerRef ?? "");

/** Строка задания (`trial_jobs`). `status` — как в базе (`queued`/`running`/…), без «снято»: так же считает `stats()` в списке загрузок. */
export type PeriodJob = TestFields & { id: string; partnerId: string | null; status: UploadStatus; createdAt: string };
/** Открытие тура покупателем (`usage_events`, событие `buyer.open`) со строкой задания, к которому оно относится. */
export type PeriodOpen = TestFields & { jobId: string; at: string };
export type PeriodFacts = { jobs: readonly PeriodJob[]; opens: readonly PeriodOpen[] };

export type PeriodTotals = Record<PeriodMetric, CountWithTest>;
/** Блок «За 30 дней» ответа: данные есть / все пять чисел нулевые (макет: «За 30 дней загрузок не было.»). Ошибку расчёта (`error`) ставит ручка, не этот файл. */
export type PeriodBlock = { state: "ok"; data: PeriodTotals } | { state: "empty" };

/**
 * Пять плиток «За 30 дней» (порядок и смысл — `PERIOD_SPEC`):
 *  • plans — задания, созданные в окне;
 *  • tour_opened — РАЗНЫЕ задания, чей тур открывали в окне (сколько раз — не считаем); задание одно, даже если открывали десять раз;
 *  • running / queued — задания в работе / в очереди СЕЙЧАС (не по окну: очередь старее 30 суток всё равно стоит в очереди);
 *  • active_partners — разные компании, у которых в окне было задание (проба без компании — не компания). Компания — «настоящая»,
 *    если в окне у неё есть хоть одно настоящее задание, и «тестовая», если были только тестовые.
 * Строки с одним и тем же `id` задания считаются один раз (соединение могло размножить строку).
 */
export function periodTotals(facts: PeriodFacts, now: Date): { window: PeriodWindow; block: PeriodBlock } {
  const window = periodWindow(now);
  const data = Object.fromEntries(PERIOD_METRICS.map((m) => [m, { value: 0, test: 0 }])) as PeriodTotals;
  const bump = (m: PeriodMetric, test: boolean) => { data[m][test ? "test" : "value"] += 1; };

  const seen = new Set<string>();
  const realPartners = new Set<string>();
  const testPartners = new Set<string>();
  for (const j of facts.jobs) {
    if (seen.has(j.id)) continue;
    seen.add(j.id);
    const test = isTestRecord(j);
    if (inWindow(j.createdAt, window)) {
      bump("plans", test);
      if (j.partnerId) (test ? testPartners : realPartners).add(j.partnerId);
    }
    if (j.status === "running") bump("running", test);
    if (j.status === "queued") bump("queued", test);
  }
  for (const p of realPartners) testPartners.delete(p);
  data.active_partners.value = realPartners.size;
  data.active_partners.test = testPartners.size;

  const opened = new Map<string, boolean>();   // задание → открывали ли его «тестовой» записью (хоть одна тестовая — тестовое)
  for (const o of facts.opens) {
    if (!inWindow(o.at, window)) continue;
    opened.set(o.jobId, (opened.get(o.jobId) ?? false) || isTestRecord(o));
  }
  for (const test of opened.values()) bump("tour_opened", test);

  const nothing = PERIOD_METRICS.every((m) => data[m].value === 0 && data[m].test === 0);
  return { window, block: nothing ? { state: "empty" } : { state: "ok", data } };
}
