// Контракт пробы для агентов UK (план agent-trial-01-upload-grey-tour, T-A): статусы задания, вид для страницы
// `/try/<id>`, результат стенда `floorplanResult` и тела ручек воркера DEV. Один и тот же JSON результата проверяет
// прод (`safeParse` при приёме) и тест Python стенда (выгрузка `z.toJSONSchema` → `tests/fixtures/trial-result.schema.json`).
// Координаты результата — сантиметры, x вправо, y вниз по листу (= «вглубь» сцены, как `lib/viewer3d/rooms.ts`).

import { z } from "zod";
import PLAN_EDITOR from "@/tools/scout/rules/plan-editor.json";
import type { TrialDorabotkaStatus } from "@/contracts/trial-dorabotka";
import { OBLAST_FAIL_CODES, type TrialOblastClaim } from "@/contracts/trial-dorabotka-worker";

export const trialStatus = z.enum(["queued", "running", "done", "failed", "cancelled", "expired"]);
/** `verify` / `redraw` — второй проход «Claude рисует план заново» (T-20261205-27, владелец TG 5492): «Проверяю» (место и стены) и «Не получилось. Рисую 3D повторно»; пока код выключен, воркер их не ставит. */
export const trialStage = z.enum(["queued", "raster", "labels", "walls", "repair", "verify", "redraw", "export", "done"]);
/** Коды ошибок, которые видит страница (закрытый список; подробности — только в `error_detail` базы). */
export const trialErrorCode = z.enum([
  "pdf_unreadable", "unsupported", "too_large", "no_plan", "not_plan", "budget", "vlm_error", "pipeline_error", "timeout",
  "lease_lost", "stale", "internal",
  "read_timeout",   // чтение листа агентом не уложилось в срок (TRIAL_AGENT_SROK_S, 10 мин) — без повтора, человек загружает снова (TG 2561)
]);
/** Коды, которые может прислать воркер: публичные + «вернуть задание, DEV занят» (попытку не тратит). */
export const trialFailCode = z.enum([...trialErrorCode.options, "waiting_capacity"]);

export type TrialStatus = z.infer<typeof trialStatus>;
export type TrialStage = z.infer<typeof trialStage>;
export type TrialErrorCode = z.infer<typeof trialErrorCode>;

/** Что видит страница. Ни пути файла, ни текста объявления, ни аренды, ни воркера, ни деталей ошибки. */
export const trialJobView = z.object({
  id: z.string(),
  status: trialStatus,
  stage: trialStage,
  stages: z.array(z.object({ stage: trialStage, at: z.string() })),
  createdAt: z.string(),
  finishedAt: z.string().nullable(),
  elapsedSec: z.number().int().nonnegative(),
  /** Сколько заданий заберут раньше этого (то же условие и порядок, что у claim); null — не в очереди. */
  queueAhead: z.number().int().nonnegative().nullable(),
  workerAlive: z.boolean(),
  /** Каким путём читается планировка на этом сайте (`TRIAL_READER`, T-try-etazhi-1): `etazhi` — агент по подписке; шаги страницы свои, мебели и
   *  пересборок («Обустроить», размеры словами, числа площадей) нет. */
  reader: z.enum(["legacy", "etazhi"]).default("legacy"),
  /** `etazhi` и задание в очереди, а воркер сам себя притормозил (потолок прогонов в сутки / страж недели): «очередь занята, результат позже». */
  queueBusy: z.boolean().default(false),
  /** Очередь занята суточным потолком прогонов, и воркер знает, когда освободится место (UTC ISO): «стоит: суточный потолок, освободится в ЧЧ:ММ». null — причина другая или время неизвестно. */
  queueFreeAt: z.string().nullable().default(null),
  errorCode: trialErrorCode.nullable(),
  /** Z120: задание не удалось, но план агента уже лежит на сервере (воркер шлёт его до отказа): страница показывает «Посмотреть планировку» вместо одного «не получилось». Только у `failed`; иначе false. */
  planReady: z.boolean().default(false),
  resultVersion: z.number().int().nonnegative(),
  /** Опубликованная версия данных страницы (`/api/trial/<id>/bundle`, ETag `"v<N>"`); 0 — ещё нет. */
  bundleVersion: z.number().int().nonnegative(),
  /** Последняя пересборка «Обустроить» (план agent-trial-08, Р1): ждёт / идёт / не удалась; null — нет или завершена. Ключа здесь нет. */
  rebuild: z.enum(["queued", "running", "failed"]).nullable().default(null),
  rebuildError: z.enum(["stale", "lease_lost", "timeout", "pipeline_error", "internal"]).nullable().default(null),
  /** «Размеры своими словами» (Р2-текст): размеров нет (`scale` ∈ not_verified/area) или есть комнаты, ждущие проверки, — звать агента
   *  написать размеры. Считается по последней версии данных страницы (`lib/trial/size-ask.ts`). */
  askSizes: z.boolean().default(false),
  /** Последний текст агента: принят и ждёт сборки / применяется / применён / не удался. Самого текста здесь нет. */
  listing: z.enum(["accepted", "applying", "done", "failed"]).nullable().default(null),
  listingError: z.enum(["source_gone", "no_match", "stale", "lease_lost", "timeout", "pipeline_error", "internal"]).nullable().default(null),
  /** Правка комнаты (T-20261110-36): пересобирается / готово (новая версия пришла) / не удалась. */
  roomEdit: z.enum(["applying", "done", "failed"]).nullable().default(null),
  roomEditError: z.enum(["stale", "lease_lost", "timeout", "pipeline_error", "internal"]).nullable().default(null),
  /** «Перечитать планировку» оператором (T-20261111-02): тур обновляется — нейтрально, без кода ошибки (не удалась — тур прежний). */
  tourUpdate: z.enum(["applying"]).nullable().default(null),
  /** Второй проход «Claude рисует план заново» (T-20261205-27, TG 5492): итог у готового задания — `replaced` (новый план лучше, взят) / `kept` («оставили первый вариант»);
   *  null — второго прохода не было (выкл, план хороший) или задание ещё идёт. Берётся из `result.etazhi.vtorojProhod.itog`. */
  secondPass: z.enum(["replaced", "kept"]).nullable().default(null),
  /** «Спросить площади» (план try-ploshchadi-01): вопрос читателя подписей человеку, пока план читается. null — спрашивать нечего (на листе ≥ 3
   *  цифр) или читатель ещё не ответил. `answered`: человек прислал числа (`sent`) или пропустил (`skipped`). Лист — `/api/trial/<id>/ask-sheet`. */
  ask: z.object({
    screen: z.enum(["check", "rooms", "total"]),
    rooms: z.array(z.object({ n: z.number().int().positive(), name: z.string(), x: z.number(), y: z.number(), areaM2: z.number().nullable() })),
    sheet: z.boolean(),
    answered: z.enum(["sent", "skipped"]).nullable(),
  }).nullable().default(null),
});
export type TrialJobView = z.infer<typeof trialJobView>;

// ── «Спросить площади» (план try-ploshchadi-01; файлы в папке задания, без базы) ───────────────────────────────────
/** Вопрос от воркера (`tools/floorplan/ask_areas.py:build_ask`): экран и названные комнаты читателя; `sheet` — лист JPEG base64. */
export const trialAskDoc = z.object({
  v: z.literal(1),
  screen: z.enum(["check", "rooms", "total"]),
  rooms: z.array(z.object({
    n: z.number().int().positive().max(99), name: z.string().min(1).max(60), x: z.number().int().min(0).max(1000), y: z.number().int().min(0).max(1000),
    areaM2: z.number().positive().max(500).nullable(),
  })).max(24),
  found: z.number().int().nonnegative(), figures: z.number().int().nonnegative(), named: z.number().int().nonnegative(), cyr: z.boolean(),
});
export type TrialAskDoc = z.infer<typeof trialAskDoc>;
export const TRIAL_ASK_SHEET_MAX_BASE64 = 900_000;
export const trialAskIn = z.object({
  id: z.string(), attempt: z.number().int().positive(), leaseToken: z.string().min(16).max(64),
  ask: trialAskDoc, sheet: z.string().max(TRIAL_ASK_SHEET_MAX_BASE64).regex(/^[A-Za-z0-9+/=]+$/).optional(),
});
export type TrialAskIn = z.infer<typeof trialAskIn>;

/** Числа человека (экраны а/б/в, плашка г). Поля необязательные: пусто — не присылать; `skip` — «Пропустить». `n` — номер в списке (= комната
 *  читателя). `force` — человек подтвердил цифры после вопроса «проверьте цифры» (сумма комнат больше общей / расхождение втрое с листом). */
export const trialAreasIn = z.object({
  k: z.string().regex(/^[A-Za-z0-9_-]{22}$/),
  request_id: z.string().regex(/^[A-Za-z0-9_-]{8,64}$/),
  skip: z.boolean().optional(),
  total: z.number().finite().nullable().optional(),
  rooms: z.array(z.object({ n: z.number().int().positive().max(99), m2: z.number().finite() })).max(24).optional(),
  force: z.boolean().optional(),
});
export type TrialAreasIn = z.infer<typeof trialAreasIn>;

// ── «Обустроить» / «Обустроить всё» (план agent-trial-08, Р1; `db/init/024-trial-rebuilds.sql`) ─────────────────
/** id комнаты страницы (`living`, `bedroom-1`, `living-2`) — как `trial_bundle.py` и `variant.room_id`. */
export const trialPageRoomId = z.string().regex(/^[a-z0-9-]{1,40}$/);
/** Тело кнопки: `k` — ключ правки из ссылки агента, `request_id` — повтор нажатия даёт ту же пересборку, `base_version` — версия данных,
 *  которую видит страница (устарела — 409 `stale`), `rooms` — комнаты страницы или "all" (все, что ждут проверки). */
