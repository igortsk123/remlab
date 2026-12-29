// Настройки пробы (план agent-trial-01, T-A): всё — env с безопасными значениями по умолчанию (поправки Codex 09.11).

import path from "node:path";

const envInt = (v: string | undefined, dflt: number, max: number): number => {
  const n = Number(v);
  return Number.isInteger(n) && n > 0 ? Math.min(n, max) : dflt;
};

/** Папка файлов пробы: прод — том `remlab-trial` в `/app/data/trial`; локально — `.data/trial`. */
export function trialDir(env = process.env): string {
  return env.TRIAL_DIR || path.join(process.cwd(), ".data", "trial");
}

export const TRIAL_FILE_MAX_BYTES = 15 * 1024 * 1024; // лимит ФАЙЛА; Caddy 16 МБ — внешний заслон на всё тело
export const TRIAL_BODY_MAX_BYTES = 16 * 1024 * 1024; // всё тело multipart (файл + поля + разметка)
export const TRIAL_LISTING_MAX = 5000;
export const TRIAL_RESULT_MAX_BYTES = 2 * 1024 * 1024;
export const TRIAL_BUNDLE_MAX_BYTES = 8 * 1024 * 1024; // данные страницы: живой /demo ≈ 1,3 МБ; Caddy 16 МБ — внешний заслон
export const TRIAL_LEASE_SEC = 60; // heartbeat раз в 10 с продлевает на 60 с
export const TRIAL_WORKER_ALIVE_SEC = 30; // воркер опрашивает раз в 2 с; 30 с тишины — «не на связи»
export const TRIAL_STALE_HOURS = 24; // незавершённое задание старше суток — failed/stale (retention)
/** Z177 (решение директора 28.12): задание ПАРТНЁРА, брошенное на экране таблицы комнат («Далее» так и не нажали), через столько часов от ЗАГРУЗКИ закрывается failed/abandoned
 *  и резерв возвращается (иначе планировка из пакета висела бы вечно: ждущее «Далее» не «зависшее», см. notWaiting в sql.ts). Анонимному /try не касается. */
export const TRIAL_ABANDON_HOURS = 72;
/** Потолок ожидания мощности (Z120 шаг 4): сколько минут задание может возвращаться с `waiting_capacity` (попытку не тратит), считая от первого
 *  возврата (`trial_jobs.waiting_since`); дольше — честный отказ `stale` и тревога директору (`repo-worker.ts:failJob`). */
export const trialWaitCapMin = (env = process.env) => envInt(env.TRIAL_WAIT_CAP_MIN, 30, 24 * 60);
/** Потолок ожидания у заданий партнёров «за сутки» (`trial_jobs.partner_speed = 'queue'`): им обещано до 24 ч (Z120, директор 24.12, ❓2),
 *  поэтому 30 мин к ним не применяем — иначе при лимите подписки (возврат через 30 мин) задание получило бы один повтор и отказ. */
export const TRIAL_WAIT_CAP_QUEUE_MIN = 24 * 60;
/** Сроки вызывальщика чтения (Z195-Э1, владелец TG 540; те же числа — `tools/floorplan/rules/vyzyvalshchik.json`, тест сверяет): online и человек ждут подписку 1 + 1 мин, потом API;
 *  queue — подписка до 23-го часа, с 23-го одна попытка по API, с 24 ч — отказ с возвратом (`lib/trial/vyzyvalshchik.ts`). */
export const TRIAL_ONLINE_API_AFTER_SEC = 120;
export const TRIAL_QUEUE_API_FROM_SEC = 23 * 3600;
export const TRIAL_QUEUE_FAIL_SEC = TRIAL_WAIT_CAP_QUEUE_MIN * 60;
/** Запасной исполнитель вне дома (Z195-Э3, cpu1, имя `rezerv-…`): берёт задание, только если ни один домашний воркер не опрашивал сервер и не держал аренду дольше этого срока
 *  (дом опрашивает раз в 2 с, аренда 60 с: 3 минуты тишины — не мигание сети, а отключение). Задание при этом уже ждёт дольше срока дома (online/человек — `TRIAL_ONLINE_API_AFTER_SEC`, queue — с 23-го часа). */
export const TRIAL_RESERVE_HOME_SILENT_SEC = 180;
export const TRIAL_TOMBSTONE_DAYS = 90; // «надгробие» (410) живёт ещё 90 дней после снятия результата

/** Суточный потолок заданий на весь сайт: 300 (владелец 10.11, TG 744: с адреса 30 в сутки — общий 30 упёрся бы раньше адресного).
 *  Наши машины (`lib/trial/own-key.ts`) его не тратят на проверке, но их задания в счёт входят. */
