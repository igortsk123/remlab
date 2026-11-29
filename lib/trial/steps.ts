// Что показывает страница задания `/try/<id>` (план agent-trial-01, T-C): шаги по образцу блока «waiting» лендинга
// (макет v3-en-final, TG 420), таймер работы системы (без времени, пока человек правит таблицу комнат — владелец 29.11,
// TG 2361), очередь и тексты ошибок по закрытому списку `contracts/trial.ts:trialErrorCode`. Тексты — на русском и
// английском (план agent-trial-08, П). Чистые функции — проверяют `tests/unit/trial-steps.test.ts`, `trial-taimer.test.ts`.

import type { TrialErrorCode, TrialJobView, TrialStage } from "@/contracts/trial";
import { ruPlural, type TrialLang } from "@/lib/trial/i18n";
import { TRIAL_UPLOAD_LIMITS } from "@/lib/trial/upload-limits";

/** `hold` — ход человека (таблица комнат): не крутится и время не идёт. */
export type StepState = "done" | "run" | "hold" | "next";
export type Step = { key: string; title: string; state: StepState; atSec: number | null; sub?: string };
/** Задание как видит страница: у вида С1 есть таблица комнат (`komnaty`); у вида без неё поле просто нет. */
export type JobLike = TrialJobView & { komnaty?: { state: "wait" | "go"; shownAt?: string | null; goAt?: string | null } | null };
/** Ход расстановки мебели после «Подтвердить» («N из M» — ручка пересборки `…/rebuild/heartbeat` / `rebuild-status`: `done`, `total`). */
export type FurnProgress = { done: number; total: number };

const ORDER: TrialStage[] = ["queued", "raster", "labels", "walls", "repair", "export", "done"];
const stageIdx = (s: TrialStage) => ORDER.indexOf(s);
const secOf = (job: Pick<TrialJobView, "createdAt">, iso: string) => Math.max(0, (Date.parse(iso) - Date.parse(job.createdAt)) / 1000);

// Шаги макета: стадии воркера сведены в три. `last` — индекс последней стадии шага в ORDER.
const STEPS: { key: string; title: Record<TrialLang, string>; last: number }[] = [
  { key: "received", title: { en: "Plan received", ru: "План получен" }, last: 0 },
  { key: "read", title: { en: "Rooms and sizes read", ru: "Комнаты и размеры прочитаны" }, last: 2 },
  { key: "build", title: { en: "3D ready", ru: "3D готово" }, last: 5 },
];

// ── Путь Этажей (`reader: etazhi`, T-try-etazhi-1; таблица комнат — С1) ──────────────────────────────────────────────────
// ОДИН список шагов: страница /try/<id>, образец на лендинге (`LandingWaiting`) и тур (`flat215-demo`) берут тексты отсюда.
// Воркер идёт в ДВА захода: до таблицы (`raster → labels`, фаза komnaty) и после «Далее» человека (`raster → labels → walls → export → done`,
// фаза build; в `stages` стадии поэтому встречаются дважды). После «Далее»: `labels` — агент строит план, `walls` — ответ проверяют
// (сторож, наложение), `export` — собирается 3D (мебели нет). Улучшения листа в стадиях нет — шага «Лист улучшается» пока нет.
export type EtazhiKey = "received" | "read" | "table" | "build" | "check" | "furnish" | "ready";
export const ETAZHI_TITLES: Record<EtazhiKey, Record<TrialLang, string>> = {
  received: { en: "Plan received", ru: "План получен" },
  read: { en: "Reading the sheet", ru: "Лист читается" },
  table: { en: "Room sizes: your turn", ru: "Таблица размеров — ваша очередь" },
  build: { en: "Building the 3D plan", ru: "3D-план строится" },
  check: { en: "Checking the result", ru: "Ответ проверяется" },
  furnish: { en: "Placing furniture", ru: "Расставляем мебель" },   // после «Подтвердить»; с числом — `furnishTitle`
  ready: { en: "Ready", ru: "Готово" },
};
const TABLE_HOLD: Record<TrialLang, string> = { en: "timer paused", ru: "время не идёт" };
export const etazhiTitle = (key: EtazhiKey, lang: TrialLang): string => ETAZHI_TITLES[key][lang];
/** Ход мебели годится для показа: есть число комнат (`total` > 0). Нет данных (null/0) — шага нет. */
const furnOk = (f: FurnProgress | null | undefined): f is FurnProgress => !!f && Number.isFinite(f.total) && f.total > 0 && Number.isFinite(f.done);
/** «Расставляем мебель · N из M» / «Placing furniture · N of M»; `done` — в пределах 0…M. */
export function furnishTitle(lang: TrialLang, f: FurnProgress): string {
  const total = Math.max(0, Math.floor(f.total)), done = Math.min(total, Math.max(0, Math.floor(f.done)));
  return `${etazhiTitle("furnish", lang)} · ${done} ${lang === "ru" ? "из" : "of"} ${total}`;
}
const isEtazhi = (job: Pick<TrialJobView, "reader">) => job.reader === "etazhi";