export const trialRebuildIn = z.object({
  k: z.string().regex(/^[A-Za-z0-9_-]{22}$/),
  request_id: z.string().regex(/^[A-Za-z0-9_-]{8,64}$/),
  base_version: z.number().int().positive(),
  rooms: z.union([z.array(trialPageRoomId).min(1).max(40), z.literal("all")]),
});
export type TrialRebuildIn = z.infer<typeof trialRebuildIn>;

/** Заказ фото нейросети из тура (T-20261109-34): заказ страницы как у `/demo` (`payload()` + `views`). Обязательны комната страницы,
 *  ДВА кадра из 3D браузера (имена — sha256 загруженных `/api/render/frame`; без 3D фото нет, серверной сцены для тура нет), размеры
 *  комнаты (сверяются с данными задания) и предметы. Остальные поля заказа проходят как есть — их форму проверяет сервис кадров. */
export const trialPhotoIn = z.looseObject({
  room_id: trialPageRoomId,
  views: z.array(z.object({ camera: z.string().regex(/^C[1-4]$/), id: z.string().regex(/^[0-9a-f]{64}$/) })).length(2),
  room: z.looseObject({ w: z.number().finite().positive(), d: z.number().finite().positive() }),
  items: z.array(z.looseObject({ role: z.string().min(1).max(60) })).min(1).max(200),
});
export type TrialPhotoIn = z.infer<typeof trialPhotoIn>;

/** Заказ РЕНДЕРА «Сделать фото» из тура (T-20261117-19/1, план `photo-render-first-01`; тот же маршрут `/api/trial/<id>/photo`, поле `mode: "render"`).
 *  Контракт снимка расстановки — `tools/scout/render_snapshot.py` (версия `v`): страница шлёт номер варианта данных тура, свои правки предметов
 *  (товар по `sid` или `pid`, место) и две позы C1/C2; размеры, товары и декор берёт сервер из ДАННЫХ ЗАДАНИЯ (последняя версия, `photo_ok`). Без `items`/`cams`
 *  — как в варианте. Лишние поля отбрасываются. Рендер бесплатный: ни брони, ни квоты фото нейросети. */
const renderNum = z.number().finite();
export const trialRenderIn = z.object({
  mode: z.literal("render"),
  v: z.literal(1),
  /** true — только проверка: сервер считает хеш этой расстановки и отвечает, есть ли уже готовые кадры (`cached`); рендер не ставится.
   *  Кнопка «Обновить фото» нужна, когда этот хеш ≠ хешу показанного фото (`scene_hash` из его ответа). */
  check: z.boolean().optional(),
  variant_id: z.string().regex(/^[0-9A-Za-z_.:-]{1,80}$/),
  room_id: trialPageRoomId,
  room: z.object({ w: renderNum.positive(), d: renderNum.positive() }),
  // товар предмета — ровно одно из: ключ витрины `sid`, публичный ключ тура `pid` (`p1:` + 24 hex; у публичных данных тура `sid` нет, T-20261118-03/9) или
  // `ref` — номер предмета в варианте для плоского предмета без меша (ковёр, картина, зеркало: рисуется по данным самого предмета). Карточку и размеры
  // сервер берёт из данных задания, а не из запроса
  items: z.array(z.object({
    role: z.string().min(1).max(40), sid: z.string().regex(/^[0-9A-Za-z_.:-]{1,80}$/).optional(), pid: z.string().regex(/^p1:[0-9a-f]{24}$/).optional(),
    ref: z.number().int().min(0).max(39).optional(),
    x: renderNum, y: renderNum, rot: renderNum.optional(),
    corner: z.boolean().optional(), corner_left: z.boolean().optional(), section: z.union([z.number().int(), z.string().max(40)]).nullable().optional(),
  }).refine((i) => [i.sid, i.pid, i.ref].filter((v) => v !== undefined).length === 1, { message: "sid_or_pid_or_ref" })).min(1).max(40).optional(),
  cams: z.array(z.object({
    name: z.enum(["C1", "C2"]), x: renderNum, y: renderNum, rot: renderNum, fov: renderNum,
    pose: z.number().int().optional(), pshift: renderNum.optional(),
  })).length(2).optional(),
});
export type TrialRenderIn = z.infer<typeof trialRenderIn>;
/** Коды сбоя пересборки от воркера (наружу — `trialJobView.rebuildError` / `listingError`); `source_gone` — исходного листа (или
 *  кэша чтения плана) уже нет; `no_match` — текст агента ни к одной комнате плана не подошёл (страница остаётся как была).
 *  Только у «перечитать планировку» (`reparse`, T-20261111-02; наружу не выходят — тур прежний): `cache_miss` — кэша чтения плана нет
 *  (платно не читаем), `edits_conflict` — правка агента не нашла однозначной пары, `regress` — сторож регресса нашёл потери. */
export const trialRebuildFailCode = z.enum([
  "stale", "timeout", "pipeline_error", "internal", "waiting_capacity", "nothing_to_furnish", "source_gone", "no_match",
  "cache_miss", "edits_conflict", "regress",
  ...OBLAST_FAIL_CODES,   // только `oblast` («Поправить рамкой», Z44 К10)
]);

// ── «Размеры своими словами» (план agent-trial-08, Р2-текст; `db/init/025-trial-listing-text.sql`) ─────────────────
export const TRIAL_SIZES_TEXT_MAX = 2000; // знаков (= проверка базы `trial_rebuilds_text_len`)
export const TRIAL_SIZES_TEXT_MAX_BYTES = 6000; // UTF-8: 2000 знаков кириллицы — 4000 байт
/** Текст агента: принимается уже на v1 (задание ещё идёт); `request_id` — повтор отправки не даёт второй работы. */
export const trialListingIn = z.object({
  k: z.string().regex(/^[A-Za-z0-9_-]{22}$/),
  request_id: z.string().regex(/^[A-Za-z0-9_-]{8,64}$/),
  text: z.string().trim().min(1).max(TRIAL_SIZES_TEXT_MAX)
    .refine((t) => new TextEncoder().encode(t).length <= TRIAL_SIZES_TEXT_MAX_BYTES, { message: "too many bytes" }),
});
export type TrialListingIn = z.infer<typeof trialListingIn>;

// ── Правка комнаты в туре (план trial-room-edit-01, Е3; `db/init/028-trial-room-edits.sql`) ─────────────────
export const TRIAL_ROOM_NAME_MAX = 60;
export const TRIAL_ROOM_CM_MIN = 50;
export const TRIAL_ROOM_CM_MAX = 5000;
/** Правка одной комнаты страницы: имя и габариты (охват по осям листа, см) — окошко шлёт все поля; площадь окошко переводит в габариты
 *  по пропорциям. `base_version` — версия данных, которую видит страница (по ней сервер считает «изменилось ли» и порог 10 см). */
export const trialRoomEditIn = z.object({
  k: z.string().regex(/^[A-Za-z0-9_-]{22}$/),
  request_id: z.string().regex(/^[A-Za-z0-9_-]{8,64}$/),
  base_version: z.number().int().positive(),
  room: trialPageRoomId,
  name: z.string().trim().min(1).max(TRIAL_ROOM_NAME_MAX),
  w_cm: z.number().finite().min(TRIAL_ROOM_CM_MIN).max(TRIAL_ROOM_CM_MAX),
  d_cm: z.number().finite().min(TRIAL_ROOM_CM_MIN).max(TRIAL_ROOM_CM_MAX),
  /** true — черновик (T-20261111-16): правка сохраняется без пересборки, в сборку идёт по «Подтвердить планировку» (`confirm`).
   *  Новая страница шлёт всегда; без поля (старая страница) — как раньше: правка подтверждена и сразу ставит пересборку `edit`. */
  draft: z.boolean().optional(),
  /** Новый контур комнаты (S4 плана try-redaktor-plana-01: тяга стены; вершины в см, координаты панели). Есть — сервер сам считает охват и
   *  площадь по контуру, `w_cm`/`d_cm` клиента игнорирует; нет — как раньше (габариты, контур масштабирует воркер). */
  contour: z.array(z.tuple([z.number().finite(), z.number().finite()])).min(3).max(PLAN_EDITOR.contour_max_vertices).optional(),
  /** Разрез комнаты новой стеной (Z44 К9, `db/init/059`): `line` — концы стены в см (координаты панели), оба на контуре комнаты `room`; `names` —
   *  имена частей [А, Б] (А — та, что остаётся комнатой `room`; нет — имя комнаты и «Комната»). Только черновиком (`draft: true`);
   *  с `contour` вместе не шлют — контуры частей считает сервер (`lib/trial/plan-edit.ts:splitContour`). Часть Б — новая комната (`split` в `TrialRoomEdit`). */
  split: z.object({
    line: z.tuple([z.tuple([z.number().finite(), z.number().finite()]), z.tuple([z.number().finite(), z.number().finite()])]),
    names: z.tuple([z.string().trim().min(1).max(TRIAL_ROOM_NAME_MAX), z.string().trim().min(1).max(TRIAL_ROOM_NAME_MAX)]).optional(),
  }).optional(),
  /** Удалить комнату целиком — лоджию/балкон или обычную (владелец TG 7357/7402, `db/init/062`): комната `room` уходит из плана вместе со своими проёмами и ограждением.
   *  Только черновиком (`draft: true`), без `contour`/`split`; любая комната; последняя жилая — 422 `last_room`. */
  remove: z.literal(true).optional(),
}).refine((b) => !b.split || (b.draft === true && !b.contour), { message: "split only as draft without contour" })
  .refine((b) => !b.remove || (b.draft === true && !b.contour && !b.split), { message: "remove only as draft without contour and split" });