export const trialDailyCap = (env = process.env) => envInt(env.TRIAL_DAILY_CAP, 300, 1000);
/** Сколько заданий может ждать в очереди; больше — 503 «busy». */
export const trialQueueMax = (env = process.env) => envInt(env.TRIAL_QUEUE_MAX, 5, 100);
/** Результат — 30 дней (потом 410). */
export const trialResultDays = (env = process.env) => envInt(env.TRIAL_RESULT_RETENTION_DAYS, 30, 365);
/** Результат задания партнёра — 365 дней (владелец TG 4793; на экране «Задания» — «действует до» и «осталось N дн.»). Свой срок только у заданий
 *  с `partner_id`; людей /try (30 дней) он не трогает. `PARTNER_TOUR_DAYS` — только короче (диагностика): дольше года не живёт. */
export const partnerTourDays = (env = process.env) => envInt(env.PARTNER_TOUR_DAYS, 365, 365);
/** Исходный файл — столько же, сколько тур: 30 дней после финального статуса (владелец 10.11, TG 744: «в течение месяца человек может
 *  поправить план»; до 16.12.2026 — и в FAQ лендинга). `TRIAL_FILE_RETENTION_HOURS` — только короче (диагностика), не дольше тура. */
export const trialFileHours = (env = process.env) => {
  const tour = trialResultDays(env) * 24;
  return envInt(env.TRIAL_FILE_RETENTION_HOURS, tour, tour);
};
/** Исходник готового тура живёт, пока жив тур (уходит вместе с результатом), даже если `TRIAL_FILE_RETENTION_HOURS` задан короче или тур
 *  продлён: агент открывает свой чертёж из вкладки «План квартиры» (T-20261112-52) и перечитывает план (Р2-текст). По умолчанию ВКЛ;
 *  `TRIAL_KEEP_SOURCE_FOR_TOUR=0` — файл по своему сроку (`expires_at`). */
export const trialKeepSourceForTour = (env = process.env) => env.TRIAL_KEEP_SOURCE_FOR_TOUR !== "0";

/** «Обустроить» (план agent-trial-08, Р1): пересборок на одно задание за сутки — DEV тратит минуты машины, не деньги. */
export const trialRebuildDaily = (env = process.env) => envInt(env.TRIAL_REBUILD_DAILY, 10, 100);
/** Фото нейросети из тура (T-20261109-34): заказов на одно задание за сутки (агент и покупатель вместе) — каждое фото платное (~6 ₽).
 *  Тот же предел держит и сервис кадров (`draft_service.TRIAL_PHOTO_DAILY`) — на случай запроса мимо этой ручки. */
export const trialPhotoDaily = (env = process.env) => envInt(env.TRIAL_PHOTO_DAILY, 10, 100);
/** Сервис кадров внутри сети compose (`remlab-net`, псевдоним `draft`); заказ фото тура уходит туда с сервера, не со страницы. */
export const trialDraftUrl = (env = process.env): string => (env.TRIAL_DRAFT_URL || "http://draft:8099").replace(/\/+$/, "");
/** Квота приоритета: пересборки идут раньше новых загрузок, но не больше стольких подряд, пока загрузка ждёт. */
export const trialRebuildQuota = (env = process.env) => envInt(env.TRIAL_REBUILD_QUOTA, 2, 20);
/** Витрина `/demo` в контейнере приложения (docker-compose: `./demo:/srv/demo:ro`) — источник закреплённой страницы тура. */
export const trialDemoDir = (env = process.env): string => env.DEMO_DIR || "/srv/demo";

/** Каким путём читается планировка (T-try-etazhi-1, ADR-0498): `etazhi` — агент по подписке, путь Этажей (страница шагов «читается → проверяется»,
 *  мебели и пересборок нет); всё прочее — прежний путь. Включает директор вместе с `TRIAL_READER=etazhi` у воркера (`tools/floorplan/worker.py`):
 *  у сайта и воркера значение одно, иначе страница обещает не то, что делает воркер. */
export type TrialReader = "legacy" | "etazhi";
export const trialReader = (env = process.env): TrialReader => (env.TRIAL_READER?.trim().toLowerCase() === "etazhi" ? "etazhi" : "legacy");

/** Таблица комнат (С1) человеку: ВЫКЛ по слову владельца (30.11, TG 2333: «таблицу с размерами не показывай её человеку, сам нажимай „Далее“») — сервер
 *  при приёме таблицы от воркера сам делает «Далее» без правок (`lib/trial/komnaty-auto.ts`). `TRIAL_KOMNATY_SHOW=1` — таблица как раньше
 *  (ручной экран и `goKomnaty` остаются в коде). Значение читается при запросе; смена — перезапуск приложения. */
export const trialKomnatyShow = (env = process.env) => env.TRIAL_KOMNATY_SHOW === "1";

/** Заголовки всех ответов пробы: ключ ссылки не уходит в Referer и не оседает в кэшах. */
export const TRIAL_HEADERS = { "Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer" } as const;