// ── Время работы системы ───────────────────────────────────────────────────────────────────────────────────────────────
/** Пауза «человек у таблицы», секунды от загрузки: с показа таблицы (`from`) до «Далее» (`to`; null — ещё идёт). */
export type Pause = { from: number; to: number | null };

/** Номер записи `stages`, с которой после «Далее» воркер пошёл заново (стадия «назад»: raster после labels); нет — -1. */
function restartOf(job: Pick<TrialJobView, "stages">): number {
  const st = job.stages;
  for (let i = 1; i < st.length; i++) if (stageIdx(st[i]!.stage) < stageIdx(st[i - 1]!.stage)) return i;
  return -1;
}

/** Секунды от загрузки до момента `iso` вида задания; нет момента или он не читается — null. */
const exactSec = (job: Pick<TrialJobView, "createdAt">, iso: string | null | undefined): number | null => {
  const s = iso ? secOf(job, iso) : NaN;
  return Number.isFinite(s) ? s : null;
};

/** Пауза таблицы. ТОЧНО — из полей вида задания: начало `komnaty.shownAt` (таблица отдана человеку), конец `komnaty.goAt` («Далее»; пока таблица
 *  снова ждёт — не учитывается). Каждое поле, которого нет (старые задания, поля пишутся с T-try-taimer-2), заменяет запасной путь: начало —
 *  `markSec` (страница сама увидела таблицу: секунды от загрузки на том опросе), нет метки — начало последней стадии первого захода (`labels`:
 *  таблица приходит сразу за ней, занижает паузу на секунды); конец — второй `raster` в `stages` (воркер снова взял задание после «Далее»).
 *  Таблицы нет (`komnaty` пуст) — паузы нет. */
export function pauseOf(job: JobLike, markSec?: number | null): Pause | null {
  if (!job.komnaty) return null;
  const st = job.stages, i = restartOf(job), waiting = job.komnaty.state === "wait";
  const before = i >= 0 ? st[i - 1] : st[st.length - 1];
  const est = before ? secOf(job, before.at) : 0;
  const to = (waiting ? null : exactSec(job, job.komnaty.goAt)) ?? (i >= 0 && !waiting ? secOf(job, st[i]!.at) : null);
  const from = Math.min(exactSec(job, job.komnaty.shownAt) ?? (markSec != null && markSec >= 0 ? markSec : est), to ?? Infinity);
  return { from, to };
}

/** Секунда «по часам системы»: время паузы вычтено. Пока таблица у человека — время стоит на начале паузы. */
export function workAt(p: Pause | null, sec: number): number {
  if (!p || sec <= p.from) return sec;
  if (p.to === null || sec < p.to) return p.from;
  return sec - (p.to - p.from);
}

/** Таймер экрана «Готовим ваш тур»: `elapsedSec` (с загрузки, как отдаёт сервер или идёт на странице) без времени у таблицы. */
export const workSec = (job: JobLike, elapsedSec: number, markSec?: number | null): number => workAt(pauseOf(job, markSec), elapsedSec);

