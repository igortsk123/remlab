// Ограничение частоты и дневной потолок платных вызовов (план b2b-01, ADR-0256).
// Фиксированное окно: ключ + начало окна → счётчик. Правила проверяются по порядку, первое
// превышенное останавливает проверку. Сбой хранилища: платное — закрыто (лучше отказать, чем
// платить вслепую), бесплатное — открыто (лимитер не должен ронять сайт).

import { counterStore, type CounterStore } from "@/lib/ratelimit/store";
import { TRIAL_UPLOAD_LIMITS } from "@/lib/trial/upload-limits";
import ADMIN_LIMITS from "@/lib/admin/porogi.json";

export type Rule = { key: string; limit: number; windowSec: number };
export type LimitResult =
  | { ok: true }
  | { ok: false; reason: "rate" | "daily_cap" | "unavailable"; retryAfterSec: number };

const DAY = 86_400;
const envInt = (name: string, dflt: number): number => {
  const v = Number(process.env[name]);
  return Number.isFinite(v) && v > 0 ? Math.floor(v) : dflt;
};

/** Наборы правил по маршрутам. `paid` — внешние деньги (ИИ, прокси): при сбое закрыто. */
export const PRESETS = {
  parseLink: (ip: string) => ({
    paid: true,
    rules: [
      { key: `parse-link:ip:${ip}`, limit: 10, windowSec: 60 },
      { key: `parse-link:ip-day:${ip}`, limit: 60, windowSec: DAY },
      { key: "paid:parse-link", limit: envInt("PAID_DAILY_CAP_PARSE", 500), windowSec: DAY },
    ],
  }),
  generate: (ip: string) => ({
    paid: true,
    rules: [
      { key: `gen:ip:${ip}`, limit: 5, windowSec: 60 },
      { key: `gen:ip-day:${ip}`, limit: 30, windowSec: DAY },
      { key: "paid:gen", limit: envInt("PAID_DAILY_CAP_GEN", 200), windowSec: DAY },
    ],
  }),
  flatConfig: (ip: string) => ({ paid: false, rules: [{ key: `flat-config:ip:${ip}`, limit: 20, windowSec: 60 }] }),
  lead: (ip: string) => ({ paid: false, rules: [{ key: `lead:ip:${ip}`, limit: 5, windowSec: 600 }] }),
  share: (ip: string) => ({ paid: false, rules: [{ key: `share:ip:${ip}`, limit: 20, windowSec: 600 }] }), // офис за одним адресом
  // Ссылки менеджера (b2b-02): карточку и события шлёт страница покупателя, менеджерские ручки — его страница.
  sendRead: (ip: string) => ({ paid: false, rules: [{ key: `send-read:ip:${ip}`, limit: 60, windowSec: 60 }] }),
  sendEvent: (ip: string) => ({ paid: false, rules: [{ key: `send-event:ip:${ip}`, limit: 120, windowSec: 600 }] }),
  manager: (ip: string) => ({ paid: false, rules: [{ key: `manager:ip:${ip}`, limit: 120, windowSec: 600 }] }),
  // Коллекции (b2b-05): сохранение — 30 за 10 минут с адреса, чтение — как карточки.
  collectionSave: (ip: string) => ({ paid: false, rules: [{ key: `collection:ip:${ip}`, limit: 30, windowSec: 600 }] }), // офис за одним адресом
  // Отчёт застройщику (b2b-03): анонимные счётчики страниц и чтение отчёта по ключу.
  // Отметки владельца на проверочных страницах (ADR-0275): сотни карточек подряд — лимит щедрый.
  ownerReview: (ip: string) => ({ paid: false, rules: [{ key: `owner-review:ip:${ip}`, limit: 600, windowSec: 600 }] }),
  pageEvent: (ip: string) => ({ paid: false, rules: [{ key: `page-event:ip:${ip}`, limit: 120, windowSec: 600 }] }),
  partnerReport: (ip: string) => ({ paid: false, rules: [{ key: `partner-report:ip:${ip}`, limit: 60, windowSec: 600 }] }),
  // API партнёров v1 (план partner-api-01): страховка от перебора ключей с одного адреса; деньги и нагрузку держат лимит генераций и свой допуск
  partnerApi: (ip: string) => ({ paid: false, rules: [{ key: `partner-api:ip:${ip}`, limit: 600, windowSec: 600 }] }),
  // то же по ключу партнёра — на российском входе (все приходят с адреса входа, `lib/partner-api/http.ts`); аргумент — отпечаток ключа, не ключ
  partnerApiKey: (fp: string) => ({ paid: false, rules: [{ key: `partner-api:key:${fp}`, limit: 600, windowSec: 600 }] }),
  // проба связи партнёра (П5): до 15 МБ за раз — 60 проб в час на партнёра (сутки раз в 10 мин по 4 пробы — 24 в час); пробное сообщение — 10 в час
  partnerProba: (partnerId: string) => ({ paid: false, rules: [{ key: `partner-api:proba:${partnerId}`, limit: 60, windowSec: 3600 }] }),
  partnerPing: (partnerId: string) => ({ paid: false, rules: [{ key: `partner-api:ping:${partnerId}`, limit: 10, windowSec: 3600 }] }),
  // админ: все загрузки и ссылка агента (T-20261223-admin-klyuchi; договор с ЛК — 60 в минуту)
  admin: (ip: string) => ({ paid: false, rules: [{ key: `admin:ip:${ip}`, limit: ADMIN_LIMITS.listPerMin, windowSec: 60 }] }),
  // Выгрузки «Админ» в Excel/CSV (Z130 №9): тяжёлые запросы к базе — свой тесный потолок, число в `lib/admin/porogi.json`.
  adminExport: (ip: string) => ({ paid: false, rules: [{ key: `admin-export:ip:${ip}`, limit: ADMIN_LIMITS.exportPer10Min, windowSec: 600 }] }),
  // Отметка владельца в Каталоге (Z177-n59ж): правки частые, но человеческие — число в `lib/admin/porogi.json`.
  adminOtmetka: (ip: string) => ({ paid: false, rules: [{ key: `admin-otmetka:ip:${ip}`, limit: ADMIN_LIMITS.otmetkaPerMin, windowSec: 60 }] }),
  // Проба для агентов (agent-trial-01): загрузка плана — платный VLM на DEV, поэтому при сбое лимитера закрыто.
  // Суточный потолок на весь сайт (TRIAL_DAILY_CAP, 300) считается по созданным заданиям под замком в
  // `lib/trial/repo-create.ts` — счётчик здесь съедал бы потолок отказами (полная очередь, битый файл).
  // Числа — `lib/trial/upload-limits.ts` (10 в час, 30 в сутки; по ним же форма пишет «подряд» или «на сегодня»).
  // Наши машины (`lib/trial/own-key.ts`) сюда не доходят — `app/api/trial/route.ts`.
  trialUpload: (ip: string) => ({
    paid: true,
    rules: [
      { key: `trial:ip:${ip}`, ...TRIAL_UPLOAD_LIMITS.burst },
      { key: `trial:ip-day:${ip}`, ...TRIAL_UPLOAD_LIMITS.day },
    ],
  }),
  // Страница задания опрашивает статус раз в 1,5 с (40 в минуту) — запас на две вкладки.
  trialRead: (ip: string) => ({ paid: false, rules: [{ key: `trial-read:ip:${ip}`, limit: 120, windowSec: 60 }] }),
} satisfies Record<string, (ip: string) => { paid: boolean; rules: Rule[] }>;

export function windowStart(nowMs: number, windowSec: number): Date {
  const w = windowSec * 1000;
  return new Date(Math.floor(nowMs / w) * w);
}

export async function checkLimits(
  set: { paid: boolean; rules: Rule[] },
  nowMs: number = Date.now(),
  store: CounterStore = counterStore(),
): Promise<LimitResult> {
  try {
    for (const r of set.rules) {
      const start = windowStart(nowMs, r.windowSec);
      const n = await store.hit(r.key, start);
      if (n > r.limit) {
        const retryAfterSec = Math.max(1, Math.ceil((start.getTime() + r.windowSec * 1000 - nowMs) / 1000));
        return { ok: false, reason: r.key.startsWith("paid:") ? "daily_cap" : "rate", retryAfterSec };
      }
    }
    if (Math.random() < 0.01) await store.prune(new Date(nowMs - 2 * DAY * 1000));
    return { ok: true };
  } catch {
    return set.paid ? { ok: false, reason: "unavailable", retryAfterSec: 60 } : { ok: true };
  }
}