export type TrialRoomEditIn = z.infer<typeof trialRoomEditIn>;
/** Разрез у строки новой комнаты (часть Б): родитель (`room_key` = `панель|src_id`) и линия новой стены, см. */
export type TrialRoomSplit = { of: string; line: [[number, number], [number, number]] };
/** Правка, как её получает воркер при claim любой пересборки (накладывает на копию `result` перед сборкой). */
export type TrialRoomEdit = {
  panel: string; srcId: string; anchor: { x: number; y: number }; name: string; kind: string; wCm: number | null; dCm: number | null;
  built: boolean;
  /** «размеры верны» в окне подтверждения (T-20261111-16): сборка ставит комнате `user_dims` и без правки размера */
  dimsOk: boolean;
  /** контур правки (S4, `trial_room_edits.contour`): вершины в см; null — правка без контура */
  contour?: [number, number][] | null;
  /** НОВАЯ комната — часть Б разреза (`db/init/059`): родитель и линия стены; в плане её нет, воркер создаёт её и полосу стены */
  split?: TrialRoomSplit | null;
  /** комнату (лоджию/балкон) удалили целиком (`db/init/062`): воркер убирает её и её проёмы из копии плана */
  removed?: boolean;
};

// ── Окна и двери агента на плане тура (план trial-room-edit-01, Е4; `db/init/029-trial-opening-edits.sql`) ─────────────────
export const TRIAL_OPENING_CM_MIN = 30;
export const TRIAL_OPENING_CM_MAX = 600;
export const TRIAL_OPENING_OPS_MAX = 30;
/** Вид проёма правки: окно, дверь или проём без полотна (арка, проход; S2 плана try-redaktor-plana-01, TG 2372). */
export const trialOpeningKind = z.enum(["door", "window", "opening"]);
export type TrialOpeningKind = z.infer<typeof trialOpeningKind>;
/** Ширина двери, которую ставит человек (`tools/scout/rules/plan-editor.json`, у порогов `_why` с источниками): вне — 422 `door_width`
 *  (`lib/trial/repo-opening-edit.ts:openingRows`; снять дверь любой ширины можно). Окну и проёму своих границ нет — общие 30–600 и стена. */
export const TRIAL_DOOR_CM = { min: PLAN_EDITOR.door_min_cm, max: PLAN_EDITOR.door_max_cm } as const;
/** Одна правка проёма: `key` — `s<номер>` (распознанный, как его отдала страница) или `u<токен>` (новый, токен даёт страница);
 *  `c` — центр на стене, `w_cm` — ширина, см листа (`trial.panels[]`); `removed` — снять. */
export const trialOpeningOpIn = z.object({
  key: z.string().regex(/^(s\d{1,3}|u[A-Za-z0-9_-]{6,32})$/),
  kind: trialOpeningKind,
  c: z.tuple([z.number().finite(), z.number().finite()]),
  w_cm: z.number().finite().min(TRIAL_OPENING_CM_MIN).max(TRIAL_OPENING_CM_MAX),
  removed: z.boolean(),
});
/** «Сохранить» режима «Окна и двери»: все правки одной панели плана разом (`base_version` — версия данных, которую видит страница). */
export const trialOpeningEditIn = z.object({
  k: z.string().regex(/^[A-Za-z0-9_-]{22}$/),
  request_id: z.string().regex(/^[A-Za-z0-9_-]{8,64}$/),
  base_version: z.number().int().positive(),
  panel: z.string().min(1).max(40),
  ops: z.array(trialOpeningOpIn).min(1).max(TRIAL_OPENING_OPS_MAX),
  /** true — черновик (как у `trialRoomEditIn.draft`): без пересборки до «Подтвердить планировку». */
  draft: z.boolean().optional(),
});
export type TrialOpeningEditIn = z.infer<typeof trialOpeningEditIn>;
/** Правка проёма, как её получает воркер при claim любой пересборки (`tools/floorplan/opening_edits.py`). */
export type TrialOpeningEdit = {
  panel: string; key: string; srcIdx: number | null; srcC: [number, number] | null; kind: TrialOpeningKind; c: [number, number];
  widthCm: number; removed: boolean; built: boolean;
};

// ── «Подтвердить планировку» (план trial-confirm-plan-01; `db/init/032-trial-plan-confirm.sql`; T-20261111-16) ─────────────────
/** Кнопка: все черновики правок → подтверждены, ОДНА пересборка `edit` (и без черновиков). `rooms_ok` — комнаты страницы с галочкой
 *  «размеры верны» (их сборка получает `user_dims`: проверка размера снята, фото можно); комнаты без галочки — без этого флага
 *  (правка размера агентом — `user_dims` всегда). `request_id` — повтор нажатия даёт тот же ответ. */
export const trialConfirmIn = z.object({
  k: z.string().regex(/^[A-Za-z0-9_-]{22}$/),
  request_id: z.string().regex(/^[A-Za-z0-9_-]{8,64}$/),
  base_version: z.number().int().positive(),
  rooms_ok: z.array(trialPageRoomId).max(40),
});
export type TrialConfirmIn = z.infer<typeof trialConfirmIn>;
/** Состояние комнаты страницы в пересборке: ждёт / считается / посчитана (видна — с итоговой версией). */
export const trialRoomStatus = z.enum(["queued", "building", "ready"]);
export type TrialRoomStatus = z.infer<typeof trialRoomStatus>;
/** Ход пересборки от воркера (пульс аренды `…/rebuild/heartbeat`): состояния правленых комнат страницы и «N из M». */
export const trialRebuildProgressIn = z.object({
  rooms: z.record(trialPageRoomId, trialRoomStatus).refine((r) => Object.keys(r).length <= 60, { message: "too many rooms" }),
  done: z.number().int().nonnegative().max(60),
  total: z.number().int().nonnegative().max(60),
});
export type TrialRebuildProgressIn = z.infer<typeof trialRebuildProgressIn>;
/** Что отдаёт `GET /api/trial/<id>/rebuild-status?k=`: последняя пересборка тура (null — не было). Обратный отсчёт страница ведёт сама:
 *  от `elapsedS` (секунд с постановки на момент ответа) к `etaS` (оценка всего пересчёта; по комнате — `roomEtaS`). */
export type TrialRebuildStatus = {
  ok: true; version: number;
  rebuild: null | {
    id: string; kind: string; status: "queued" | "running" | "done" | "failed"; error: string | null;
    createdAt: string; startedAt: string | null; finishedAt: string | null; elapsedS: number;
    rooms: Record<string, TrialRoomStatus>; done: number; total: number; etaS: number | null; roomEtaS: Record<string, number>;
  };
};
/** Что отдаёт `GET /api/trial/<id>/edits?k=`: черновики правок (рисуются поверх плана с пометкой «не подтверждено»), комнаты с
 *  галочкой «размеры верны» и время последнего подтверждения. `room` — id комнаты страницы в текущей версии (null — не нашлась). */
/** Черновик, снятый при «Перечитать планировку» (T-20261111-16/2): `key` — id комнаты прочитанного плана или ключ проёма, `name` — имя
 *  комнаты из черновика или вид проёма (`door`/`window`); `code`: `gone` — комнаты или проёма в перечитанном плане нет (`why` — почему),
 *  `late` — правка пришла, пока план перечитывали. */
export type TrialDroppedDraft = { kind: "room" | "opening"; panel: string; key: string; name: string; code: "gone" | "late"; why: string };

export type TrialEditsView = {
  ok: true; version: number; drafts: number; confirmedAt: string | null; roomsOk: string[];
  /** Черновики, снятые перечитыванием плана после последнего подтверждения (пусто — ничего не снято). */
  dropped: TrialDroppedDraft[];
  /** `contour` — контур комнаты после тяги стены (S4; null — комнату тянули только габаритами или не тянули): страница после перезагрузки
   *  рисует тягу из него, а не масштабирует прежний контур. */
  rooms: { room: string | null; panel: string; srcId: string; name: string; kind: string; w_cm: number | null; d_cm: number | null;
    contour?: [number, number][] | null; split?: TrialRoomSplit | null;
    /** лоджию/балкон удалили (черновик, `db/init/062`): страница не рисует комнату */
    removed?: boolean }[];
  openings: { panel: string; key: string; kind: TrialOpeningKind; c: [number, number]; w_cm: number; removed: boolean }[];
  /** «Поправить рамкой» (Z44): сколько правок осталось, состояние, показанная версия. Нет поля — функция выключена (`TRIAL_DORABOTKA`). */
  dorabotka?: TrialDorabotkaStatus;
};

const num = z.number().finite();
const pt = z.tuple([num, num]);
const ring = z.array(pt).min(3).max(4000);
const flags = z.array(z.string().max(60)).max(30);

const room = z.object({
  id: z.string().min(1).max(40),
  name: z.string().max(80),
  /** балкон / лоджия / терраса — `other` + флаг `outdoor` (за наружной стеной по тонким линиям листа — ещё `outdoor_outline`,
   *  `tools/floorplan/outdoor.py`, T-20261111-20): не обставляется, в масштаб квартиры не входит */
  kind: z.enum(["living", "bedroom", "kitchen", "bathroom", "hall", "other"]),
  contour: ring,
  bbox: z.object({ x: num, y: num, w: num.positive(), d: num.positive() }),
  /** площадь для показа: напечатанная на листе, если есть и годна (флаг `area_from_label`), иначе по контуру */
  areaM2: num.nonnegative(),
  /** площадь по контуру, когда показана подпись листа (`tools/floorplan/pipeline.py:area_shown`, T-20261111-12) */
  areaContourM2: num.nonnegative().optional(),
  dims: z.object({ w: num.positive(), d: num.positive(), src: z.enum(["plan", "listing"]) }).optional(),
  flags,
  /** «~» у примерной площади (T-20261212-24, `tools/floorplan/etazhi/ploshchadi_primernye.py:pometit_v_result`, выключатель `metka_v_itoge`):
   *  комнате без напечатанной площади / с оценкой нейросети — `area_approx: true`, `area_by` — «код» | «нейросеть» | «из общей» (поделена из общей площади человека, «~» остаётся) | «человек» */
  area_approx: z.boolean().optional(),
  area_by: z.string().max(20).optional(),
}).refine((r) => {
  // bbox — проекция контура (как `contracts/apartment.ts:room`): T5 возьмёт комнату без пересчёта
  const xs = r.contour.map((p) => p[0]), ys = r.contour.map((p) => p[1]);
  return Math.abs(Math.min(...xs) - r.bbox.x) < 1 && Math.abs(Math.min(...ys) - r.bbox.y) < 1 &&
    Math.abs(Math.max(...xs) - (r.bbox.x + r.bbox.w)) < 1 && Math.abs(Math.max(...ys) - (r.bbox.y + r.bbox.d)) < 1;
}, { message: "bbox must be the projection of contour" });