const labelOf = (step: { key: string; title: Record<TrialLang, string> }, lang: TrialLang) => step.title[lang];

/** Шаги для списка: готовые — с временем конца (по часам системы), текущий крутится, дальше — серые. `markSec` — см. `pauseOf`. */
export function stepsOf(job: JobLike, lang: TrialLang, markSec?: number | null, furn?: FurnProgress | null): Step[] {
  return isEtazhi(job) ? stepsEtazhi(job, lang, markSec, furn) : stepsLegacy(job, lang, markSec);
}

function stepsLegacy(job: JobLike, lang: TrialLang, markSec?: number | null): Step[] {
  const list = STEPS, pause = pauseOf(job, markSec);
  const stepOfStage = (i: number) => list.findIndex((s) => i <= s.last);
  const t0 = Date.parse(job.createdAt);
  const startedAt = new Map<TrialStage, number>();
  for (const s of job.stages) if (!startedAt.has(s.stage)) startedAt.set(s.stage, Date.parse(s.at));
  if (job.status === "done" && !startedAt.has("done") && job.finishedAt) startedAt.set("done", Date.parse(job.finishedAt));
  const stageIdxNow = ORDER.indexOf(job.stage);
  // взят воркером, а первой стадии ещё нет (stage = queued) — уже «читаем»; в очереди тот же шаг, но не крутится
  const cur = job.status === "done" ? list.length : Math.max(1, stepOfStage(Math.max(0, stageIdxNow)));
  const final = job.status === "failed" || job.status === "cancelled";
  return list.map((s, i) => {
    if (i === 0) return { key: s.key, title: labelOf(s, lang), state: "done" as const, atSec: 0 };
    const state: StepState = i < cur ? "done" : i === cur && !final && job.status !== "queued" ? "run" : "next";
    // конец шага = начало первой следующей стадии, которая была на самом деле (воркер мог стадию пропустить)
    let end: number | undefined;
    for (let k = s.last + 1; k < ORDER.length && end === undefined; k++) end = startedAt.get(ORDER[k]!);
    const atSec = state === "done" && end !== undefined ? Math.round(workAt(pause, Math.max(0, (end - t0) / 1000))) : null;
    return { key: s.key, title: labelOf(s, lang), state, atSec };
  });
}

