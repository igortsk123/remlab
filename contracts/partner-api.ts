// Контракт API партнёров v1 (план `.memory_bank/plans/partner-api-01.md` v4 § «Ручки v1»). Наружу — только эти поля: закрытый список
// (план § «Защита»: никаких следов способа — ни версий промптов, ни моделей, ни времени шагов, ни сырого ответа).
// Ступень 1 (первый тестовый партнёр): статусы queued | running | ready | failed | expired; review/building — ступень 2 (окна, К3/К8).

import { z } from "zod";
import { LIMIT_TEXT } from "@/lib/ratelimit/text";

/** externalRef партнёра — непрозрачный номер, без ПДн (план § «Ручки v1» п. 1). */
export const EXTERNAL_REF_RE = /^[A-Za-z0-9_-]{1,64}$/;
/** Код офиса партнёра (необязательное поле `office`): тот же набор знаков плюс точка, до 40 знаков; без ПДн. */
export const OFFICE_RE = /^[A-Za-z0-9_.-]{1,40}$/;

export const partnerPlanStatus = z.enum(["queued", "running", "ready", "failed", "expired"]);
export type PartnerPlanStatus = z.infer<typeof partnerPlanStatus>;

/** Ошибки задания наружу — свой закрытый список партнёра: что не так с файлом и «не успели»; любой наш сбой (бюджет, чтение листа, конвейер,
 *  аренда, зависание) — один `internal`, без названий внутренних шагов (директор 23.12: `vlm_error` партнёру не показываем; список /try не трогаем). */
export const partnerPlanError = z.enum(["not_plan", "no_plan", "unsupported", "pdf_unreadable", "too_large", "timeout", "read_timeout", "internal"]);

export const partnerPlanView = z.object({
  id: z.string(),
  externalRef: z.string(),
  status: partnerPlanStatus,
  error: partnerPlanError.nullable(),
  createdAt: z.string(),
  /** Z177-q17 (ADR-0591): когда мы взяли планировку в работу (ISO-время). `null` — ещё стоит в очереди; поле всегда есть в ответе. Не меняется после первого взятия (повтор после сбоя его не сдвигает). */
  startedAt: z.string().nullable(),
  finishedAt: z.string().nullable(),
  expiresAt: z.string().nullable(),
  /** Ссылка на 3D-тур для покупателя (договор п. 1.2): есть, пока планировка готова, не снята и срок не вышел; иначе `null`. Открывается без входа. */
  tourUrl: z.string().nullable(),
  /** Z152-n2: расставлена ли в туре мебель. `true` — да (планировка списана); `false` — тур отдан без мебели, планировка вам возвращена; `null` — ещё не готово или у задания нет такой отметки. */
  furniture: z.boolean().nullable(),
}).strict();
export type PartnerPlanView = z.infer<typeof partnerPlanView>;

export const partnerLimitView = z.object({
  mode: z.enum(["test", "live"]),
  remaining: z.number().int(),
  total: z.number().int(),
  reserved: z.number().int(),
  /** Ближайшее сгорание: сколько планировок и когда (срок пакета 12 месяцев с зачисления, п. 2.5.1 договора); null — сгорать нечему. */
  nextExpiry: z.object({ at: z.string(), qty: z.number().int() }).strict().nullable(),
}).strict();
export type PartnerLimitView = z.infer<typeof partnerLimitView>;

// ── чертёж (П3, план § «Ручки v1» п. 3): мм, округление до 10 мм, номера непрозрачные; `lib/partner-api/vector.ts` ──
const mmInt = z.number().int();
const mmPt = z.tuple([mmInt, mmInt]);
const vecId = (p: string) => z.string().regex(new RegExp(`^${p}_[A-Za-z0-9_-]{12}$`));

export const partnerVectorWall = z.object({
  id: vecId("w"), a: mmPt, b: mmPt, thickness: mmInt.positive(), exterior: z.boolean(),
}).strict();
export const partnerVectorOpening = z.object({
  id: vecId("o"),
  type: z.enum(["door", "window", "opening"]),
  center: mmPt,
  width: mmInt.positive(),
  exterior: z.boolean(),
  leaves: z.union([z.literal(1), z.literal(2)]),
  /** стена проёма (null — центр дальше 60 см от любой оси) */
  wall: vecId("w").nullable(),
  /** сторона открывания двери: `toward` — единичный вектор, куда уходит створка (y вниз), `hinge` — петля; null — не знаем */
  swing: z.object({ toward: z.tuple([z.number(), z.number()]), hinge: mmPt.nullable() }).strict().nullable(),
}).strict();
export const partnerVectorRoom = z.object({
  id: vecId("r"),
  name: z.string().max(80),
  type: z.enum(["living", "bedroom", "kitchen", "bathroom", "hall", "outdoor", "other"]),
  contour: z.array(mmPt).min(3),
  areaM2: z.number().nonnegative(),
  /** площадь примерная (на листе не напечатана) */
  areaApprox: z.boolean(),
}).strict();
export const partnerVector = z.object({
  planId: z.string(),
  externalRef: z.string(),
  vectorVersion: z.number().int().nonnegative(),
  units: z.literal("mm"),
  floors: z.array(z.object({
    id: vecId("f"),
    title: z.string().max(120),
    walls: z.array(partnerVectorWall),
    openings: z.array(partnerVectorOpening),
    rooms: z.array(partnerVectorRoom),
  }).strict()).min(1),
}).strict();
export type PartnerVector = z.infer<typeof partnerVector>;