const panel = z.object({
  id: z.string().min(1).max(40),
  title: z.string().max(120),
  rooms: z.array(room).max(80),
  walls: z.array(z.object({ z0: num, z1: num, polys: z.array(z.object({ outer: ring, holes: z.array(ring).max(200) })).max(400) })).max(20),
  /** `leaves: 2` — у наружной двери на листе пара дуг (французская/патио, `tools/floorplan/bench.py:TWO_ARCS`, T-20261112-48):
   *  тур рисует её двустворчатой при любой ширине (`tools/scout/trial_room.py:_place_opening`); нет поля — одна створка */
  /** `arc` — у внутренней двери: есть ли на листе дуга или полотно (`tools/floorplan/bench.py:INNER_ARC`, T-20261112-51/2). `false` —
   *  открытый проход: сборщик не ставит там ни стены, ни портала, план тура не рисует границу (`trial_room.py:_place_opening`); нет поля —
   *  не мерили (результаты до T-51/2), прежнее правило ширины.
   *  `swing` — как открывается дверь (T-20261202-1, замечание владельца 9000008; `tools/floorplan/etazhi/proemy_lista.py:v_result`): `n` — единичный вектор в сторону, куда уходит
   *  створка (кадр панели, y вниз), `h` — петля, см (нет — петлю выбирает расстановка). Сторона — с листа (дуга ясная) или по правилу: входная наружу, внутренняя в коридор,
   *  в комнату — только если в коридоре створке не хватает места. Тур (`trial_room._swing_of`) кладёт её в `into` / `hinge` проёма комнаты. Нет поля — как раньше (створка внутрь). */
  openings: z.array(z.object({
    kind: z.enum(["door", "window", "opening"]), c: pt, widthCm: num.positive(), exterior: z.boolean(), leaves: z.literal(2).optional(),
    arc: z.boolean().optional(),
    swing: z.object({ n: pt, h: pt.optional() }).optional(),
  })).max(400),
  /** рамка панели в пикселях листа разбора (T-20261112-52, `tools/floorplan/pipeline.py:sheet_frame`): точка листа = (x0, y0) + см × pxPerCm;
   *  по ней страница кладёт вырез чертежа (`source.preview`) в ту же раскладку, что наш план. Старые результаты — без неё */
  sheet: z.object({ x0: num, y0: num, pxPerCm: num.positive(),
    /** найденное положение плана на листе (шаг 1 /try, поиск формы взят; T-20261202-6, `plan_to_result.py:sheet_h`): гомография 3×3 по строкам «см панели → пиксель ИСХОДНОГО листа»
     *  (h[8] = 1); вид «Наложение» рисует план по ней. Нет поля — по рамке x0/y0/pxPerCm, как раньше. */
    h: z.array(num).length(9).optional() }).optional(),
  /** оси стен плана для 3D (А3 «толщина как у нейросети», `tools/floorplan/etazhi/plan_to_result.py:wall_axis`, читает `tools/scout/trial_walls.py`): отрезок a→b, см листа;
   *  `t` — толщина агента (у стены фасада — толщина фасада, `fa`; Z66), `tp`/`ok` — по пикселям листа (нет поля — не мерили / ступень выключена). Старые результаты — без поля: комната как была */
  wallAxes: z.array(z.object({ a: pt, b: pt, ext: z.boolean(), t: num.positive().optional(), tp: num.positive().optional(), ok: z.boolean().optional(), fa: z.boolean().optional() })).max(1500).optional(),
  /** мебель из ответа нейросети коробками (`tools/floorplan/korobki.py`, план serye-korobki-01; есть только при включённом `try-korobki.json`): центр `c`, ширина `w`,
   *  глубина `d`, высота `h` — см листа, `rot` — градусы по часовой; `goods` — в каталоге есть товар такой роли; `ru`/`en` — подпись; `flat` — ковёр */
  furniture: z.array(z.object({ type: z.string().min(1).max(60), c: pt, w: num.positive(), d: num.positive(), rot: num, h: num.positive(), goods: z.boolean(),
    ru: z.string().max(60), en: z.string().max(60), flat: z.boolean().optional() })).max(200).optional(),
});
const pxRect = z.tuple([z.number().int().nonnegative(), z.number().int().nonnegative(), z.number().int().positive(), z.number().int().positive()]);
/** Превью чертежа для агента (T-20261112-52, `tools/floorplan/source_preview.py`): картинка `<id>.src.webp` w×h, в ней по вырезу на панель —
 *  `sheet` (пиксели листа разбора) и `at` (пиксели картинки). Сама картинка — только агенту по ключу (`lib/trial/tour-source.ts`). */
const sourcePreview = z.object({
  w: z.number().int().positive().max(4000),
  h: z.number().int().positive().max(4000),
  crops: z.array(z.object({ panel: z.string().min(1).max(40), sheet: pxRect, at: pxRect })).min(1).max(6),
});

/** Сверка площади этажа с напечатанной на листе (T-20261116-60, «тень»: только запись, на показ и флаги комнат не влияет;
 *  `tools/floorplan/area_checks.py`). `printedM2` — как напечатано; `reconstructedM2` — в той же мере (`measure`: `gia` — GIA панели,
 *  `rooms` — сумма геометрических площадей комнат; `unknown` — не сверялось); `scaleDelta` = √(получено / напечатано) − 1;
 *  `association` — как площадь привязана к рисунку (`title` — точный заголовок, `title_in_label` — заголовок внутри подписи,
 *  `single` — единственная площадь и единственный рисунок, `group` — «House»/«Outbuildings», `none` — не привязана);
 *  `note` — почему статус не выше `inconclusive`. */
const areaCheck = z.object({
  scope: z.enum(["panel", "group", "sheet"]),
  panelIds: z.array(z.string().min(1).max(40)).max(6),
  status: z.enum(["ok", "mismatch", "inconclusive"]),
  printedM2: num.positive(),
  reconstructedM2: num.nonnegative().optional(),
  measure: z.enum(["gia", "rooms", "unknown"]),
  scaleDelta: num.optional(),
  label: z.string().max(120),
  association: z.enum(["title", "title_in_label", "single", "group", "none"]),
  note: z.string().max(60).optional(),
});

/** Задание модели, как оно ушло (T-try-S3 ч.2, служебные кнопки владельца; `db/init/052-trial-zadaniya.sql`): шаг — `labels` (Gemini, таблица комнат),
 *  `uluchsh` (УСТАРЕЛО: улучшатель плохого листа убран 17.12.2026; значение читается только из уже сохранённых результатов), `reader` (Opus, чтение плана); версия и начало md5 текста.
 *  Воркер кладёт список в `komnaty.doc.zadaniya` и `etazhi.zadaniya`; сервер вынимает его при приёме и хранит отдельно — публичные ответы текстов
 *  не несут, владельцу они отдаются по `?o=`. */
export const TRIAL_ZADANIE_MAX = 40_000;
export const trialZadanieShag = z.enum(["labels", "uluchsh", "reader"]);
export const trialZadanie = z.object({
  shag: trialZadanieShag,
  nazvanie: z.string().max(80),
  model: z.string().max(60),
  versiya: z.string().max(60),
  md5: z.string().regex(/^[0-9a-f]{8}$/),
  text: z.string().max(TRIAL_ZADANIE_MAX),
});
export const trialZadaniya = z.array(trialZadanie).max(4);
export type TrialZadanie = z.infer<typeof trialZadanie>;
/** Страница владельца → сервер: комментарий к шагу с моделью (`learn` с этим шагом). */
export const trialStepCommentIn = z.object({ shag: z.enum(["labels", "reader"]), comment: z.string().trim().min(1).max(2000) });

/** Строка итога чтения путём Этажей (T-try-etazhi-1, ADR-0498; `tools/floorplan/try_etazhi.py:build_result`): чем прочитано и что сказал сторож
 *  бытовыми словами. Есть только у результата с `TRIAL_READER=etazhi`; прежний путь поля не пишет. Из результата её берёт и отметка владельца
 *  (`lib/trial/repo-marks.ts`) — на сервере, не из тела запроса. */