function stepsEtazhi(job: JobLike, lang: TrialLang, markSec?: number | null, furn?: FurnProgress | null): Step[] {
  const pause = pauseOf(job, markSec), km = job.komnaty?.state ?? null, i2 = restartOf(job);
  const done = job.status === "done", final = job.status === "failed" || job.status === "cancelled";
  const tableFlow = km !== null || i2 >= 0;
  const phase2 = i2 >= 0 || km === "go";
  // начала стадий второго захода (после «Далее»; без таблицы — единственного): первое вхождение с записи `from`
  const from = Math.max(0, i2);
  const startOf = (...names: TrialStage[]): number | null => {
    const s = job.stages.slice(from).find((x) => names.includes(x.stage));
    return s ? secOf(job, s.at) : null;
  };
  const tWalls = startOf("walls", "repair"), tExport = startOf("export");
  const tDone = startOf("done") ?? (done && job.finishedAt ? secOf(job, job.finishedAt) : null);
  const first = (...t: (number | null)[]) => t.find((x) => x !== null) ?? null;
  // «только реально бывшие»: у идущего задания будущие шаги показаны серыми, у готового — только те, что были
  const seenCheck = tWalls !== null;
  const si = Math.max(0, stageIdx(job.stage));
  // таблица и «3D строится» — пока таблица возможна (первый заход) или была; чтение дошло до проверки без неё — их в списке нет
  const keys: EtazhiKey[] = ["received", "read", ...(tableFlow || (!done && si < 3) ? (["table", "build"] as const) : []), ...(seenCheck || !done ? (["check"] as const) : []),
    ...(furnOk(furn) ? (["furnish"] as const) : []), "ready"];
  const now: EtazhiKey = done ? "ready" : km === "wait" ? "table" : si >= 5 ? "ready" : si >= 3 ? "check" : phase2 ? "build" : "read";
  // мебель после «Подтвердить» (шаг есть, только пока ручка отдаёт «N из M»): идёт — крутится на ней (даже когда сам план уже `done`), готова — шаг закрыт
  const furnishing = furnOk(furn) && Math.floor(furn.done) < Math.floor(furn.total) && (done || si >= 3) && km !== "wait" && !final;
  const cur = furnishing ? keys.indexOf("furnish") : done ? keys.length : keys.indexOf(now);
  const endOf: Record<EtazhiKey, number | null> = {
    received: 0,
    read: tableFlow && pause ? pause.from : first(tWalls, tExport, tDone),
    table: null,
    build: first(tWalls, tExport, tDone),
    check: first(tExport, tDone),
    furnish: null,                                    // времени конца у мебели нет: расстановка — отдельный ход после плана
    ready: tDone,
  };
  return keys.map((key, i) => {
    const title = key === "furnish" && furnOk(furn) ? furnishTitle(lang, furn) : etazhiTitle(key, lang);
    if (key === "received") return { key, title, state: "done" as const, atSec: 0 };
    if (i < cur) {
      const e = endOf[key];
      return { key, title, state: "done" as const, atSec: e === null ? null : Math.floor(workAt(pause, e)) };   // вниз, как таймер (`elapsedSec` сервера — тоже вниз): последний шаг = таймер
    }
    if (i === cur && key === "table" && !final) return { key, title, state: "hold" as const, atSec: null, sub: TABLE_HOLD[lang] };
    // в очереди (первый заход) не крутится; «Далее» нажато, воркер ещё не взял — система уже в работе: строит
    const spin = i === cur && !final && (job.status !== "queued" || km === "go");
    return { key, title, state: (spin ? "run" : "next") as StepState, atSec: null };
  });
}

/** Доля готовности для полоски: 0…1. После «Далее» стадии идут заново — полоска не откатывается назад (не ниже того, что было у таблицы). */
export function progressOf(job: JobLike): number {
  if (job.status === "done") return 1;
  const i = ORDER.indexOf(job.stage);
  const base = Math.min(0.95, (Math.max(0, i) + (job.status === "running" ? 0.5 : 0)) / ORDER.length);
  return restartOf(job) >= 0 || job.komnaty?.state === "go" ? Math.max(0.3, base) : base;
}

/** Время шага «м:сс» (больше часа — «ч:мм:сс»). */
export function clock(sec: number): string {
  const s = Math.max(0, Math.floor(sec));
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), r = s % 60;
  const mm = h ? String(m).padStart(2, "0") : String(m);
  return `${h ? `${h}:` : ""}${mm}:${String(r).padStart(2, "0")}`;
}

/** Таймер в шапке карточки «мм:сс», как «01:42» в макете. */
export const timer = (sec: number): string => (sec >= 3600 ? clock(sec) : clock(sec).padStart(5, "0"));

/** Геометрия опубликована — пора в тур. Сейчас это `done`; промежуточная публикация (план agent-trial-08, З) даст
 *  `running` с `resultVersion > 0` — тур откроется сразу, мебель догрузится в нём. */
export const geometryReady = (job: TrialJobView): boolean =>
  job.bundleVersion > 0 && (job.status === "done" || job.status === "running");

/** Задание закрыто, а версии данных нет — тура не будет (T-20261110-07): страница говорит «не получилось», а не уводит в пустой тур. */
export const tourMissing = (job: TrialJobView): boolean => job.status === "done" && job.bundleVersion <= 0;

