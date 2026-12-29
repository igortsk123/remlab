// Что показывает страница задания `/try/<id>` (план agent-trial-01, T-C): шаги по образцу блока «waiting» лендинга
// (макет v3-en-final, TG 420), таймер работы системы (без времени, пока человек правит таблицу комнат — владелец 29.11,
// TG 2361), очередь и тексты ошибок по закрытому списку `contracts/trial.ts:trialErrorCode`. Тексты — на русском и
// английском (план agent-trial-08, П). Чистые функции — проверяют `tests/unit/trial-steps.test.ts`, `trial-taimer.test.ts`.

import type { TrialErrorCode, TrialJobView, TrialStage } from "@/contracts/trial";
import { ruPlural, type TrialLang } from "@/lib/trial/i18n";
import { LISTING_REQUIRED } from "@/lib/trial/listing-rule";
import { TRIAL_UPLOAD_LIMITS } from "@/lib/trial/upload-limits";

export type StepState = "done" | "run" | "next";
export type Step = { key: string; title: string; state: StepState; atSec: number | null; sub?: string };
/** Задание как видит страница: у вида С1 есть таблица комнат (`komnaty`); у вида без неё поле просто нет. */
export type JobLike = TrialJobView & { komnaty?: { state: "wait" | "go"; shownAt?: string | null; goAt?: string | null } | null };

const ORDER: TrialStage[] = ["queued", "raster", "labels", "walls", "repair", "verify", "redraw", "export", "done"];
const stageIdx = (s: TrialStage) => ORDER.indexOf(s);
// Полоска считана по прежнему списку стадий (без `verify`/`redraw` второго прохода, T-20261205-27): при выключенном втором проходе доли те же, что были; стадии второго прохода — между repair и export.
const BAR_ORDER = ORDER.filter((s) => s !== "verify" && s !== "redraw");
const barIdx = (s: TrialStage) => (s === "verify" ? BAR_ORDER.indexOf("repair") + 0.5 : s === "redraw" ? BAR_ORDER.indexOf("repair") + 0.75 : BAR_ORDER.indexOf(s));
const secOf = (job: Pick<TrialJobView, "createdAt">, iso: string) => Math.max(0, (Date.parse(iso) - Date.parse(job.createdAt)) / 1000);

// Шаги макета: стадии воркера сведены в три. `last` — индекс последней стадии шага в ORDER.
const STEPS: { key: string; title: Record<TrialLang, string>; last: number }[] = [
  { key: "received", title: { en: "Plan received", ru: "План получен" }, last: 0 },
  { key: "read", title: { en: "Rooms and sizes read", ru: "Комнаты и размеры прочитаны" }, last: 2 },
  { key: "build", title: { en: "3D ready", ru: "3D готово" }, last: stageIdx("export") },
];

// ── Путь Этажей (`reader: etazhi`, T-try-etazhi-1; таблица комнат — С1) ──────────────────────────────────────────────────
// ОДИН список шагов: страница /try/<id> и тур (`flat215-demo`) берут тексты отсюда.
// Воркер идёт в ДВА захода: до таблицы (`raster → labels`, фаза komnaty) и после «Далее» (`raster → labels → walls → export → done`,
// фаза build; в `stages` стадии поэтому встречаются дважды). «Далее» нажимает сама система (`komnaty-auto.ts`, владелец 30.11 TG 2333) — таблицу
// человек не видит; при `TRIAL_KOMNATY_SHOW=1` таблица возвращается, и в списке на её время ничего не крутится (пункта «таблица» нет).
// После «Далее»: `labels` — агент строит план, `walls` — 3D-план сверяют с фото (сторож, наложение), `export` — собирается 3D (мебели нет).
// Пять пунктов — слова владельца (30.11, TG 2331).
// Второй проход «Claude рисует план заново» (T-20261205-27, владелец TG 5492: «Рисую 3D → Проверяю → Не получилось. Рисую 3D повторно»): шаги `verify` и `redraw` — только когда воркер
// поставил такие стадии (код выключен — не ставит: список как был). `verify` — проверка места и стен готового плана; `redraw` — второй проход, есть только если он запущен.
export type EtazhiKey = "received" | "read" | "build" | "check" | "verify" | "redraw" | "ready";
export const ETAZHI_TITLES: Record<EtazhiKey, Record<TrialLang, string>> = {
  received: { en: "Plan photo received", ru: "Фото плана получено" },
  read: { en: "Reading the plan", ru: "План читается" },
  build: { en: "Building the floor plan", ru: "Строится планировка" },
  check: { en: "Checking the plan against the photo", ru: "Планировка сверяется с фото" },
  verify: { en: "Checking", ru: "Проверяю" },
  redraw: { en: "Didn't work out. Redrawing the 3D", ru: "Не получилось. Рисую 3D повторно" },
  ready: { en: "Ready", ru: "Готово" },
};
/** Пометка у шага «повторно» у готового задания, когда второй проход новый план не взял (`secondPass: "kept"`). */
export const SECOND_PASS_KEPT: Record<TrialLang, string> = { en: "kept the first version", ru: "оставили первый вариант" };
export const etazhiTitle = (key: EtazhiKey, lang: TrialLang): string => ETAZHI_TITLES[key][lang];
/** Тексты шагов после «Подтвердить» на СТРАНИЦЕ ТУРА (`tour-page.ts:injectTour` → `window.__TOUR_STEPS`): те же, что в списке шагов задания.
 *  Ход мебели «Расставляем мебель: N из M комнат» — только на странице тура (`index.html`), здесь его нет. */