export const etazhiBlock = z.object({
  reader: z.literal("etazhi"),
  /** снимок кода чтения: имя папки (`20261128-0400`), sha256 его SHA256SUMS, дата для человека */
  snapshot: z.object({ name: z.string().min(1).max(40), sha256: z.string().regex(/^[0-9a-f]{64}$/), date: z.string().max(60) }),
  /** площади таблицы Э2 на момент «Далее» (T-pravila-98-dobavki, (в)): по ним Э4 серым отмечает расхождение с контуром плана; нет поля — серого нет */
  tablica: z.object({
    obshchaya: num.positive().nullable(),
    komnaty: z.array(z.object({ n: z.number().int().nonnegative(), name: z.string().max(80), m2: num.positive() })).max(60),
  }).optional(),
  /** итог сторожа: `ready` — «проверено», `partial` — частично, `fix` — «на правку», `refused` — не прочитано */
  verdict: z.enum(["ready", "partial", "fix", "refused"]),
  verdictText: z.string().max(400),
  rules: z.array(z.object({ code: z.string().max(12), text: z.string().max(200) })).max(12),
  scale: z.object({ status: z.enum(["area", "not_verified"]), lin: num.nullable() }),
  /** начало sha256 листа задания (16 знаков) */
  sheetSha: z.string().regex(/^[0-9a-f]{16}$/),
  readAt: z.string().max(40),
  /** УСТАРЕЛО: улучшатель плохих фото убран 17.12.2026; поле читается только из уже сохранённых результатов (совместимость), новые его не пишут и страница не показывает. */
  uluchshenie: z.object({
    chitali: z.enum(["ishodnik", "ishodnik+uluchshennoe"]),
    /** почему только исходник: `chertezh|oshibka|potolok|limit|vremya|vyklyuchen|net_zapuska|ne_plohoj|net_snimka` */
    why: z.string().max(24).optional(),
    text: z.string().max(200).optional(),
    /** версия задания улучшателю и начало его md5 — `A9d`, `6936f23d` */
    versiya: z.string().max(16),
    md5: z.string().regex(/^[0-9a-f]{8}$/).optional(),
    W: z.number().int().positive().optional(),
    H: z.number().int().positive().optional(),
    /** снимок читателя П (имя папки), строка Б и строка «Общая площадь квартиры: X м²», как ушли читателю/улучшателю */
    snapshotP: z.string().max(60).optional(),
    stroka: z.string().max(1500).optional(),
    ploshchad: z.string().max(80).optional(),
    shemaSha: z.string().regex(/^[0-9a-f]{16}$/).optional(),
  }).optional(),
  /** уровень размышления агента-чертёжника и почему (T-20261130-effort-po-kachestvu, TG 2647/2648): вердикт OpenCV листа (`плохой|граница|хороший|нет`) → уровень по правилу;
   *  служебная строка страницы проверки. `istochnik`: `pravilo|env|net_ocenki|umolchanie`; `perekryto` — значение TRIAL_AGENT_EFFORT, которое правило перекрыло. Нет поля — агента не было. */
  effort: z.object({
    kachestvo: z.string().min(1).max(12),
    prichina: z.string().max(60),
    effort: z.enum(["low", "medium", "high", "xhigh", "max"]),
    istochnik: z.string().min(1).max(16),
    perekryto: z.string().max(12).optional(),
  }).optional(),
  /** задания Gemini/Opus (владельцу): сервер вынимает при приёме результата, в сохранённом результате поля нет */
  zadaniya: trialZadaniya.optional(),
  /** лист ДЛЯ МОДЕЛИ-рисующего (T-20261130-risuyushchij-v5, TG 2671/2680): что сделали с байтами картинки, уходящей агенту; служебная строка страницы проверки.
   *  `pochemu`: `maloe` (длинная сторона меньше порога — правило длинной стороны) | `prokhody` (узкие проходы между стенами) | `ne_trogali`; `maska`: `ok` | `pusta`
   *  (маски стен нет — проходы не мерили) | `vyklyuchena`. `p10*` — 10-й процентиль зазоров между стенами, точки (до/после увеличения); нет — не мерили. Нет поля — агента не было
   *  или раннер снимка прежний (картинка уходила как есть). */
  lista: z.object({
    razmerDo: z.array(z.number().int().positive()).length(2),
    razmerPosle: z.array(z.number().int().positive()).length(2),
    k: z.number().positive().max(8),
    pochemu: z.enum(["maloe", "prokhody", "ne_trogali"]),
    maska: z.enum(["ok", "pusta", "vyklyuchena"]),
    p10Do: z.number().nonnegative().nullable(),
    p10Posle: z.number().nonnegative().nullable(),
    kontrast: z.boolean(),
  }).optional(),
  /** что код ИСПРАВИЛ в плане для 3D (T-20261130-dver-balkona, владелец TG 2730/2732: «автоматом исправлять если косяк и на служебной писать»); служебная строка «Исправлено кодом».
   *  `chto`: `dver_balkona` — у балкона/лоджии не было двери, код поставил её (`storona`: справа/слева от окна — взгляд из комнаты на балкон, либо посередине стены, когда окна рядом нет);
   *  `komnata` — имя балкона/лоджии. Нет поля — код ничего не исправлял (или раннер прежний). */
  ispravleno: z.array(z.object({
    chto: z.enum(["dver_balkona"]),
    storona: z.enum(["right", "left", "middle"]),
    komnata: z.string().max(80).optional(),
  })).max(16).optional(),
  /** целостность плана перед 3D (T-20261130-celostnost-plana, владелец TG 2857, совет 132); служебная строка «Целостность плана: …» — НЕ звонок сторожа, НЕ отказ, на вердикт не влияет.
   *  `kod`: `nalozhenie` (комнаты налезают), `samoperesechenie` (контур комнаты самопересекается), `proyom_za_stenoj` (проём вылез за конец своей стены), `dver_v_pustotu` (дверь не между
   *  двумя комнатами — комнаты за ней нет в плане), `proyomy_nalezayut` (два проёма одной стены налезают), `kontur_ne_zamknut` (наружные стены не замыкают контур), журнал выбросов сборки (ADR-0569, п.2): `komnata_otbroshena` (комната без контура в 3D не вошла — план «частично»), `proyom_otbroshen` (проём без своей стены). `n` — сколько случаев;
   *  `komnaty` — имена (нет поля — перечня нет: лист «не легло» или вид без комнат); `steny` — только у `kontur_ne_zamknut`: id внутренних стен у внешней границы («наружная названа
   *  внутренней»), только справка. Нет поля — всё в порядке, проверка выключена или раннер прежний. */
  celostnost: z.array(z.object({
    kod: z.enum(["nalozhenie", "samoperesechenie", "proyom_za_stenoj", "dver_v_pustotu", "proyomy_nalezayut", "kontur_ne_zamknut", "komnata_otbroshena", "proyom_otbroshen"]),
    n: z.number().int().min(1).max(999),
    komnaty: z.array(z.string().max(80)).max(8).optional(),
    steny: z.array(z.string().max(80)).max(16).optional(),
  })).max(8).optional(),
  /** признак листа «изгиб» (владелец TG 3149, T-20261201-razmytaya-polosa: изгиб страницы не лечим, нужна автоматическая детекция): `sten` — стен, легших в подтяжке
   *  только по кускам, `progibCm` — наибольший прогиб дуги у них, см, `est` — изгиб по порогам `etazhi/rules/podtyazhka.json` (izgib_*). Служебное поле, текста
   *  человеку нет (подсказку «план нужен ровный» — после макета владельцу). `soosnye*` — второй признак «соосные разошлись»: стены одной прямой Клода, обе
   *  найденные на листе, после подтяжки на разных параллелях/углах — наибольшее расхождение, см, пар больше порога, пара стен с наибольшим, итог по порогу.
   *  Каждая часть — своим выключателем (`izgib_lista`, `izgib_soosnye`): выключенной части полей нет. Нет поля — подтяжка выключена, оба признака выключены или раннер прежний. */
  izgib: z.object({
    sten: z.number().int().nonnegative().max(999).optional(),
    progibCm: z.number().nonnegative().max(1000).optional(),
    est: z.boolean().optional(),
    soosnyeCm: z.number().nonnegative().max(10000).optional(),
    soosnyePary: z.number().int().nonnegative().max(9999).optional(),
    soosnyeSteny: z.array(z.string().max(80)).max(2).optional(),
    soosnyeEst: z.boolean().optional(),
  }).optional(),
  /** второй проход «Claude рисует план заново» (T-20261205-27, владелец TG 5491/5492; `tools/floorplan/try_vtoroj_prohod.py`, выключатель `tools/scout/rules/try-vtoroj-prohod.json`):
   *  служебная строка «был ли второй проход, почему заменён/не заменён». `byl` — Claude звали; `itog`: `zamenen` (новый план взят) | `ostavlen` (остался первый) | `ne_nuzhen` (план хороший / лист 3D);
   *  `oblast`: `ves_list` | `ramka`; `proverki` — правило замены по пунктам. Нет поля — выкл или раннер прежний. */
  vtorojProhod: z.object({
    byl: z.boolean().optional(),
    itog: z.enum(["zamenen", "ostavlen", "ne_nuzhen"]),
    pochemu: z.string().max(300),
    sec: z.number().nonnegative().max(100000).optional(),
    oblast: z.enum(["ves_list", "ramka"]).optional(),
    /** строка объявления в задании Claude: stroka — добавлена ли (нужны комнатность И общая площадь), pochemu — почему нет */
    obyavlenie: z.object({ stroka: z.boolean(), pochemu: z.string().max(200) }).optional(),
    proverki: z.array(z.object({ kod: z.string().max(40), ok: z.boolean(), tekst: z.string().max(200) })).max(12).optional(),
  }).optional(),
});

export type EtazhiBlock = z.infer<typeof etazhiBlock>;