/** Строка под полоской: очередь, «машина занята» или как в макете. */
export function waitingNote(job: TrialJobView, lang: TrialLang): string {
  const ru = lang === "ru";
  // путь Этажей: потолок прогонов в сутки / страж недели — не «машина выключена», а «очередь занята» (T-try-etazhi-1)
  if (job.reader === "etazhi" && job.status === "queued" && job.queueBusy) {
    return ru
      ? "Очередь занята, результат позже. План сохранён и запустится сам: страницу можно закрыть и вернуться по ссылке."
      : "The queue is full, so the result will come later. Your plan is saved and will start on its own; you can close this page and come back.";
  }
  if (job.reader === "etazhi" && job.status === "running" && job.workerAlive) {
    return ru ? "Лист читает агент, это несколько минут: время каждого шага — по факту." : "An agent is reading the sheet; it takes a few minutes. Each step shows its real time.";
  }
  if (!job.workerAlive && (job.status === "queued" || job.status === "running")) {
    return ru
      ? "Наша 3D-машина сейчас занята. План сохранён и запустится сам: страницу можно закрыть и вернуться по ссылке."
      : "Our 3D machine is busy right now. Your plan is saved and will start on its own, so you can leave this page and come back to the link.";
  }
  if (job.status === "queued") {
    const n = job.queueAhead ?? 0;
    if (n > 0) return ru ? `В очереди: перед вашим ${n} ${ruPlural(n, "план", "плана", "планов")}.` : `In the queue: ${n} ${n === 1 ? "plan" : "plans"} ahead of yours.`;
    if (job.stages.length > 0) return ru ? "Повторим через несколько секунд." : "Trying again in a few seconds.";
    return ru ? "Сейчас начнём." : "Starting in a moment.";
  }
  return ru ? "Время зависит от плана" : "Times vary by floor plan";
}

const WRONG_TYPE = { en: "We can't read this type of file. Please upload a PDF, JPG, PNG or WebP.", ru: "Такой тип файла мы не читаем. Загрузите PDF, JPG, PNG или WebP." };
const TOO_LARGE = { en: "This file is too big. The limit is 15 MB.", ru: "Файл слишком большой: можно до 15 МБ." };
const DAY_LIMIT = { en: "We've reached today's limit for new tours. Please try again tomorrow.", ru: "Новые туры на сегодня закончились. Попробуйте завтра." };
const BUILD_FAIL = { en: "Something went wrong on our side while building the 3D. Please try again.", ru: "У нас что-то пошло не так при сборке 3D. Попробуйте ещё раз." };
const INTERNAL = { en: "Something went wrong on our side. Please try again.", ru: "У нас что-то пошло не так. Попробуйте ещё раз." };

const ERRORS: Record<TrialErrorCode, Record<TrialLang, string>> = {
  pdf_unreadable: {
    en: "We couldn't open this PDF. It may be password protected or damaged. Try saving it again, or upload a picture of the plan.",
    ru: "Не получилось открыть этот PDF: возможно, он защищён паролем или повреждён. Сохраните его заново или загрузите картинку плана.",
  },
  unsupported: WRONG_TYPE,
  too_large: TOO_LARGE,
  no_plan: {
    en: "We couldn't find a floor plan in this file. Please upload a plan that shows the walls and room names.",
    ru: "В этом файле не нашлось плана квартиры. Загрузите план, на котором видны стены и названия комнат.",
  },
  not_plan: {   // T-try-ne-plan: пустой итог агента / «не план» без экрана выбора — текст владельца (TG 2253)
    en: "This doesn't look like a floor plan. We couldn't find walls or room labels in the picture. Upload the plan from the listing, or a photo of a paper plan taken from above.",
    ru: "Не похоже на план квартиры. Мы не нашли на картинке стен и подписей комнат. Загрузите план из объявления или фото бумажного плана сверху.",
  },
  budget: DAY_LIMIT,
  vlm_error: {
    en: "Something went wrong on our side while reading the plan. Please try again.",
    ru: "У нас что-то пошло не так при чтении плана. Попробуйте ещё раз.",
  },
  pipeline_error: BUILD_FAIL,
  timeout: {
    en: "This plan took too long to process. Please try again, or try a clearer copy of the plan.",
    ru: "План обрабатывался слишком долго. Попробуйте ещё раз или загрузите более чёткую копию плана.",
  },
  lease_lost: BUILD_FAIL,
  stale: { en: "This plan waited too long and was not processed. Please upload it again.", ru: "План слишком долго ждал и не был обработан. Загрузите его ещё раз." },
  internal: INTERNAL,
};
export const errorText = (code: TrialErrorCode | null, lang: TrialLang): string => ERRORS[code ?? "internal"][lang];

