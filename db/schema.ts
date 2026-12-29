// Drizzle-схема. Каркас Stage 1: один агрегат Project хранится как jsonb (ADR-0008);
// session_id вынесен колонкой для выборок workspace. Расширение на нормальные таблицы — позже.
// Трейсинг пайплайна (ADR-0013): runs/steps/assets — подробный лог каждого вызова LLM.

import { pgTable, text, jsonb, timestamp, integer, bigint, doublePrecision, boolean, index, serial, uniqueIndex, primaryKey, bigserial, date, numeric } from "drizzle-orm/pg-core";
import { sql } from "drizzle-orm";
import type { Project } from "@/contracts/project";
import type { Estimate } from "@/contracts/estimate";

export const projects = pgTable(
  "projects",
  {
    id: text("id").primaryKey(),
    sessionId: text("session_id").notNull(),
    data: jsonb("data").$type<Project>().notNull(),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
    updatedAt: timestamp("updated_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [index("projects_session_idx").on(t.sessionId)],
);

// Смета-лист (v0.4, ADR-0016) — jsonb-агрегат, как projects.
export const estimates = pgTable(
  "estimates",
  {
    id: text("id").primaryKey(),
    sessionId: text("session_id").notNull(),
    data: jsonb("data").$type<Estimate>().notNull(),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
    updatedAt: timestamp("updated_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [index("estimates_session_idx").on(t.sessionId)],
);

// Лог кликов через /go/ — приоритет реф-регистраций (какие магазины популярны).
export const linkClicks = pgTable(
  "link_clicks",
  {
    id: text("id").primaryKey(),
    estimateId: text("estimate_id").notNull(),
    itemId: text("item_id").notNull(),
    domain: text("domain"),
    targetUrl: text("target_url").notNull(),
    sessionId: text("session_id"),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [index("link_clicks_domain_idx").on(t.domain)],
);

// Маршруты реф-программ: домен магазина → шаблон реф-URL (late-binding). Наполняется по мере
// регистраций владельца; пока пусто → /go/ отдаёт прямую ссылку.
export const linkRoutes = pgTable("link_routes", {
  domain: text("domain").primaryKey(),
  network: text("network").notNull(), // gdeslon | admitad | epn | direct | ...
  urlTemplate: text("url_template").notNull(), // содержит {url} — исходная ссылка (encoded)
  priority: integer("priority").default(0),
  active: boolean("active").notNull().default(true),
  updatedAt: timestamp("updated_at", { withTimezone: true }).notNull().defaultNow(),
});

// Прогон пайплайна = один запуск (фото → превью). seq — человекочитаемый «номер генерации».
export const generationRuns = pgTable(
  "generation_runs",
  {
    id: text("id").primaryKey(),
    seq: integer("seq").notNull().unique(),
    projectId: text("project_id"),
    sessionId: text("session_id"),
    pipelineId: text("pipeline_id").notNull(),
    pipelineVersion: text("pipeline_version").notNull(),
    status: text("status").notNull(), // running | ok | error
    error: text("error"),
    totalLatencyMs: integer("total_latency_ms"),
    totalCostUsd: doublePrecision("total_cost_usd"),
    meta: jsonb("meta").$type<Record<string, unknown>>(),
    startedAt: timestamp("started_at", { withTimezone: true }).notNull().defaultNow(),
    finishedAt: timestamp("finished_at", { withTimezone: true }),
  },
  (t) => [index("gen_runs_seq_idx").on(t.seq), index("gen_runs_project_idx").on(t.projectId)],
);

// Шаг = один вызов модели внутри прогона. Хранит промпт, настройки, вход/выход текста, статус.
export const generationSteps = pgTable(
  "generation_steps",
  {
    id: text("id").primaryKey(),
    runId: text("run_id").notNull(),
    idx: integer("idx").notNull(), // порядок внутри прогона
    stepName: text("step_name").notNull(),
    kind: text("kind").notNull(), // vision | image | text
    provider: text("provider").notNull(),
    model: text("model").notNull(),
    promptId: text("prompt_id"),
    promptVersion: text("prompt_version"),
    promptText: text("prompt_text"),
    params: jsonb("params").$type<Record<string, unknown>>(),
    inputText: text("input_text"),
    outputText: text("output_text"),
    status: text("status").notNull(), // ok | error
    errorKind: text("error_kind"),
    errorMessage: text("error_message"),
    latencyMs: integer("latency_ms"),
    costUsd: doublePrecision("cost_usd"),
    startedAt: timestamp("started_at", { withTimezone: true }).notNull().defaultNow(),
    finishedAt: timestamp("finished_at", { withTimezone: true }),
  },
  (t) => [index("gen_steps_run_idx").on(t.runId)],
);

// Ассет = картинка (вход/промежуточная/выход). Байты — на диске, тут только ссылка+метаданные.
export const generationAssets = pgTable(
  "generation_assets",
  {
    id: text("id").primaryKey(),
    runId: text("run_id").notNull(),
    stepId: text("step_id"),
    role: text("role").notNull(), // input | intermediate | output
    mimeType: text("mime_type").notNull(),
    storageKey: text("storage_key").notNull(), // относительный путь под TRACE_DIR
    sizeBytes: integer("size_bytes"),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [index("gen_assets_run_idx").on(t.runId)],
);

// Результат игры «узнай свой вкус» (/styles): один стиль на сессию, повторная игра перезаписывает.
export const styleResults = pgTable("style_results", {
  sessionId: text("session_id").primaryKey(),
  style: text("style").notNull(), // StyleId из lib/styles/quiz.ts
  updatedAt: timestamp("updated_at", { withTimezone: true }).notNull().defaultNow(),
});

// Лиды «найти дешевле» (К6). email — ПДн: собираем ТОЛЬКО по согласию (чекбокс, interim); юр. часть — TODO.
export const leads = pgTable(
  "leads",
  {
    id: text("id").primaryKey(),
    email: text("email"),
    channel: text("channel").notNull(), // email | telegram | max
    url: text("url"),
    city: text("city"),
    kind: text("kind"),
    sessionId: text("session_id"),
    // П7 лид-канал: номер заявки (sequence в SQL), регион по IP, чат мессенджера, статус.
    leadNo: integer("lead_no"),
    ipRegion: text("ip_region"),
    messengerChatId: text("messenger_chat_id"),
    status: text("status"),
    consentVersion: text("consent_version"), // версия политики, на которой дано согласие (b2b-04)
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [index("leads_session_idx").on(t.sessionId)],
);

// Сообщения по заявке (П7): маппинг «сообщение в служебном TG-боте ↔ заявка» для ответов реплаем.
export const leadMessages = pgTable(
  "lead_messages",
  {
    id: text("id").primaryKey(),
    leadId: text("lead_id").notNull(),
    direction: text("direction").notNull(), // in | out
    text: text("text").notNull(),
    adminTgMessageId: bigint("admin_tg_message_id", { mode: "number" }),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [index("lead_messages_lead_idx").on(t.leadId), index("lead_messages_admin_msg_idx").on(t.adminTgMessageId)],
);

// Проверка ориентации 3D-мешей человеком (ADR-0131, /lab/mesh-review): задачи ставит
// DEV-конвейер, решения append-only забираются курсором after_id (mesh_review_sync.py).
export const meshReviewTasks = pgTable(
  "mesh_review_tasks",
  {
    id: serial("id").primaryKey(),
    taskKey: text("task_key").notNull().unique(), // revision_key: sku|glb_sha|contract
    sku: text("sku").notNull(),
    role: text("role"),
    contract: text("contract").notNull(),
    payload: jsonb("payload").notNull(), // рендеры (data-URL), варианты кнопок, evidence
    status: text("status").notNull().default("open"), // open | decided | superseded
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [index("mesh_review_tasks_status_idx").on(t.status)],
);

export const meshReviewDecisions = pgTable(
  "mesh_review_decisions",
  {
    id: serial("id").primaryKey(),
    taskId: integer("task_id").notNull(),
    choice: text("choice").notNull(), // front_0|front_90|front_180|front_270|symmetric|bad_up|bad_mesh|skip
    reviewer: text("reviewer").notNull().default("owner"),
    idemKey: text("idem_key").notNull().unique(),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [index("mesh_review_decisions_task_idx").on(t.taskId)],
);

// Ручная приёмка мешей владельцем (план mesh-owner-audit, /lab/mesh-audit). Истина по мешам живёт
// на DEV; здесь — read-model «одна строка на товар = его текущий меш» (пушит DEV по Bearer),
// журнал решений append-only (курсор after_id, как у mesh-review) и партии публикации моделей.
export const meshAuditItems = pgTable(
  "mesh_audit_items",
  {
    id: serial("id").primaryKey(), // порядок карточек = порядок регистрации: новое всегда в конце
    sku: text("sku").notNull().unique(),
    generationKey: text("generation_key").notNull(), // текущее физическое поколение — CAS при клике
    revisionKey: text("revision_key"),
    role: text("role"),
    name: text("name"),
    imageUrl: text("image_url"), // фото товара (CDN магазина) — эталон для сравнения
    posterUrl: text("poster_url"), // лёгкий рендер 320px, живёт постоянно
    modelPath: text("model_path").notNull(), // путь модели внутри каталога партии
    seed: integer("seed"),
    attempt: integer("attempt"), // порядковый номер попытки генерации у товара
    generatedAt: timestamp("generated_at", { withTimezone: true }),
    photoStale: boolean("photo_stale").notNull().default(false), // меш от старого фото — перегенерится сам
    variantsNote: text("variants_note"), // «+4 варианта: Белый · Латте …» — один меш на модель (05.09)
    manualAttempts: integer("manual_attempts").notNull().default(0), // ручные переделки за всё время (≤2)
    status: text("status").notNull().default("open"), // open|redo_requested|redo_queued|redo_blocked|replace_needed
    reworkStatus: text("rework_status"), // ACK с DEV: requested|applied|queued|running|done|blocked
    reworkError: text("rework_error"),
    redoneAt: timestamp("redone_at", { withTimezone: true }), // пришло новое поколение после переделки
    seenAt: timestamp("seen_at", { withTimezone: true }), // владелец открывал страницу с этой карточкой
    // Страница проверки /lab/mesh-check (T-20261112-118, `db/init/035-mesh-audit-marks.sql`): текущее состояние по ТЕКУЩЕМУ
    // поколению (новое поколение сбрасывает — `repo-items.upsertItems`); полная история — журналы mesh_audit_marks/notes.
    posterHdUrl: text("poster_hd_url"), // снимок 1024 px для увеличения
    mark: text("mark"), // ok | bad | null
    markAt: timestamp("mark_at", { withTimezone: true }),
    markBy: text("mark_by"),
    markWasBad: boolean("mark_was_bad").notNull().default(false), // «ок» поставлен поверх «брака» → «Не брак» (104-mesh-audit-review.sql)
    note: text("note"), // последняя версия комментария
    noteSeq: bigint("note_seq", { mode: "number" }), // её client_seq: поздняя старая версия не затирает новую
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
    updatedAt: timestamp("updated_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [index("mesh_audit_items_status_idx").on(t.status)],
);

export const meshAuditDecisions = pgTable(
  "mesh_audit_decisions",
  {
    id: serial("id").primaryKey(),
    itemId: integer("item_id").notNull(),
    sku: text("sku").notNull(),
    generationKey: text("generation_key").notNull(), // какой именно меш забракован
    verdict: text("verdict").notNull(), // redo | replace_needed
    manualAttemptNo: integer("manual_attempt_no").notNull(), // 1, 2 — переделки; 3 — «нужна замена»
    reviewer: text("reviewer").notNull().default("owner"),
    idemKey: text("idem_key").notNull().unique(),
    comment: text("comment"), // необязательный, ≤ 500: «что не так» — разбор раз в неделю ищет общее решение
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [
    index("mesh_audit_decisions_item_idx").on(t.itemId),
    // две вкладки одновременно не выдадут одному товару две «первые» переделки
    uniqueIndex("mesh_audit_decisions_sku_attempt_uq").on(t.sku, t.manualAttemptNo),
  ],
);

// Отмена случайного клика (владелец 05.09): решение удаляется из журнала, а факт отмены
// остаётся здесь append-only — конвейер забирает курсором и откатывает у себя.
export const meshAuditCancellations = pgTable(
  "mesh_audit_cancellations",
  {
    id: serial("id").primaryKey(),
    decisionId: integer("decision_id").notNull(),
    itemId: integer("item_id").notNull(),
    sku: text("sku").notNull(),
    generationKey: text("generation_key").notNull(),
    verdict: text("verdict").notNull(),
    manualAttemptNo: integer("manual_attempt_no").notNull(),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [index("mesh_audit_cancellations_item_idx").on(t.itemId)],
);

// Журнал нажатий «ок»/«брак»/снятие на /lab/mesh-check (T-20261112-118, `db/init/035-mesh-audit-marks.sql`): append-only. Повтор
// запроса — idem_key; не применённое нажатие (старая вкладка, модель заменена) тоже строка, applied=false. «Брак» ссылается на
// созданное им решение (та же очередь переделки, что у /lab/mesh-audit).
export const meshAuditMarks = pgTable(
  "mesh_audit_marks",
  {
    id: bigserial("id", { mode: "number" }).primaryKey(),
    itemId: integer("item_id").notNull(),
    sku: text("sku").notNull(),
    generationKey: text("generation_key").notNull(),
    mark: text("mark").notNull(), // ok | bad | clear
    expected: text("expected"), // какую отметку видела вкладка
    applied: boolean("applied").notNull().default(true),
    reason: text("reason"), // stale | state_conflict | queued_kept | release_requested
    reviewer: text("reviewer").notNull(),
    decisionId: integer("decision_id"),
    cancelledDecisionId: integer("cancelled_decision_id"),
    wasBad: boolean("was_bad").notNull().default(false), // как markWasBad карточки: DEV различает accepted и not_defect
    idemKey: text("idem_key").notNull().unique("mesh_audit_marks_idem_uq"),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [index("mesh_audit_marks_item_idx").on(t.itemId, t.id)],
);

// Каждая версия комментария — строка. op_id: fetch, маяк закрытия вкладки и повтор одного пакета дают одну строку; версия старше
// принятой (client_seq меньше) журналится с applied=false и текст не затирает.
export const meshAuditNotes = pgTable(
  "mesh_audit_notes",
  {
    id: bigserial("id", { mode: "number" }).primaryKey(),
    itemId: integer("item_id").notNull(),
    sku: text("sku").notNull(),
    generationKey: text("generation_key").notNull(),
    body: text("body").notNull(), // как набрано; пустая строка — текст стёрт (тоже версия)
    reviewer: text("reviewer").notNull(),
    editorId: text("editor_id").notNull(),
    clientSeq: bigint("client_seq", { mode: "number" }).notNull(),
    applied: boolean("applied").notNull().default(true),
    reason: text("reason"), // stale | older
    opId: text("op_id").notNull().unique("mesh_audit_notes_op_uq"),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [index("mesh_audit_notes_item_idx").on(t.itemId, t.id)],
);

// Страница проверки вырезок /lab/cutout-check (T-20261119-104, `db/init/039-cutout-check.sql`): карточка на (прогон, товар) и журнал нажатий и
// версий текста навсегда. generation_key — отпечаток вырезки: новая вырезка = новый ключ, отметка и текст сбрасываются (журнал остаётся).
export const cutoutCheckItems = pgTable(
  "cutout_check_items",
  {
    id: serial("id").primaryKey(),
    run: text("run").notNull(),
    sku: text("sku").notNull(),
    position: integer("position").notNull().default(0),
    role: text("role"),
    name: text("name"),
    nameEn: text("name_en"),
    shop: text("shop"),
    shopUrl: text("shop_url"),
    photoUrl: text("photo_url"),
    cutUrl: text("cut_url"),
    generationKey: text("generation_key").notNull(),
    info: jsonb("info").$type<Record<string, unknown>>(),
    mark: text("mark"), // ok | bad | null
    markAt: timestamp("mark_at", { withTimezone: true }),
    markBy: text("mark_by"),
    viewedAt: timestamp("viewed_at", { withTimezone: true }), // побыла на экране ≥ 1 с
    viewedBy: text("viewed_by"),
    note: text("note"),
    noteSeq: bigint("note_seq", { mode: "number" }),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
    updatedAt: timestamp("updated_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [uniqueIndex("cutout_check_items_run_sku_uq").on(t.run, t.sku), index("cutout_check_items_run_pos_idx").on(t.run, t.position)],
);

export const cutoutCheckMarks = pgTable(
  "cutout_check_marks",
  {
    id: bigserial("id", { mode: "number" }).primaryKey(),
    itemId: integer("item_id").notNull(),
    run: text("run").notNull(),
    sku: text("sku").notNull(),
    generationKey: text("generation_key").notNull(),
    kind: text("kind").notNull(), // mark | note | view
    mark: text("mark"), // ok | bad | clear
    body: text("body"), // текст как набран; пустой — стёрт
    clientSeq: bigint("client_seq", { mode: "number" }),
    expected: text("expected"),
    applied: boolean("applied").notNull().default(true),
    reason: text("reason"), // stale | state_conflict | older
    reviewer: text("reviewer").notNull(),
    editorId: text("editor_id"),
    opId: text("op_id").notNull().unique("cutout_check_marks_op_uq"),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [index("cutout_check_marks_item_idx").on(t.itemId, t.id)],
);

export const meshAuditBatches = pgTable(
  "mesh_audit_batches",
  {
    id: serial("id").primaryKey(),
    batch: integer("batch").notNull(), // номер партии: страницы (b-1)*10+1 … b*10
    token: text("token").notNull().unique(), // каталог releases/<token> на проде — непредсказуемый
    status: text("status").notNull().default("requested"), // requested|uploading|verifying|active|retiring|removed|failed
    filesTotal: integer("files_total"),
    filesDone: integer("files_done"),
    bytesTotal: bigint("bytes_total", { mode: "number" }),
    error: text("error"),
    // sku моделей, реально лежащих в партии: страница решает «есть 3D» по ним, а не по номеру
    // страницы — нумерация плывёт при снятии карточек (ковры, варианты), партия на сервере — нет
    skus: jsonb("skus").$type<string[]>(),
    requestedAt: timestamp("requested_at", { withTimezone: true }).notNull().defaultNow(),
    activatedAt: timestamp("activated_at", { withTimezone: true }),
    removedAt: timestamp("removed_at", { withTimezone: true }),
    updatedAt: timestamp("updated_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [index("mesh_audit_batches_status_idx").on(t.status)],
);

// ── 3D-конфигуратор квартиры (план apartment-3d-configurator, ADR-0214) ─────────────────
// Сохранённый подбор покупателя: выбор + снимок цены. Контакт отдельным полем и наружу не
// отдаётся (разбор Codex 28.09) — публичная ссылка показывает только конфигурацию и цену.
export const flatConfigs = pgTable(
  "flat_configs",
  {
    id: text("id").primaryKey(), // случайный публичный токен, не перебирается
    apartmentId: text("apartment_id").notNull(),
    developerId: text("developer_id").notNull(),
    schemaVersion: integer("schema_version").notNull().default(1),
    apartmentRevision: text("apartment_revision"),
    catalogueRevision: text("catalogue_revision"),
    selections: jsonb("selections").$type<Record<string, string>>().notNull(),
    /** Куда покупатель передвинул/повернул предметы: slotId → {x, y, rot} в см и градусах. */
    placements: jsonb("placements")
      .$type<Record<string, { x: number; y: number; rot: number }>>()
      .notNull()
      .default({}),
    quote: jsonb("quote").$type<Record<string, unknown>>().notNull(),
    /** Версия 3 (b2b-06): исходный набор витрины и снимок «место → модель» на момент сохранения. */
    baseVariant: text("base_variant"),
    baseSnapshot: jsonb("base_snapshot").$type<Record<string, string>>(),
    contact: jsonb("contact").$type<Record<string, unknown>>(),
    /** Убранные покупателем предметы и коллекция, из которой открыт 3D (020, ADR-0281). */
    hidden: jsonb("hidden").$type<string[]>(),
    collectionId: text("collection_id"),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
    updatedAt: timestamp("updated_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [index("flat_configs_created_idx").on(t.createdAt)],
);

// ── Безопасность (план b2b-01, ADR-0248) ─────────────────────────────────────────────────
// Счётчики частоты: фиксированное окно на ключ. Пишет `lib/ratelimit/store.ts` одним upsert-ом.
export const rateLimits = pgTable(
  "rate_limits",
  {
    key: text("key").notNull(),
    windowStart: timestamp("window_start", { withTimezone: true }).notNull(),
    count: integer("count").notNull().default(0),
  },
  (t) => [primaryKey({ columns: [t.key, t.windowStart] }), index("rate_limits_window_idx").on(t.windowStart)],
);

// Заявки «отправить подборку себе» с демо. Контакт — ПДн: только здесь, никогда в файлах под
// веб-корнем (инцидент 13.10); удаляется по `expires_at`, наружу не отдаётся.
export const shareRequests = pgTable(
  "share_requests",
  {
    id: text("id").primaryKey(),
    shareId: text("share_id").notNull(),
    shareUrl: text("share_url").notNull(),
    channel: text("channel").notNull(),
    contact: text("contact").notNull(),
    shotCount: integer("shot_count").notNull().default(0),
    ip: text("ip"),
    status: text("status").notNull().default("pending"),
    consentVersion: text("consent_version"), // версия политики на момент заявки (b2b-04)
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
    expiresAt: timestamp("expires_at", { withTimezone: true }).notNull().default(sql`now() + interval '90 days'`),
  },
  (t) => [index("share_requests_created_idx").on(t.createdAt), index("share_requests_expires_idx").on(t.expiresAt)],
);

// ── Ссылка от менеджера и сигналы ему (план b2b-02, ADR-0257) ───────────────────────────
// Данных покупателя нет: только id исходного сообщения менеджера, чтобы сигналы шли ответом на него.
export const managers = pgTable(
  "managers",
  {
    id: text("id").primaryKey(),
    partnerId: text("partner_id").notNull(),
    displayName: text("display_name").notNull(),
    publicPhone: text("public_phone"),
    publicTelegram: text("public_telegram"),
    publicWhatsapp: text("public_whatsapp"),
    connectPhone: text("connect_phone"),
    tgUserId: bigint("tg_user_id", { mode: "number" }),
    tgChatId: bigint("tg_chat_id", { mode: "number" }),
    pageKey: text("page_key").notNull().unique(),
    active: boolean("active").notNull().default(true),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [index("managers_partner_idx").on(t.partnerId)],
);

export const sends = pgTable(
  "sends",
  {
    id: text("id").primaryKey(),
    partnerId: text("partner_id").notNull(),
    apartmentId: text("apartment_id").notNull(),
    managerId: text("manager_id").notNull(),
    lang: text("lang").notNull().default("ru"),
    market: text("market").notNull().default("ru"),
    status: text("status").notNull().default("sent"),
    createdVia: text("created_via").notNull(),
    originChatId: bigint("origin_chat_id", { mode: "number" }),
    originMessageId: bigint("origin_message_id", { mode: "number" }),
    revoked: boolean("revoked").notNull().default(false),
    openedAt: timestamp("opened_at", { withTimezone: true }),
    openSignalAt: timestamp("open_signal_at", { withTimezone: true }),
    summaryDueAt: timestamp("summary_due_at", { withTimezone: true }),
    statusAt: timestamp("status_at", { withTimezone: true }),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [
    index("sends_manager_idx").on(t.managerId, t.createdAt.desc()),
    index("sends_partner_idx").on(t.partnerId, t.createdAt.desc()),
    index("sends_summary_due_idx").on(t.summaryDueAt).where(sql`summary_due_at is not null`),
  ],
);

export const sendEvents = pgTable(
  "send_events",
  {
    id: bigserial("id", { mode: "number" }).primaryKey(),
    sendId: text("send_id").notNull(),
    kind: text("kind").notNull(),
    payload: jsonb("payload").$type<Record<string, unknown>>().notNull().default({}),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [index("send_events_send_idx").on(t.sendId, t.createdAt)],
);

export const signalOutbox = pgTable(
  "signal_outbox",
  {
    id: bigserial("id", { mode: "number" }).primaryKey(),
    sendId: text("send_id").notNull(),
    managerId: text("manager_id").notNull(),
    kind: text("kind").notNull(),
    text: text("text").notNull(),
    status: text("status").notNull().default("pending"),
    attempts: integer("attempts").notNull().default(0),
    nextAt: timestamp("next_at", { withTimezone: true }).notNull().defaultNow(),
    lastError: text("last_error"),
    sentAt: timestamp("sent_at", { withTimezone: true }),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [index("signal_outbox_due_idx").on(t.status, t.nextAt)],
);

export const dedupMarks = pgTable("dedup_marks", {
  key: text("key").primaryKey(),
  at: timestamp("at", { withTimezone: true }).notNull(),
});

export const tgUpdates = pgTable("tg_updates", {
  updateId: bigint("update_id", { mode: "number" }).primaryKey(),
  createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
});

// ── Коллекции покупателя (план b2b-05, ADR-0264) ─────────────────────────────────────────
export const collections = pgTable(
  "collections",
  {
    id: text("id").primaryKey(),
    partnerId: text("partner_id").notNull(),
    apartmentId: text("apartment_id").notNull(),
    baseVariant: text("base_variant").notNull(),
    sendId: text("send_id"),
    lang: text("lang").notNull().default("ru"),
    payload: jsonb("payload").$type<Record<string, unknown>>().notNull(),
    contentHash: text("content_hash").notNull(),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
    expiresAt: timestamp("expires_at", { withTimezone: true }).notNull().default(sql`now() + interval '365 days'`),
  },
  (t) => [index("collections_send_idx").on(t.sendId).where(sql`send_id is not null`), index("collections_expires_idx").on(t.expiresAt)],
);

// Отчёт застройщику (план b2b-03, ADR-0265): анонимные счётчики и ключи страницы отчёта (только хеш).
export const pageCounters = pgTable(
  "page_counters",
  {
    day: date("day", { mode: "string" }).notNull(),
    partnerId: text("partner_id").notNull(),
    apartmentId: text("apartment_id").notNull(),
    kind: text("kind").notNull(),
    lang: text("lang").notNull(),
    n: integer("n").notNull().default(0),
  },
  (t) => [primaryKey({ columns: [t.day, t.partnerId, t.apartmentId, t.kind, t.lang] })],
);

export const partnerKeys = pgTable(
  "partner_keys",
  {
    keyHash: text("key_hash").primaryKey(),
    partnerId: text("partner_id").notNull(),
    label: text("label"),
    active: boolean("active").notNull().default(true),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
    // право ключа (`db/init/067-partner-api.sql`): `report` — страница отчёта застройщика, `api` — API партнёров v1
    scopes: text("scopes").array().notNull().default(sql`'{report}'`),
  },
  (t) => [index("partner_keys_partner_idx").on(t.partnerId)],
);

// API партнёров v1 (план partner-api-01 v4; `db/init/067-partner-api.sql`, запросы — `lib/partner-api/*`, сырой SQL).
export const partners = pgTable("partners", {
  id: text("id").primaryKey(),
  name: text("name").notNull(),
  mode: text("mode").notNull().default("test"),
  speed: text("speed").notNull().default("online"),
  email: text("email"),
  domains: text("domains").array().notNull().default(sql`'{}'`),
  stopped: boolean("stopped").notNull().default(false),
  createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  // вебхук (`db/init/068-partner-webhook.sql`): секрет — шифром ключа сервера (`lib/partner-api/secret-box.ts`), прежний — на время смены
  webhookUrl: text("webhook_url"),
  webhookSecretEnc: text("webhook_secret_enc"),
  webhookSecretPrevEnc: text("webhook_secret_prev_enc"),
  webhookSecretPrevUntil: timestamp("webhook_secret_prev_until", { withTimezone: true }),
  // договор партнёра (`db/init/079-partner-dogovor.sql`): «Основание: Договор № … от …» в счёте; пусто — строки нет
  contractNo: text("contract_no"),
  contractDate: date("contract_date", { mode: "string" }),
  // подписант Заказчика из разбора подписанного договора (`db/init/099-partner-dogovor-fajl.sql`)
  contractSigner: text("contract_signer"),
});

// Очередь сообщений партнёрам (вебхук, П2): ставится вместе с расчётом лимита, шлёт таймер сигналов (`lib/partner-api/webhook.ts`).
export const partnerWebhookOutbox = pgTable(
  "partner_webhook_outbox",
  {
    id: bigserial("id", { mode: "number" }).primaryKey(),
    eventId: text("event_id").notNull().unique(),
    partnerId: text("partner_id").notNull().references(() => partners.id),
    type: text("type").notNull(),
    jobId: text("job_id"),
    payload: jsonb("payload").notNull(),
    status: text("status").notNull().default("pending"),
    attempts: integer("attempts").notNull().default(0),
    nextAt: timestamp("next_at", { withTimezone: true }).notNull().defaultNow(),
    lastError: text("last_error"),
    sentAt: timestamp("sent_at", { withTimezone: true }),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
    // письмо о лимите (`lib/partner-api/limit-mail.ts`): только у строк limit.*
    mailStatus: text("mail_status"),
    mailAttempts: integer("mail_attempts").notNull().default(0),
    mailNextAt: timestamp("mail_next_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [
    uniqueIndex("partner_webhook_outbox_job_uq").on(t.jobId, t.type).where(sql`job_id is not null`),
    index("partner_webhook_outbox_due_idx").on(t.status, t.nextAt),
    index("partner_webhook_outbox_mail_idx").on(t.mailNextAt).where(sql`mail_status = 'pending'`),
  ],
);

// Журнал лимита генераций: остаток = сумма qty; на задание — один reserve и один charge/refund (уникальные индексы).
export const partnerLimitLedger = pgTable(
  "partner_limit_ledger",
  {
    id: bigserial("id", { mode: "number" }).primaryKey(),
    partnerId: text("partner_id").notNull().references(() => partners.id),
    kind: text("kind").notNull(),
    qty: integer("qty").notNull(),
    priceRub: numeric("price_rub", { precision: 10, scale: 2 }),
    jobId: text("job_id"),
    note: text("note"),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [
    index("partner_limit_ledger_partner_idx").on(t.partnerId, t.createdAt),
    uniqueIndex("partner_limit_ledger_reserve_uq").on(t.jobId).where(sql`kind = 'reserve'`),
    uniqueIndex("partner_limit_ledger_settle_uq").on(t.jobId).where(sql`kind in ('charge', 'refund')`),
  ],
);

// Журнал удаления по срокам хранения (план b2b-04, ADR-0268).
export const retentionRuns = pgTable(
  "retention_runs",
  {
    id: bigserial("id", { mode: "number" }).primaryKey(),
    kind: text("kind").notNull(),
    days: integer("days"),
    deleted: integer("deleted").notNull().default(0),
    ranAt: timestamp("ran_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [index("retention_runs_ran_idx").on(t.ranAt)],
);

// Отметки владельца на проверочных страницах (ADR-0275): стиль «подходит/нет», карантин моделей.
export const ownerReviews = pgTable(
  "owner_reviews",
  {
    id: bigserial("id", { mode: "number" }).primaryKey(),
    kind: text("kind").notNull(),
    itemKey: text("item_key").notNull(),
    verdict: text("verdict").notNull(),
    comment: text("comment"),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [index("owner_reviews_kind_idx").on(t.kind, t.id)],
);

// ── Проба для агентов UK (план agent-trial-01, T-A; `db/init/022-trial-jobs.sql`) ───────────────────
// Очередь заданий «план → серый тур»: воркер DEV берёт задание claim-ом (SKIP LOCKED), держит аренду heartbeat-ом.
// Ограждение — attempt + lease_token (`lib/trial/repo-worker.ts`). Email и ip_hash не храним (поправки Codex 09.11).
export const trialJobs = pgTable(
  "trial_jobs",
  {
    id: text("id").primaryKey(),
    kind: text("kind").notNull().default("floorplan"),
    status: text("status").notNull().default("queued"),
    stage: text("stage").notNull().default("queued"),
    stages: jsonb("stages").$type<{ stage: string; at: string }[]>().notNull().default([]),
    attempt: integer("attempt").notNull().default(0),
    maxAttempts: integer("max_attempts").notNull().default(2),
    nextRunAt: timestamp("next_run_at", { withTimezone: true }).notNull().defaultNow(),
    leaseUntil: timestamp("lease_until", { withTimezone: true }),
    leaseToken: text("lease_token"),
    workerId: text("worker_id"),
    heartbeatAt: timestamp("heartbeat_at", { withTimezone: true }),
    inputHash: text("input_hash"),
    inputPath: text("input_path"),
    inputMime: text("input_mime").notNull(),
    inputBytes: integer("input_bytes").notNull(),
    inputDeletedAt: timestamp("input_deleted_at", { withTimezone: true }),
    // превью чертежа агента `<id>.src.webp` (`db/init/033-trial-preview.sql`, T-20261112-52)
    previewPath: text("preview_path"),
    listingText: text("listing_text"),
    consentVersion: text("consent_version"),
    budgetUsd: numeric("budget_usd", { precision: 8, scale: 4 }).notNull().default("0.10"),
    spentUsd: numeric("spent_usd", { precision: 8, scale: 4 }).notNull().default("0"),
    errorCode: text("error_code"),
    errorDetail: text("error_detail"),
    result: jsonb("result").$type<Record<string, unknown>>(),
    resultHash: text("result_hash"),
    resultVersion: integer("result_version").notNull().default(0),
    bundleVersion: integer("bundle_version").notNull().default(0),
    bundleHash: text("bundle_hash"),
    // «Обустроить» (`db/init/024-trial-rebuilds.sql`): sha256 ключа правки агента и накопленные комнаты, снятые с проверки размера
    editKeyHash: text("edit_key_hash"),
    // ключ правки зашифрованным для админа (`db/init/070-trial-admin-klyuchi.sql`, `lib/trial/key-box.ts`); null — секрета нет или задание старое
    editKeyEnc: text("edit_key_enc"),
    // кем поставлено (`db/init/063-trial-by-machine.sql`): true — наша машина по ключу, false — человек
    byMachine: boolean("by_machine").notNull().default(false),
    releasedRooms: jsonb("released_rooms").$type<string[]>().notNull().default([]),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
    startedAt: timestamp("started_at", { withTimezone: true }),
    finishedAt: timestamp("finished_at", { withTimezone: true }),
    expiresAt: timestamp("expires_at", { withTimezone: true }),
    resultExpiresAt: timestamp("result_expires_at", { withTimezone: true }),
    // /try С1 (`db/init/050-trial-komnaty.sql`): экран таблицы комнат ждёт «Далее» и номер записи шагов задания
    komnatyState: text("komnaty_state"),
    komnaty: jsonb("komnaty").$type<Record<string, unknown>>(),
    komnatyPravki: jsonb("komnaty_pravki").$type<Record<string, unknown>>(),
    komnatyAt: timestamp("komnaty_at", { withTimezone: true }),
    // точная пауза таймера (`db/init/053-trial-komnaty-pause.sql`): таблица пришла / «Далее» — каждое пишется один раз
    komnatyShownAt: timestamp("komnaty_shown_at", { withTimezone: true }),
    komnatyGoAt: timestamp("komnaty_go_at", { withTimezone: true }),
    traceRunId: text("trace_run_id"),
    traceSeq: integer("trace_seq"),
    // задание партнёра API (`db/init/067-partner-api.sql`): чей, его externalRef, режим очереди с карточки при приёме
    partnerId: text("partner_id"),
    partnerRef: text("partner_ref"),
    partnerSpeed: text("partner_speed"),
    // Z134: код офиса из запроса и ключ, по которому принято задание (отчёт «планировки по офисам и ключам»)
    partnerOffice: text("partner_office"),
    partnerKeyHash: text("partner_key_hash"),
  },
  (t) => [
    uniqueIndex("trial_jobs_partner_ref_uq").on(t.partnerId, t.partnerRef).where(sql`partner_id is not null`),
    index("trial_jobs_queue_idx").on(t.status, t.nextRunAt),
    index("trial_jobs_lease_idx").on(t.leaseUntil).where(sql`status = 'running'`),
    index("trial_jobs_hash_idx").on(t.inputHash),
    index("trial_jobs_expires_idx").on(t.expiresAt).where(sql`input_path is not null`),
    index("trial_jobs_result_expires_idx").on(t.resultExpiresAt),
    index("trial_jobs_created_idx").on(t.createdAt),
  ],
);

// Журнал доступа /try для админа (`db/init/070-trial-admin-klyuchi.sql`, `lib/trial/access-log.ts`): загрузка и подтверждение — при
// TRIAL_ACCESS_LOG=1, просмотр ссылки агента админом — всегда; 365 дней (уборка), без внешнего ключа — живёт дольше задания.
export const trialAccessLog = pgTable(
  "trial_access_log",
  {
    id: bigserial("id", { mode: "number" }).primaryKey(),
    jobId: text("job_id").notNull(),
    event: text("event").notNull(),
    ip: text("ip"),
    userAgent: text("user_agent"),
    at: timestamp("at", { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [index("trial_access_log_job_idx").on(t.jobId, t.at), index("trial_access_log_at_idx").on(t.at)],
);

// «Жив ли воркер»: last_seen — на каждом опросе claim (и когда воркер сам себя притормозил).
export const trialWorkers = pgTable("trial_workers", {
  id: text("id").primaryKey(),
  lastSeen: timestamp("last_seen", { withTimezone: true }).notNull().defaultNow(),
  version: text("version"),
  // Z101: номер запуска воркера, занявшего id (только при TRIAL_WORKER_SINGLE=1; `db/init/065-trial-workers-instance.sql`)
  instance: text("instance"),
});

// Очередь «Обустроить» (`db/init/024-trial-rebuilds.sql`; запросы — `lib/trial/repo-rebuild.ts`, сырой SQL): своя аренда и ограждение,
// одна активная на задание, повтор `request_id` — та же строка.
export const trialRebuilds = pgTable(
  "trial_rebuilds",
  {
    id: text("id").primaryKey(),
    jobId: text("job_id").notNull().references(() => trialJobs.id, { onDelete: "cascade" }),
    requestId: text("request_id").notNull(),
    rooms: jsonb("rooms").$type<string[]>().notNull(),
    baseVersion: integer("base_version").notNull(),
    status: text("status").notNull().default("queued"),
    attempt: integer("attempt").notNull().default(0),
    maxAttempts: integer("max_attempts").notNull().default(2),
    leaseUntil: timestamp("lease_until", { withTimezone: true }),
    leaseToken: text("lease_token"),
    workerId: text("worker_id"),
    heartbeatAt: timestamp("heartbeat_at", { withTimezone: true }),
    errorCode: text("error_code"),
    errorDetail: text("error_detail"),
    bundleHash: text("bundle_hash"),
    resultVersion: integer("result_version"),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
    startedAt: timestamp("started_at", { withTimezone: true }),
    finishedAt: timestamp("finished_at", { withTimezone: true }),
  },
  (t) => [
    index("trial_rebuilds_queue_idx").on(t.status, t.createdAt),
    index("trial_rebuilds_job_idx").on(t.jobId, t.createdAt),
  ],
);