export const floorplanResult = z.object({
  version: z.literal(1),
  units: z.literal("cm"),
  source: z.object({
    mime: z.enum(["image/jpeg", "image/png", "image/webp", "image/avif", "application/pdf"]),
    pages: z.number().int().min(1),
    usedPages: z.number().int().min(1),
    imageW: z.number().int().positive(),
    imageH: z.number().int().positive(),
    preview: sourcePreview.optional(),
  }),
  scale: z.object({
    /** опоры по порядку: подписи плана → размеры текстом → общая площадь (`area`, размеры примерные) → толщина стены */
    status: z.enum(["verified", "listing", "area", "not_verified"]),
    ppm: num.positive().nullable(),
    inliers: z.number().int().nonnegative(),
    n: z.number().int().nonnegative(),
    /** общая площадь, если найдена (у `area` — опора масштаба, иначе сверка): м² и откуда — текст, лист или оба */
    areaM2: num.positive().optional(),
    areaSrc: z.enum(["text", "sheet", "both", "person"]).optional(),   // person — «со слов человека» (try-ploshchadi-01), отдельно от подписей листа
    /** «погрешность планировки» (T-20261130-nalozhenie-sluzh, путь Этажей): площадь, начерченная ВНУТРИ стен (`drawnM2`, м²), против опоры `areaM2`; `devPct` — доля
     *  со знаком, целые % (начерчено больше → плюс); `tier` — ступень по `tools/floorplan/try_scale_rules.json` (≤ 5 % confirmed, до 15 % approx, больше off). Нет поля — старое задание. */
    devPct: z.number().int().min(-100).max(10000).optional(),
    drawnM2: num.positive().optional(),
    tier: z.enum(["confirmed", "approx", "off"]).optional(),
  }),
  panels: z.array(panel).min(1).max(6),   // T-27/2: 4 → 6 (Nethercote: дом, постройки, 1-й, 2-й этаж, подвал)
  /** высота потолков из текста объявления, см (T-20261110-38: «Высота потолков 3,1 м»); нет — тур берёт 270 */
  ceilingCm: num.min(220).max(500).optional(),
  /** сверка площади каждого этажа с напечатанной (T-20261116-60); нет площадей на листе — поля нет */
  areaChecks: z.array(areaCheck).max(20).optional(),
  /** чтение путём Этажей (T-try-etazhi-1): строка итога для страницы проверки владельца; нет поля — прежний путь */
  etazhi: etazhiBlock.optional(),
  flags,
  timings: z.record(z.string().max(40), num.nonnegative()),
  costUsd: num.nonnegative(),
});
export type FloorplanResult = z.infer<typeof floorplanResult>;

// ── Тела ручек воркера DEV (Bearer TRIAL_WORKER_TOKEN) ─────────────────────────────────────────────
const workerId = z.string().regex(/^[A-Za-z0-9_.:-]{1,64}$/);
const lease = { id: z.string(), attempt: z.number().int().positive(), leaseToken: z.string().min(16).max(64) };
const spent = z.number().nonnegative().max(100).optional();

export const trialClaimIn = z.object({
  workerId,
  /** случайный номер ЭТОГО запуска воркера (Z101): при `TRIAL_WORKER_SINGLE=1` второй живой запуск с тем же `workerId` получает 409. */
  instance: z.string().regex(/^[A-Za-z0-9_-]{8,64}$/).optional(),
  version: z.string().max(64).optional(),
  /** true — воркер сам себя притормозил: только отметиться «жив», задание не брать. */
  paused: z.boolean().optional(),
  /** почему притормозил (T-try-etazhi-1): `etazhi_queue_busy: …` — потолок прогонов/страж недели; страница говорит «очередь занята, результат позже» */
  pauseReason: z.string().max(200).optional(),
  /** true — воркер умеет пересборки «Обустроить» (`rebuild` в ответе); старый воркер их не получает. */
  rebuilds: z.boolean().optional(),
  /** true — воркер умеет и пересборки по тексту агента (`kind: "listing"`); без этого такие строки ему не отдаются. */
  listing: z.boolean().optional(),
  /** true — воркер умеет правки комнат (`kind: "edit"` и `edits` в каждой пересборке); без этого строки `edit` ему не отдаются. */
  edit: z.boolean().optional(),
  /** true — воркер умеет «перечитать планировку» (`kind: "reparse"`, оператор; T-20261111-02); без этого такие строки ему не отдаются. */
  reparse: z.boolean().optional(),
  /** true — воркер умеет ФОНОВУЮ пересборку по «Сохранить» (`fon` в ответе, Z30 Ф8): без этого такие строки `edit` ему не отдаются (старый воркер собрал бы версию без мебели). */
  fon: z.boolean().optional(),
  /** true — воркер умеет «Поправить рамкой» (`kind: "oblast"`, Z44 К10); без этого такие строки ему не отдаются. Независимо от `edit`. */
  oblast: z.boolean().optional(),
  /** "partner" — воркер заданий партнёров API (`lib/partner-api/lane.ts`, имя `papi-…`): берёт только их, без пересборок; при выключенном API — заданий нет. */
  lane: z.enum(["partner", "reserve"]).optional(),
});
/** Аренда пересборки: `id` — id строки `trial_rebuilds` (не задания). */
export const trialRebuildLeaseIn = z.object({ ...lease, spentUsd: spent, progress: trialRebuildProgressIn.optional() });
export const trialRebuildFailIn = z.object({
  ...lease, code: trialRebuildFailCode, retryable: z.boolean(), detail: z.string().max(2000).optional(), spentUsd: spent,
});
export type TrialRebuildLease = Pick<z.infer<typeof trialRebuildLeaseIn>, "id" | "attempt" | "leaseToken">;
export type TrialRebuildFailIn = z.infer<typeof trialRebuildFailIn>;

/** Что получает воркер при claim пересборки: `rooms` — накопленные снятые комнаты задания вместе с этой пересборкой ("*" — все),
 *  `result` — сохранённый результат стен из Postgres (рабочие папки DEV чистятся по сроку). */
export type TrialRebuildClaimed = {
  id: string; jobId: string; attempt: number; leaseToken: string; leaseUntil: string; rooms: string[]; baseVersion: number;
  result: unknown;
  /** Кем поставлено само задание (`trial_jobs.by_machine`): true — наша машина по ключу, false — человек; автофото воркер заказывает только у человека. */
  byMachine: boolean;
  /** `listing` — пересборка по тексту агента: `listingText` — его текст (только воркеру), `baseVersion` — версия данных на момент claim. */
  kind: "furnish" | "listing" | "edit" | "reparse" | "oblast"; listingText?: string; inputMime?: string;
  /** `oblast` (Z44 К10): номер правки, рамки и версия, поверх которой правим; `baseVersion` не подменяется текущей — она та, что показана человеку. */
  oblast?: TrialOblastClaim;
  /** `listing` от человека («Спросить площади», try-ploshchadi-01): `listingText` — JSON чисел человека, не текст агента. */
  listingSource?: "person";
  /** `reparse` (оператор, T-20261111-02): `listingText` — ИСХОДНЫЙ текст объявления задания (может быть пустым), `bundle` — точные байты
   *  текущей версии данных страницы (`baseVersion`): сторож регресса сравнивает с ней новую страницу. */
  bundle?: string;
  /** Правки комнат задания (только воркеру, умеющему `edit`): накладываются на копию `result` перед любой сборкой. */
  edits?: TrialRoomEdit[];
  /** Окна и двери агента (тому же воркеру): накладываются после правок комнат. */
  openingEdits?: TrialOpeningEdit[];
  /** Только `reparse` (T-20261111-16/2): черновики, ни разу не подтверждённые, — в сборку не идут, их только переводят на новые номера. */
  draftEdits?: TrialRoomEdit[];
  draftOpeningEdits?: TrialOpeningEdit[];
  /** `edit` от «Подтвердить планировку» (T-20261111-16): пересобрать и без правленых комнат (пересчёт фото-права), не `no_match`. */
  confirm?: boolean;
  /** `edit` ФОНОВЫЙ по «Сохранить» (Z30 Ф8, `lib/trial/fon-save.ts`): `edits`/`openingEdits` — подтверждённые правки вместе с черновиками; собирается как подтверждение (мебель), но
   *  подтверждением не считается: ворота клиента не открывает, черновики не подтверждает, автофото не ставит. */
  fon?: boolean;
};
export const READ_SOURCES = ["subscription", "api", "api_home_down", "record", "cache"] as const;
export const trialReadSource = z.enum(READ_SOURCES);
export type TrialReadSource = z.infer<typeof trialReadSource>;
/** Источники, где было настоящее чтение (списание пакета). Остальные — запись и кэш — не списываются. */
export const REAL_READ_SOURCES: readonly TrialReadSource[] = ["subscription", "api", "api_home_down"];
export const trialHeartbeatIn =z.object({ ...lease, stage: trialStage, spentUsd: spent });
export const trialResultIn = z.object({
  ...lease, result: z.unknown(), spentUsd: spent,
  /** Z152: только воркер партнёров с мебелью в туре. `false` — тур собран без мебели: задание `done`, но планировка партнёру ВОЗВРАЩАЕТСЯ (в журнале refund, не charge;
   *  владелец TG 6329 ❓42). Нет поля — мебель не подтверждена: тоже refund (Z152-n1, 30.12: списание только при `furniture: true`). Хранится как `error_code = 'no_furniture'` у done-задания (миграции нет; публичный вид кода у done не показывает). */
  furniture: z.boolean().optional(),
  /** Z195-Э2 (владелец TG 611): откуда ответ. Настоящее чтение — подписка / API / «дом не отвечает → API»: пакет партнёра списывается. Запись стенда и кэш того же листа — НЕ чтение:
   *  резерв возвращается (refund, причина в журнале). Нет поля — чтение считается настоящим (списание решает отметка мебели, Z152-n1). Список закрыт: опечатка воркера не должна молча давать бесплатное чтение. */
  readSource: trialReadSource.optional(),
});
export const trialFailIn = z.object({
  ...lease, code: trialFailCode, retryable: z.boolean(), detail: z.string().max(2000).optional(), spentUsd: spent,
  /** Через сколько секунд снова отдавать задание (для `retryable`); по умолчанию 30. */
  retryAfterSec: z.number().int().min(1).max(3600).optional(),
});
export type TrialHeartbeatIn = z.infer<typeof trialHeartbeatIn>;
export type TrialFailIn = z.infer<typeof trialFailIn>;