/** Ответ на приём: новый заказ (`201`) или тот же по повтору номера (`200`). */
export const partnerAcceptView = z.object({
  id: z.string(),
  externalRef: z.string(),
  status: partnerPlanStatus,
  remaining: z.number().int().nullable(),
  /** Только при личном ключе сотрудника-агента: числа остатка у него нет (`remaining: null`), есть «можно отправлять / пакет кончился». */
  available: z.boolean().optional(),
}).strict();

/** Ключ отозван партнёром: код тот же, `unauthorized` (программы партнёров разбирают код), фраза — своя: «ключ отозван» вместо подсказки про заголовок (Z130 r8). */
export const PARTNER_API_KEY_REVOKED_MESSAGE = "ключ отозван: создайте новый — кабинет партнёра → «Ключи и секрет»";

/** Ошибки ручек — закрытый список (код и человеческая фраза; фраза — по-русски, как в документе v1). */
export const PARTNER_API_ERRORS = {
  unauthorized: "нужен ключ API: заголовок Authorization: Bearer <ключ>",
  not_found: "нет такой планировки",
  bad_ref: "externalRef: латиница, цифры, _ и -, до 64 знаков",
  bad_office: "office: латиница, цифры, _, - и точка, до 40 знаков",
  ref_conflict: "этот externalRef уже занят другой планировкой",
  limit_exhausted: "лимит истёк",
  busy: "очередь партнёров полна, повторите позже",
  queue_full: "у вас уже много планировок ждут обработки — дождитесь, пока часть будет готова (Retry-After)",
  stopped: "доступ партнёра остановлен",
  forbidden_perm: "нет права: остаток пакета видит только ключ компании (по личному ключу сотрудника — поле available в ответе POST /plans), личный ключ открывает только задания этого сотрудника, а продлевает тур только ключ компании (личный ключ сотрудника без права «продлевать» — нет)",
  rate_limited: LIMIT_TEXT.rate,   // та же строка, что в ответе 429 ограничителя (Z177-n41: была своя фраза про Retry-After — расходилась с ответом); про Retry-After — README
  company_stopped: "доступ компании остановлен: читать можно, отправлять и продлевать нельзя",   // Р2 (28.12): изменение по ключу остановленной компании — 403
  not_ready: "чертежа ещё нет: планировка не готова (статус — GET /plans/{id})",
  // приём файла (`lib/trial/upload.ts`) — те же коды, что у /try, с фразой (П4: раньше уходил голый код без фразы)
  multipart_required: "нужен multipart/form-data: поля file и externalRef",
  no_file: "нет файла: поле file",
  one_file_only: "один файл на планировку",
  unsupported_type: "файл — JPEG, PNG, WebP, PDF или HEIC/HEIF (фото с iPhone)",
  heic_unreadable: "HEIC не читается: пришлите JPEG или PNG",
  file_damaged: "файл повреждён или устроен непривычно — свойства файла (EXIF, метаданные PDF) не срезать; пересохраните его и пришлите снова",
  too_large: "файл больше 15 МБ",
  listing_too_long: "listing: не длиннее 5000 знаков",
  upload_aborted: "загрузка оборвалась, повторите",
  too_many_uploads: "слишком много загрузок этого партнёра разом — дождитесь окончания части из них (Retry-After)",
  bad_format: "format: json или svg",
  // продление тура (договор п. 3.4)
  bad_body: "тело запроса: пусто или JSON {\"expiresAt\": \"<срок из GET /plans/{id}>\"}",
  not_done: "тур продлить нельзя: планировка не готова, снята или срок тура уже вышел",
  expires_changed: "срок тура уже изменился — запросите GET /plans/{id} и повторите",
  // проба связи (П5)
  bad_size: "проба: mb — 1 или 15; тело — от 1 байта до 15 МБ",
  too_many_probes: "уже идут две пробы этого партнёра — дождитесь их конца (Retry-After)",
  no_webhook: "адрес для сообщений не задан — задайте его в кабинете: «Подключение сайта» → «Адрес для сообщений»",
  internal: "внутренняя ошибка, повторите позже",
} as const;
export type PartnerApiError = keyof typeof PARTNER_API_ERRORS;