/** Ошибки загрузки (`app/api/trial/route.ts` и лимитер) → текст для формы. */
const UPLOAD_ERRORS: Record<string, Record<TrialLang, string>> = {
  busy: { en: "We're busy right now. Please try again in a couple of minutes.", ru: "Сейчас много загрузок. Попробуйте через пару минут." },
  daily_cap: DAY_LIMIT,
  rate_limited: {
    en: "You've uploaded a lot of plans in a row. Please try again within the hour.",
    ru: "Вы загрузили много планов подряд. Попробуйте снова в течение часа.",
  },
  too_large: TOO_LARGE,
  unsupported_type: WRONG_TYPE,
  no_file: { en: "Please choose a floor plan file first.", ru: "Сначала выберите файл с планом." },
  listing_too_long: {
    en: "The room sizes text is too long. Please keep it under 5,000 characters.",
    ru: "Текст с размерами слишком длинный: не больше 5000 знаков.",
  },
};
const UPLOAD_FAILED = {
  en: "The upload didn't go through. Please check your connection and try again.",
  ru: "Загрузка не прошла. Проверьте связь и попробуйте ещё раз.",
};
// суточный лимит с адреса: время сброса — из Retry-After (не жёстко), по-русски — по Москве, по-английски — UTC
const RESET_TZ: Record<TrialLang, string> = { ru: "Europe/Moscow", en: "UTC" };
const dayOf = (ms: number, tz: string) => new Intl.DateTimeFormat("en-CA", { timeZone: tz, dateStyle: "short" }).format(ms);
function dayLimitText(lang: TrialLang, retryAfterSec: number, nowMs: number): string {
  const n = TRIAL_UPLOAD_LIMITS.day.limit, at = nowMs + retryAfterSec * 1000, tz = RESET_TZ[lang];
  const hhmm = new Intl.DateTimeFormat("en-GB", { timeZone: tz, hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(at);
  const today = dayOf(at, tz) === dayOf(nowMs, tz);
  return lang === "ru"
    ? `Сегодня с этого адреса уже загружено ${n} ${ruPlural(n, "план", "плана", "планов")}. Попробуйте ${today ? "сегодня" : "завтра"} после ${hhmm} по Москве.`
    : `${n} plans have already been uploaded from this address today. Please try again ${today ? "today" : "tomorrow"} after ${hhmm} UTC.`;
}

// почасовой лимит адреса: через сколько минут — из Retry-After (окно фиксированное, поэтому не дольше часа)
function burstText(lang: TrialLang, retryAfterSec: number): string {
  const m = Math.max(1, Math.ceil(retryAfterSec / 60));
  return lang === "ru"
    ? `Вы загрузили много планов подряд. Попробуйте снова через ${m} ${ruPlural(m, "минуту", "минуты", "минут")}.`
    : `You've uploaded a lot of plans in a row. Please try again in ${m} ${m === 1 ? "minute" : "minutes"}.`;
}

/** Текст ошибки загрузки. `rate_limited` с Retry-After дольше короткого окна — сработал суточный лимит адреса (окна
 *  фиксированные: короткое отвечает не дольше `burst.windowSec`), тогда — когда можно снова; короче — «подряд» и через сколько
 *  минут (у суточного под конец суток это тоже верное время); без заголовка — «подряд» без числа. */
export function uploadErrorText(code: string | undefined, lang: TrialLang, retryAfterSec?: number | null, nowMs = Date.now()): string {
  if (code === "rate_limited" && retryAfterSec && retryAfterSec > 0) {
    return retryAfterSec > TRIAL_UPLOAD_LIMITS.burst.windowSec ? dayLimitText(lang, retryAfterSec, nowMs) : burstText(lang, retryAfterSec);
  }
  return ((code && Object.hasOwn(UPLOAD_ERRORS, code) ? UPLOAD_ERRORS[code] : undefined) ?? UPLOAD_FAILED)[lang];
}