/** Что получает воркер при claim. */
export type TrialClaimed = {
  id: string; kind: string; attempt: number; leaseToken: string; leaseUntil: string;
  inputMime: string; inputBytes: number; inputHash: string | null; listingText: string | null; budgetUsd: number;
  /** true — задание поставила наша машина по ключу (сотня, замерщик, тесты); false — человек. Воркер заказывает автофото только у человека. */
  byMachine: boolean;
  /** true — задание партнёра API (`trial_jobs.partner_id`): «не план» — одним голосом Gemini и сразу `not_plan`, экрана Э2 и отказа нет (TG 4851).
   *  Поле есть только при включённом API (`lib/partner-api/switch.ts`); выключен — ответ claim как на origin/main (тест «/try как было»). */
  partner?: boolean;
  /** Z195-Э1: режим задания и ВОЗРАСТ — по ним вызывальщик чтения дома решает «подписка / ждать / API» (`lib/trial/vyzyvalshchik.ts`, `tools/floorplan/vyzyvalshchik.py`).
   *  Поле есть только при включённом API (как `partner`); выключен — ответ claim как на origin/main. */
  vyzov?: { speed: "online" | "queue" | "human"; ageSec: number; startedAgoSec: number | null; apiInSec: number; failInSec: number | null };
};

// ── Отметка владельца к заданию (T-try-etazhi-1): «можно строить» / «нужна правка» + комментарий; только по ссылке владельца (`lib/trial/owner-key.ts`) ──
// `learn` — «Комментарий для обучения» со страницы итога Э4 (план try-skvoznoy-02, С1; `db/init/041-trial-owner-marks-learn.sql` — ОДНИМ выкладыванием с этим списком)
export const trialMarkKind = z.enum(["build", "fix", "learn"]);
export const TRIAL_MARK_COMMENT_MAX = 2000;
export const trialMarkIn = z.object({ mark: trialMarkKind, comment: z.string().max(TRIAL_MARK_COMMENT_MAX).default("") })
  .refine((b) => b.mark !== "learn" || b.comment.trim().length > 0, { message: "learn needs a comment", path: ["comment"] });
/** Строка отметки для страницы и воркера (журнал владельца на DEV). Поля читателя взяты сервером из результата задания. */
export const trialMarkRow = z.object({
  id: z.number().int().positive(), jobId: z.string(), mark: trialMarkKind, comment: z.string(), createdAt: z.string(),
  sheetSha: z.string(), reader: z.string(), snapshot: z.string().nullable(), snapshotSha: z.string().nullable(),
  verdict: z.string().nullable(), rules: z.array(z.object({ code: z.string(), text: z.string() })),
  /** номер записи прогона — `generation_runs.seq` (= `trial_jobs.trace_seq`, `traceRunId` статуса, `/trace N`); нет — строка журнала без номера */
  traceRunId: z.number().int().positive().nullable().optional(),
});
export type TrialMarkRow = z.infer<typeof trialMarkRow>;
export type TrialMarkKind = z.infer<typeof trialMarkKind>;
/** Воркер подтверждает: эти отметки записаны в журнал владельца. */
export const trialMarksAckIn = z.object({ ids: z.array(z.number().int().positive()).min(1).max(100) });

// ── С1 /try (план try-skvoznoy-02): экран Э2 «таблица комнат» ждёт «Далее»; запись шагов задания в generation_runs/steps ──
/** Клетка таблицы: число (м или м²), жёлтая ли и почему (слова — из `tools/floorplan/komnaty_rules.json`), откуда число. */
const komnatyCell = z.object({
  v: z.number().finite().nullable(),
  yellow: z.boolean(),
  why: z.string().max(300).nullable(),
  /** `opisanie` — из текста описания объявления (выше листа), `listing` — характеристики карточки / текст объявления (ниже листа), TG 2357. */
  src: z.enum(["ruki", "person", "opisanie", "plan", "listing", "calc"]).nullable(),
});
export const KOMNATY_POLYA = ["dlina", "shirina", "ploshchad"] as const;
const komnatyM2 = z.number().positive().max(10_000).nullable();
/** «Взято с сайта» (T-try-imya-fajla, TG 2247/2267): в тексте объявления — ссылка Этажей (страница подставляет её по имени файла, человек может
 *  вставить сам), объявление найдено в наших index.csv (`tools/floorplan/etazhi/s_sajta.py`) — его числа ушли в таблицу как текст объявления.
 *  Ссылка — только https. Нет — строки под таблицей нет. `total/living/kitchen` — характеристики карточки; `opisanie` — числа из текста
 *  описания (помещение, м²; владелец TG 2357: описание главнее листа, характеристики ниже) — строка говорит, откуда число. */