/** Шаг «строится» на СТРАНИЦЕ ТУРА после «Подтвердить»: там уже собирается 3D (слова владельца 30.11, TG 2331). В списке шагов задания тот же шаг — про планировку (владелец 23.12, TG 4837/4838). */
export const TOUR_BUILD_TITLE: Record<TrialLang, string> = { en: "Building the 3D plan", ru: "3D-план строится" };
export const confirmStepText = (lang: TrialLang): { build: string; ready: string } => ({ build: TOUR_BUILD_TITLE[lang], ready: etazhiTitle("ready", lang) });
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
export function stepsOf(job: JobLike, lang: TrialLang, markSec?: number | null): Step[] {
  return isEtazhi(job) ? stepsEtazhi(job, lang, markSec) : stepsLegacy(job, lang, markSec);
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

function stepsEtazhi(job: JobLike, lang: TrialLang, markSec?: number | null): Step[] {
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
  const tVerify = startOf("verify"), tRedraw = startOf("redraw");
  const tDone = startOf("done") ?? (done && job.finishedAt ? secOf(job, job.finishedAt) : null);
  const first = (...t: (number | null)[]) => t.find((x) => x !== null) ?? null;
  // «только реально бывшие»: у идущего задания будущие шаги показаны серыми, у готового — только те, что были
  const seenCheck = tWalls !== null;
  const si = Math.max(0, stageIdx(job.stage));
  // пять пунктов (+ «Проверяю» и «повторно» — только когда воркер их поставил, т.е. второй проход включён); «сверяется» у готового задания — только если проверка была.
  // Пока человек правит таблицу (режим показа), система стоит: чтение готово, строится — впереди
  const keys: EtazhiKey[] = ["received", "read", "build", ...(seenCheck || !done ? (["check"] as const) : []), ...(tVerify !== null ? (["verify"] as const) : []),
    ...(tRedraw !== null ? (["redraw"] as const) : []), "ready"];
  const now: EtazhiKey = done ? "ready" : km === "wait" ? "build" : si >= stageIdx("export") ? "ready" : si >= stageIdx("redraw") ? "redraw" : si >= stageIdx("verify") ? "verify"
    : si >= stageIdx("walls") ? "check" : phase2 ? "build" : "read";
  const cur = done ? keys.length : keys.indexOf(now);
  const endOf: Record<EtazhiKey, number | null> = {
    received: 0,
    read: tableFlow && pause ? pause.from : first(tWalls, tExport, tDone),
    build: first(tWalls, tExport, tDone),
    check: first(tVerify, tExport, tDone),
    verify: first(tRedraw, tExport, tDone),
    redraw: first(tExport, tDone),
    ready: tDone,
  };
  return keys.map((key, i) => {
    const title = etazhiTitle(key, lang);
    if (key === "received") return { key, title, state: "done" as const, atSec: 0 };
    if (i < cur) {
      const e = endOf[key];
      // второй проход новый план не взял — у шага «повторно» пометка «оставили первый вариант» (итог известен у готового задания: `secondPass`)
      const kept = key === "redraw" && job.secondPass === "kept" ? { sub: SECOND_PASS_KEPT[lang] } : {};
      return { key, title, state: "done" as const, atSec: e === null ? null : Math.floor(workAt(pause, e)), ...kept };   // вниз, как таймер (`elapsedSec` сервера — тоже вниз): последний шаг = таймер
    }
    // в очереди (первый заход) не крутится; таблица у человека — стоим; «Далее» нажато, воркер ещё не взял — система уже в работе: строит
    const spin = i === cur && !final && km !== "wait" && (job.status !== "queued" || km === "go");
    return { key, title, state: (spin ? "run" : "next") as StepState, atSec: null };
  });
}

/** Доля готовности для полоски: 0…1. После «Далее» стадии идут заново — полоска не откатывается назад (не ниже того, что было у таблицы). */
export function progressOf(job: JobLike): number {
  if (job.status === "done") return 1;
  const i = barIdx(job.stage);
  const base = Math.min(0.95, (Math.max(0, i) + (job.status === "running" ? 0.5 : 0)) / BAR_ORDER.length);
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
export function waitingNote(job: TrialJobView, lang: TrialLang, tz?: string): string {
  const ru = lang === "ru";
  // путь Этажей: потолок прогонов в сутки / страж недели — не «машина выключена», а «очередь занята» (T-try-etazhi-1)
  if (job.reader === "etazhi" && job.status === "queued" && job.queueBusy) {
    const free = job.queueFreeAt ? new Date(job.queueFreeAt) : null;
    if (free && !Number.isNaN(free.getTime())) {   // суточный потолок прогонов: воркер назвал время, когда освободится место (17.12, TG 7431)
      const hm = new Intl.DateTimeFormat(ru ? "ru-RU" : "en-GB", { hour: "2-digit", minute: "2-digit", hour12: false, ...(tz ? { timeZone: tz } : {}) }).format(free);
      return ru
        ? `Стоит: суточный потолок, освободится в ${hm}. План сохранён и запустится сам: страницу можно закрыть и вернуться по ссылке.`
        : `On hold: the daily limit has been reached; it frees up at ${hm}. Your plan is saved and will start on its own; you can close this page and come back.`;
    }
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

const WRONG_TYPE = { en: "We can't read this type of file. Please upload a PDF, JPG, PNG, WebP or HEIC.", ru: "Такой тип файла мы не читаем. Загрузите PDF, JPG, PNG, WebP или HEIC." };
// фото с iPhone (HEIC/HEIF) не открылось при переводе в JPEG на сервере (Z106)
const HEIC_BAD = {
  en: "We couldn't open this iPhone photo. Please save it as JPG (or take a screenshot of it) and upload again.",
  ru: "Не удалось открыть это фото с iPhone. Сохраните его как JPG (или сделайте скриншот) и загрузите ещё раз.",
};
// файл не прошёл срез свойств при приёме (`lib/partner-api/prinyat.ts`, 415 `file_damaged`: битый или непривычно устроенный PDF/JPG) — /try за входом
// в кабинет (Z177-n41, находка a6): раньше форма не знала кода и писала «проверьте связь»; API партнёра отвечает своей фразой из `PARTNER_API_ERRORS`
// одна фраза на два места: форма /try (здесь) и окно «Загрузить планировку» кабинета (`components/lk/PlanUploadDialogs.tsx`, Z177-n44)
export const FILE_DAMAGED = {
  en: "This file is damaged or built in an unusual way. Please re-save it as PDF or JPG and upload it again.",
  ru: "Файл повреждён или устроен непривычно. Пересохраните его в PDF или JPG и загрузите снова.",
};
const TOO_LARGE = { en:"This file is too big. The limit is 15 MB.", ru: "Файл слишком большой: можно до 15 МБ." };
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
  read_timeout: {   // чтение листа агентом оборвано по сроку (10 мин), второй попытки нет — человек загружает план снова (TG 2561)
    en: "Reading the plan didn't fit into 10 minutes. Please upload it again.",
    ru: "Чтение не уложилось в 10 минут. Загрузите план ещё раз.",
  },
  lease_lost: BUILD_FAIL,
  stale: { en: "This plan waited too long and was not processed. Please upload it again.", ru: "План слишком долго ждал и не был обработан. Загрузите его ещё раз." },
  internal: INTERNAL,
};
// Подпись сбоя — по шагу, на котором задание упало (владелец 23.12, TG 4837/4838): «при сборке 3D» писали и когда читался лист — 3D ещё не начинался. Шаг берём из `stage` задания;
// общие коды (`pipeline_error`, `lease_lost`) говорят по шагу, остальные (не план, срок, лимит…) — свои тексты как были.
const BY_STAGE_CODES: ReadonlyArray<TrialErrorCode> = ["pipeline_error", "lease_lost"];
const PLAN_STAGES: ReadonlyArray<TrialStage> = ["queued", "raster", "labels"];      // читается лист, строится планировка
const CHECK_STAGES: ReadonlyArray<TrialStage> = ["walls", "repair", "verify", "redraw"];   // планировка есть, её сверяют с фото
export type FailPart = "plan" | "check" | "tour";
/** Где упало: `plan` — до готовой планировки, `check` — планировку построили, сверка не дошла, `tour` — сборка 3D; `null` — код со своим текстом (или шага нет). */
export function failPart(code: TrialErrorCode | null, stage: TrialStage | null | undefined): FailPart | null {
  if (!code || !stage || !BY_STAGE_CODES.includes(code)) return null;
  return PLAN_STAGES.includes(stage) ? "plan" : CHECK_STAGES.includes(stage) ? "check" : "tour";
}
/** Z120: упало ПОСЛЕ готовой планировки (сверка или сборка 3D, в том числе по сроку) — планировку можно показать. Код со своим текстом (не план, лимит…) — нет. */
export function planBuilt(code: TrialErrorCode | null, stage: TrialStage | null | undefined): boolean {
  if (!code || !stage || ![...BY_STAGE_CODES, "timeout"].includes(code)) return false;
  return !PLAN_STAGES.includes(stage);
}
// заголовок карточки уже говорит «не получилось построить планировку» (`msg.planFailedTitle`) — текст под ним не повторяет его
const PLAN_FAIL = { en: "We couldn't finish reading this sheet. Please try again, or upload a sharper plan.", ru: "Не удалось дочитать этот лист до конца. Попробуйте ещё раз или загрузите более чёткий план." };
const CHECK_FAIL = { en: "The floor plan was drawn, but we couldn't finish checking it against the photo. Please try again.", ru: "Планировку построили, но сверить её с фото не получилось. Попробуйте ещё раз." };
export const errorText = (code: TrialErrorCode | null, lang: TrialLang, stage?: TrialStage | null): string => {
  const part = failPart(code, stage);
  return part === "plan" ? PLAN_FAIL[lang] : part === "check" ? CHECK_FAIL[lang] : ERRORS[code ?? "internal"][lang];
};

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
  heic_unreadable: HEIC_BAD,
  file_damaged: FILE_DAMAGED,
  no_file: { en: "Please choose a floor plan file first.", ru: "Сначала выберите файл с планом." },
  one_file_only: { en: "Please upload one plan file.", ru: "Загрузите один файл с планом." },
  // ниже — коды ручки, которых форма раньше не знала и писала «проверьте связь» (Z177-n44): страница устарела, вкладка с другого адреса, сбой у нас
  forbidden: { en: "Please reload the page and try again.", ru: "Обновите страницу и попробуйте ещё раз." },
  multipart_required: { en: "We couldn't send the file. Please reload the page and try again.", ru: "Не удалось отправить файл. Обновите страницу и попробуйте ещё раз." },
  consent_required: { en: "We couldn't send the form. Please reload the page and try again.", ru: "Не удалось отправить форму. Обновите страницу и попробуйте ещё раз." },
  internal: INTERNAL,
  // текст к плану обязателен (TG 2725; правило — lib/trial/listing-rule.ts): тот же текст под полем формы и при отказе ручки
  [LISTING_REQUIRED]: {
    en: 'Write at least the total flat area, e.g. "45 m²"',
    ru: "Напишите хотя бы общую площадь квартиры, например «45 м²»",
  },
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