/**
 * Что видит покупатель партнёра, когда сайту сейчас не принимают новые планировки (лимит кончился или партнёр остановлен): страница `/try/later?p=<id партнёра>`.
 * Один источник слов: из него берут и страница покупателя, и строка «Покупатели увидят …» на экране «Лимит» кабинета — обещание и экран совпадают слово в слово
 * (d1, `z120-try-limit-ukazaniya.md`). Без слов «лимит», «пакет», «оплата», «ошибка»; `{name}` — короткое имя партнёра (`buyerPartnerName`).
 */
export const BUYER_TEXT = {
  limit_exhausted: {
    ru: { title: "3D-тур сейчас недоступен", text: "Сайт «{name}» временно не принимает новые планировки. Попробуйте позже.",
      textNoName: "Этот сайт временно не принимает новые планировки. Попробуйте позже.", back: "Вернуться на сайт «{name}»", backNoName: "Вернуться на сайт",
      tab: "3D-тур недоступен — {name}", tabNoName: "3D-тур недоступен", promise: "3D-тур сейчас недоступен. Попробуйте позже." },
    en: { title: "3D tour is unavailable right now", text: "{name} isn't taking new floor plans at the moment. Please try again later.",
      textNoName: "This site isn't taking new floor plans at the moment. Please try again later.", back: "Back to {name}", backNoName: "Back to the site",
      tab: "3D tour unavailable — {name}", tabNoName: "3D tour unavailable", promise: "3D tour is unavailable right now. Please try again later." },
  },
} as const;

/** Короткое имя партнёра для покупателя: без «ООО», «АО», «ИП», LLC и кавычек юрлица («ООО «Домклик»» → «Домклик»); пусто → null. */
export function buyerPartnerName(raw: string | null | undefined): string | null {
  let s = (raw ?? "").replace(/\s+/g, " ").trim();
  s = s.replace(/^(?:ооо|зао|пао|оао|ао|ип|нко|llc|ltd|inc|gmbh|plc)\.?\s+/i, "");
  s = s.replace(/^[«"“„'”]+|[»"”“'’]+$/g, "").trim();
  return s ? s.slice(0, 60) : null;
}

export type BuyerLaterView = { title: string; text: string; back: string; tab: string };

/** Слова страницы «сейчас недоступно» на языке покупателя; чистая функция — её проверяют тесты и e2e без базы. */
export function buyerLaterView(lang: "ru" | "en", name: string | null): BuyerLaterView {
  const t = BUYER_TEXT.limit_exhausted[lang];
  const n = buyerPartnerName(name);
  const put = (s: string) => (n ? s.replace("{name}", () => n) : s);
  return n
    ? { title: t.title, text: put(t.text), back: put(t.back), tab: put(t.tab) }
    : { title: t.title, text: t.textNoName, back: t.backNoName, tab: t.tabNoName };
}

/** Статус задания /try → статус партнёру. «done» на ступени 1 — готов чертёж (вектор — П3); «cancelled» — как «failed». */
export function partnerStatus(trialStatus: string): PartnerPlanStatus {
  switch (trialStatus) {
    case "queued": return "queued";
    case "running": return "running";
    case "done": return "ready";
    case "expired": return "expired";
    default: return "failed";
  }
}

/** Отметка воркера о мебели в туре у `done`-задания (`error_code`, миграции нет): `no_furniture` — без мебели (возврат), `furniture` — с мебелью. Живёт здесь, чтобы сервер, расчёт и ответ API читали одни слова. */
export const FURNITURE_MARK = "furniture";
export const NO_FURNITURE_MARK = "no_furniture";

/** `furniture` в ответе и в `plan.ready`: только у готового (`ready`) и только если воркер отметил мебель; иначе `null` — не угадываем (старые задания и воркер без мебели отметки не ставили). */
export function partnerFurniture(status: PartnerPlanStatus, code: string | null): boolean | null {
  if (status !== "ready") return null;
  return code === FURNITURE_MARK ? true : code === NO_FURNITURE_MARK ? false : null;
}

/** Наш код → слово партнёра, где смысл тот же: `stale` (ждало мощности дольше потолка или сутки не взято) для партнёра — «не успели прочитать,
 *  отправьте снова» (`timeout`), а не «наш сбой» (Z120, директор 24.12, ❓1). */
const PARTNER_ERROR_ALIAS: Readonly<Record<string, z.infer<typeof partnerPlanError>>> = { stale: "timeout" };

/** Код ошибки задания → наружу: только из закрытого списка (или его синоним выше), остальное — `internal`; у не-упавшего — null. */
export function partnerError(status: PartnerPlanStatus, code: string | null): z.infer<typeof partnerPlanError> | null {
  if (status !== "failed") return null;
  if (code !== null && Object.hasOwn(PARTNER_ERROR_ALIAS, code)) return PARTNER_ERROR_ALIAS[code]!;
  const p = partnerPlanError.safeParse(code);
  return p.success ? p.data : "internal";
}