export const trialKomnatySajt = z.object({
  url: z.string().max(300).regex(/^https:\/\/[^\s"'<>]+$/).nullable(),
  rooms: z.number().int().positive().max(50).nullable(),
  total: komnatyM2, living: komnatyM2, kitchen: komnatyM2,
  opisanie: z.array(z.object({ name: z.string().min(1).max(60), v: z.number().positive().max(10_000) })).max(12).optional(),
});
export type TrialKomnatySajt = z.infer<typeof trialKomnatySajt>;
/** Документ экрана Э2 (`komnaty_tablica.ekran`, v=1): заголовок и столбцы по TG 1965, строка на комнату, общая (всегда жёлтая), переспросы строкой;
 *  `sajt` дописывает воркер (`worker.py:send_komnaty`), когда числа взяты с сайта по ссылке Этажей в тексте объявления. */
const komnatyEkran = z.object({
  v: z.literal(1),
  title: z.array(z.string().max(200)).max(4),
  cols: z.array(z.string().max(40)).max(4),
  note: z.string().max(300).nullable(),
  empty: z.string().max(300).nullable(),
  rows: z.array(z.object({
    n: z.number().int().nonnegative(), name: z.string().max(120), outside: z.boolean(),
    cells: z.object({ dlina: komnatyCell, shirina: komnatyCell, ploshchad: komnatyCell }),
    /** T-gemini-labels8b: номер квартиры листа, к которой относится строка (Gemini labels8b `apt`); нет — строка не с листа или старый ответ */
    apt: z.number().int().min(1).max(20).optional(),
    /** T-nomera-komnat (совет 96 ❓2): номер комнаты — с листа или наш свободный (`etazhi/nomera.sobrat`), он же в `name` («Кухня 5»);
     *  `pt` — точка подписи на листе (сетка 0–1000), там кружок с номером. Нет — строка не с листа или старый воркер. */
    metka: z.string().min(1).max(8).optional(),
    pt: z.tuple([z.number().min(0).max(1000), z.number().min(0).max(1000)]).optional(),
    /** Место кружка (та же сетка): внутри комнаты подписи, от стены не ближе радиуса (`etazhi/kruzhki.py`, директор router 30.11). Нет — сама `pt`. */
    kr: z.tuple([z.number().min(0).max(1000), z.number().min(0).max(1000)]).optional(),
  })).max(60),
  total: z.object({ name: z.string().max(120), cell: komnatyCell, living: z.number().finite().nullable() }),
  asks: z.array(z.string().max(300)).max(20),
  /** Gemini нашёл ≥ 2 целых квартир и ни одна не выделена (`komnaty_tablica.ekran`, поле `apartments` ответа labels8b; T-pravila-98-dobavki): под таблицей
   *  строка-просьба и поле комментария «как найти вашу» (слова — `lib/trial/i18n.ts` komnaty.manyApts). Нет поля — не показываем. */
  manyApts: z.boolean().optional(),
  sajt: trialKomnatySajt.nullable().optional(),
  /** Сверка с листом (OCR, только подсветка) ещё идёт в фоне — мягкая пометка над таблицей (`komnaty_rules.json:sverka_tekst`); null/нет — готово или не нужна. */
  sverka: z.string().max(300).nullable().optional(),
  /** T-try-ne-plan: «не план» (код листа И читатель) — вместо таблицы экран отказа; слова — `lib/trial/i18n.ts`, здесь только путь решения (для журнала). */
  refusal: z.object({ put: z.string().max(40) }).nullable().optional(),
  /** T-gemini-labels8b (ответ 98б): сколько целых квартир на листе (Gemini labels8b `apartments`; старый ответ — 1). ≥ 2 — страница пишет «несколько квартир». */
  apartments: z.number().int().min(1).max(20).optional(),
});
/** Квартир на листе, между которыми человек выбирает на Э2 (`kvartira-vybor.json: variantov_max`); больше — только строка «несколько квартир». */
export const KOMNATY_KVARTIR_MAX = 4;
const kvartiraNomer = z.number().int().min(1).max(20);
export const trialKomnatyDoc = komnatyEkran.extend({
  /** Совет 106 § 3.4: на листе 2–4 целых квартиры — экран КАЖДОЙ (`try_etazhi.s_variantami`; та же сборка, без новых вызовов модели), `summa` — сумма
   *  комнат по листу, м². Страница переключает их без ожидания; номера строк `n` — внутри своей квартиры. Нет — переключателя нет. */
  kvartiry: z.array(z.object({ apt: kvartiraNomer, summa: z.number().nonnegative().max(10_000).nullable(), doc: komnatyEkran }))
    .min(2).max(KOMNATY_KVARTIR_MAX).optional(),
  /** Квартира, взятая по умолчанию (её экран — сам документ): ближе к общей из объявления (`try_etazhi.odna_kvartira`). */
  kvartira: kvartiraNomer.optional(),
  /** Ни одна квартира не совпала с общей из объявления (`kvartira-vybor.json: sovpadenie_dolya`, директор 29.11): по умолчанию не выбрано, `kvartira`
   *  нет; страница просит выбрать, «Далее» без `kvartira` — 422 `need_kvartira`. Только вместе с `kvartiry`. */
  vyborNuzhen: z.literal(true).optional(),
  /** задание Gemini таблицы комнат (владельцу): сервер вынимает при приёме, в сохранённом документе поля нет (`repo-zadaniya.ts`) */
  zadaniya: trialZadaniya.optional(),
});
export type TrialKomnatyDoc = z.infer<typeof trialKomnatyDoc>;
export const TRIAL_KOMNATY_MAX_BYTES = 256 * 1024;
/** Воркер: таблица готова — задание встаёт ЖДАТЬ «Далее» (аренда снимается, попытка не тратится). */
export const trialWorkerKomnatyIn = z.object({ ...lease, doc: trialKomnatyDoc, spentUsd: spent });
/** Фоновая сверка OCR досчитала подсветку (T-try-bystro-tablica): тот же документ с жёлтыми «проверьте» — без аренды (задание уже ждёт «Далее»). */
export const trialWorkerKomnatySverkaIn = z.object({ id: lease.id, doc: trialKomnatyDoc });
/** Правка руками на Э2 (журнал было → стало): строка — `n` строки или «obshchaya» (общая, только площадь). Число — м / м², null — стёрто. */
export const trialKomnatyPravka = z.object({
  stroka: z.union([z.number().int().nonnegative(), z.literal("obshchaya")]),
  pole: z.enum(KOMNATY_POLYA),
  bylo: z.number().finite().nullable(),
  stalo: z.number().positive().max(10_000).nullable(),
  vremya: z.string().datetime(),
});
export type TrialKomnatyPravka = z.infer<typeof trialKomnatyPravka>;
/** Предел комментария человека на Э2 («как найти вашу квартиру»), знаков. */
export const KOMNATY_COMMENT_MAX = 1000;
/** «Далее» на Э2: `k` — ключ правки из ссылки загрузившего, `request_id` — повтор нажатия, `pravki` — можно пусто (ничего не меняли). */
export const trialKomnatyGoIn = z.object({
  k: z.string().regex(/^[A-Za-z0-9_-]{22}$/),
  request_id: z.string().regex(/^[A-Za-z0-9_-]{8,64}$/),
  pravki: z.array(trialKomnatyPravka).max(200).default([]),
  /** Комментарий человека (поле появляется при `manyApts`): дословно в приписку Opus, кодом не разбирается (98б § 5 п.1). */
  comment: z.string().trim().max(KOMNATY_COMMENT_MAX).optional(),
  /** Квартира, выбранная переключателем (есть у документа `kvartiry`): правки — к строкам её экрана, сборка строит её (`worker.py` → `komnaty-kvartira.txt`). */
  kvartira: kvartiraNomer.optional(),
});
export type TrialKomnatyGoIn = z.infer<typeof trialKomnatyGoIn>;
/** Шаг вызова модели — поля `generation_steps` (воркер собирает `tools/floorplan/try_trace.py`; ключей и картинок base64 там нет). */
const traceText = z.string().max(400_000).nullable().optional();
export const trialTraceStep = z.object({
  stepName: z.string().min(1).max(80), kind: z.enum(["vision", "image", "text"]), provider: z.string().min(1).max(80), model: z.string().min(1).max(120),
  promptId: z.string().max(120).nullable().optional(), promptVersion: z.string().max(120).nullable().optional(), promptText: traceText,
  params: z.record(z.string(), z.unknown()).nullable().optional(), inputText: traceText, outputText: traceText,
  status: z.enum(["ok", "error"]), errorKind: z.string().max(80).nullable().optional(), errorMessage: z.string().max(2000).nullable().optional(),
  latencyMs: z.number().int().nonnegative().nullable().optional(), costUsd: z.number().nonnegative().max(100).nullable().optional(),
  startedAt: z.string().datetime(), finishedAt: z.string().datetime().nullable().optional(),
});
export type TrialTraceStep = z.infer<typeof trialTraceStep>;
export const TRIAL_TRACE_MAX_BYTES = 2 * 1024 * 1024;
/** Воркер: шаги задания в конце (готово или сбой) — под ТЕКУЩЕЙ арендой; повтор той же аренды — тот же прогон. */
export const trialWorkerTraceIn = z.object({
  ...lease,
  status: z.enum(["ok", "error"]),
  error: z.string().max(2000).nullable().optional(),
  steps: z.array(trialTraceStep).max(200),
  meta: z.record(z.string(), z.unknown()).default({}),
});
export type TrialWorkerTraceIn = z.infer<typeof trialWorkerTraceIn>;
/** Что получает воркер при claim (С1): + таблица комнат — `go` с правками после «Далее», иначе null (задание с `wait` не отдаётся). */
export type TrialClaimedS1 = TrialClaimed & {
  komnaty: { state: "go" | null; pravki: TrialKomnatyPravka[]; comment?: string; kvartira?: number };
};
/** Вид страницы (С1): + экран Э2 (`wait` — таблица и «Далее», `go` — «Строим план») и номер записи шагов (`/trace N`, Э4). */
export const trialJobViewS1 = trialJobView.extend({
  // `shownAt` — таблица пришла и отдаётся человеку, `goAt` — «Далее»: ISO, пишутся один раз (T-try-taimer-2); у старых заданий null — страница считает паузу сама
  komnaty: z.object({ state: z.enum(["wait", "go"]), doc: trialKomnatyDoc.nullable(), shownAt: z.string().nullable().default(null), goAt: z.string().nullable().default(null),
    // `auto` — «Далее» нажала система (`komnaty-auto.ts`, TG 2333): человек таблицы не видел, страница не говорит «по вашей таблице»
    auto: z.boolean().default(false) })
    .nullable().default(null),
  traceRunId: z.number().int().positive().nullable().default(null),
});
export type TrialJobViewS1 = z.infer<typeof trialJobViewS1>;

// ── Плоский план Этажей (plan.v1 рисовальщика Planwalk, `<задание>/opus/plan-clean.json`) для кнопки «Посмотреть в 3D» на странице итога Э4 (С1) ──
// Воркер DEV шлёт `POST /api/trial/worker/<id>/plan` {id, plan}; владелец (ключ `o`) берёт `GET /api/trial/<id>/plan?o=` → просмотрщик `?plan=`.
/** Потолок плана: = `MAX_PLAN_CHARS` просмотрщика Planwalk (2 млн знаков). */
export const TRIAL_PLAN_MAX = 2_000_000;
/** Сервер проверяет только оболочку plan.v1 (версия и этажи); геометрию разбирает и проверяет сам просмотрщик. */
export const trialPlanV1 = z.looseObject({
  version: z.literal(1),
  levels: z.array(z.looseObject({ id: z.string().min(1).max(40), walls: z.array(z.unknown()).min(1) })).min(1).max(12),
});
export const trialPlanIn = z.object({ id: z.string().min(1).max(64), plan: trialPlanV1 });

// ── С4 (план try-skvoznoy-02; T-try-S4): правка окон и дверей ВЛАДЕЛЬЦЕМ на странице итога Э4 — ключ `o` в адресе, без ключа правки `k` ──
// `POST /api/trial/<id>/owner-opening-edit?o=` — те же правки, что у тура (`trialOpeningEditIn`), но каждое «Сохранить» — сразу пересборка (черновика нет);
// `GET` того же адреса — что рисовать: версия данных, панели плана (см листа), площади комнат из плана для 3D (одно число для 2D и 3D), ход пересборки.
/** «Сохранить» владельца: все правки одной панели плана разом. */
export const trialOwnerOpeningEditIn = trialOpeningEditIn.omit({ k: true, draft: true });
export type TrialOwnerOpeningEditIn = z.infer<typeof trialOwnerOpeningEditIn>;
/** План от воркера с меткой «с правками С4»: сервер меняет только текущий план для 3D, исходный (правки ложатся на него) остаётся.
 *  Z44: `version` — план версии после доработки рамкой: отдельный файл, текущий и исходный не трогает до «Принять». */
export const trialPlanUploadIn = trialPlanIn.extend({ edited: z.literal(true).optional(), version: z.number().int().min(1).max(999_999).optional() });
const ptCm = z.tuple([z.number().finite(), z.number().finite()]);
/** Панель плана для страницы: комнаты (id страницы, id плана, контур по осям стен, площадь из плана), стены плана (ось a→b, толщина, наружная) —
 *  на них же воркер кладёт проём в план для 3D (`plan_edits.py`), проёмы с ключами правки. Всё в см листа результата. */
export const trialOwnerPanel = z.object({
  id: z.string(),
  title: z.string().nullable(),
  sheet: z.object({ x0: z.number(), y0: z.number(), pxPerCm: z.number().positive(), h: z.array(z.number().finite()).length(9).optional() }).nullable(),
  rooms: z.array(z.object({ id: z.string(), srcId: z.string(), name: z.string(), contour: z.array(ptCm), areaM2: z.number().nullable() })),
  walls: z.array(z.object({ a: ptCm, b: ptCm, t: z.number().positive(), exterior: z.boolean() })),
  /** `swing` — как открывается дверь на листе или по правилу (T-20261202-1, ц4; `openings[].swing` результата, см. `trialResult` выше): `n` — единичный вектор в сторону створки, `h` — петля.
   *  Необязательно: старые задания без поля — 2D рисует по запасному правилу (`lib/trial/plan-edit.ts:doorArc`). */
  openings: z.array(z.object({ key: z.string(), kind: z.enum(["door", "window", "opening"]), c: ptCm, widthCm: z.number().positive(), exterior: z.boolean(),
    leaves: z.literal(2).optional(),                       // двустворчатая с листа — 2D рисует два полотна (T-20261208-13)
    swing: z.object({ n: ptCm, h: ptCm.optional() }).optional() })),
});
export type TrialOwnerPanel = z.infer<typeof trialOwnerPanel>;
/** Ход последней правки: в очереди / собирается / готово / не вышло (код). */
export const trialOwnerRebuild = z.object({ id: z.string(), state: z.enum(["queued", "running", "done", "failed"]), error: z.string().nullable() });
export const trialOwnerPlanView = z.object({
  version: z.number().int().nonnegative(),
  sheetSize: z.object({ w: z.number().positive(), h: z.number().positive() }).nullable(),
  panels: z.array(trialOwnerPanel),
  rebuild: trialOwnerRebuild.nullable(),
});
export type TrialOwnerPlanView = z.infer<typeof trialOwnerPlanView>;
