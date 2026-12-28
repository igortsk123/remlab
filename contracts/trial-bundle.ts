// Данные страницы задания `demo-data.json` (план agent-trial-08, задача А; собирает `tools/scout/trial_bundle.py`): то, без чего `index.html`
// падает при загрузке. Форма — схема; связи между полями — `bundleProblem` (бизнес-правила не в Zod). Остальные поля проходят как есть.

import { z } from "zod";
import { oblastPublishFields } from "@/contracts/trial-dorabotka-worker";

const num = z.number().finite();
const wall = z.enum(["north", "south", "east", "west"]);
// подпись комнаты: `title` — по-русски (как в живом `/demo`), `title_ru`/`title_en` — оба языка, `approx` — ядро заметно меньше контура
const opening = z.looseObject({ kind: z.enum(["door", "window", "opening"]), wall, offset_cm: num, width_cm: num.positive() });
// проём на ребре контура косой комнаты (А2): `edge` — номер ребра `poly`, `offset_cm` — вдоль ребра (`trial_room.poly_openings`)
const polyOpening = z.looseObject({ kind: z.enum(["door", "window", "opening"]), edge: z.number().int().nonnegative(), offset_cm: num,
  width_cm: num.positive() });
const geo = z.looseObject({
  // контур комнаты с косыми стенами — вершины от юго-западного угла ядра, против часовой, и проёмы на его рёбрах (`trial_bundle.with_poly`)
  poly: z.array(z.tuple([num, num])).min(3).max(60).optional(), poly_openings: z.array(polyOpening).max(200).optional(),
  // А3 «толщина стен»: толщина стены у каждого ребра `poly`, см (0 — не нашлась); `wall_mode` — body | strips (запасной способ), `wall_cond` — толщина условная,
  // `wall_note` — строка для служебного режима (`trial_bundle.with_poly`)
  poly_wall_cm: z.array(z.number().min(0).max(150)).max(60).optional(), wall_mode: z.enum(["body", "strips"]).optional(), wall_cond: z.boolean().optional(),
  wall_note: z.string().max(300).optional(),
  // Z82: балкон/лоджия по схеме владельца — у каждого ребра `poly` стена дома / ограждение / стекло (`tools/scout/balkon_kraya.py`)
  poly_edges: z.array(z.looseObject({ kind: z.enum(["wall", "rail", "glass"]), hCm: num.optional() })).max(60).optional(),
  w: num.positive(), d: num.positive(), title: z.string().max(200),
  title_ru: z.string().max(200).optional(), title_en: z.string().max(200).optional(), approx: z.boolean().optional(),
  openings: z.array(opening).max(200),
  radiators: z.array(z.unknown()).max(50),
  // остаток контура за порталом — коробка 3D с его дверями (`trial_room.annexes`, T-20261111-08); x, y — от угла комнаты;
  // `outdoor` — балкон за наружной стеной: плита с ограждением, `wall` — сторона комнаты (`trial_bundle.outdoor_of`, T-20261111-20/2)
  annexes: z.array(z.looseObject({ x: num, y: num, w: num.positive(), d: num.positive(), openings: z.array(opening).max(50),
    outdoor: z.boolean().optional(), wall: wall.optional() })).max(20).optional(),
});
const variant = z.looseObject({
  id: z.string().min(1).max(80), room_id: z.string().regex(/^[a-z0-9-]{1,40}$/), style: z.string().min(1).max(40),
  items: z.array(z.looseObject({ role: z.string().min(1), x: num, y: num })).max(200), pending: z.boolean(), furniture_state: z.string().max(20),
});

export const trialBundle = z.looseObject({
  /** `complete` — ни одной комнаты-цели (гостиные, спальни) в «подбирается»: только тогда задание может стать `done`. */
  /** `furniture_outcome` — итог мебели версии (`trial_bundle.furniture_summary`, совет 104): `none` — ни одна гостиная/спальня не встала
   *  (страница: «Мебель не получилось расставить: … — комнаты показаны без мебели»), `refused` — комнаты и коды причин. Старые пакеты — без него. */
  trial: z.looseObject({
    job_id: z.string(), complete: z.boolean().optional(),
    furniture_outcome: z.looseObject({
      state: z.enum(["ready", "partial", "none", "pending", "no_rooms", "awaiting_confirm"]), total: z.number().int().min(0), ready: z.number().int().min(0),
      pending: z.number().int().min(0),
      /** сколько комнат-целей ждут «Подтвердить планировку» (путь Этажей, версия «стены» без мебели; поля нет — таких нет) */
      awaiting_confirm: z.number().int().min(0).optional(),
      refused: z.array(z.looseObject({ room: z.string(), kind: z.string(), outcome: z.string().nullish(), code: z.string().nullish() })).max(200),
    }).optional(),
    /** `pometki` — правки человека у комнат (`trial_bundle.pometki`, совет 107 § 1; правило то же, что у Э4 `owner-check.ts:roomNotes`): серая «по вашим
     *  цифрам…», жёлтая «…не получилось уложить — поправьте» / «не сходится с листом»; страница пишет строки под планом только агенту с ключом. Нет правок — поля нет. */
    pometki: z.array(z.looseObject({ room: z.string(), name: z.string().max(120).optional(), tone: z.enum(["grey", "yellow"]), text: z.string().min(1).max(400), textEn: z.string().max(400).optional() }))
      .max(400).optional(),   // пределы = `trial_bundle.POMETKA_MAX/POMETKI_MAX` (сборщик режет сам — пакет не отвергнут)
  }),
  room: geo,
  rooms_geo: z.record(z.string(), geo),
  /** По каждой комнате исход мебели: подбирается / готово / отказ / не обставляется (кухня, санузел, прихожая) / ждёт проверки размера
   *  (`awaiting_check`: распознавание пометило «размер не сошёлся» — автоматически не обставляем, агент поправит размер и нажмёт
   *  «Обустроить»; `done` не держит; `awaiting_confirm` — путь Этажей: версия «стены» без мебели, её запустит «Подтвердить планировку»; подбор НЕ идёт,
   *  поэтому не `pending` и `complete` не держит, T-20261130-tur-mebel); `furniture_text` — текст покупателю (у отказа, «не обставляется» и «ждёт проверки» обязателен),
   *  `furniture_text_en` — он же по-английски. */
  apartment_rooms: z.array(z.looseObject({
    id: z.string().min(1).max(40), furniture_state: z.enum(["ready", "pending", "refused", "not_furnished", "awaiting_check", "awaiting_confirm"]),
    furniture_text: z.string().max(300).nullable(), furniture_text_en: z.string().max(300).nullable().optional(),
    /** код для надписи на любом языке: furnished / pending / no_products / no_space / no_space_walkthrough (товары были, места под
     *  диван и ТВ нет; «проходная» — две двери и больше, T-20261110-09) / not_readable / no_entry (на плане нет входа в комнату,
     *  T-20261110-11) / scale_unverified / no_window /
     *  largest_living_only / not_furnished / failed / size_unverified */
    furniture_outcome: z.string().max(40).optional(),
    titleRu: z.string().max(120).optional(), titleEn: z.string().max(120).optional(),
    /** Размерам комнаты можно верить для фото нейросети (`trial_bundle.photo_ok`, T-20261109-34): нет поля — фото нет. */
    photo_ok: z.boolean().optional(),
  })).max(200),
  variants: z.array(variant).min(1).max(200),
  feeds: z.record(z.string(), z.array(z.unknown())),
  rules: z.looseObject({}),
  /** Правило опроса (`rules/quiz.json`): без `questions` ссылка покупателя `?quiz=1` опрос не откроет. */
  quiz: z.looseObject({ questions: z.array(z.unknown()).min(1) }),
});
export type TrialBundle = z.infer<typeof trialBundle>;

/** Первое нарушение связей (код для ответа воркеру) или null. Задание чужое, id повторяются, комнаты варианта нет — страница открыла бы не то. */
export function bundleProblem(b: TrialBundle, jobId: string): string | null {
  if (b.trial.job_id !== jobId) return "wrong_job";
  const vars = b.variants.map((v) => v.id);
  if (new Set(vars).size !== vars.length) return "variant_id_repeated";
  const rooms = b.apartment_rooms.map((r) => r.id);
  if (new Set(rooms).size !== rooms.length) return "room_id_repeated";
  if (b.variants.some((v) => !(v.room_id in b.rooms_geo))) return "variant_without_room";
  if (b.variants.some((v) => v.pending && v.items.length > 0)) return "pending_with_items";
  const textual = new Set(["refused", "not_furnished", "awaiting_check", "awaiting_confirm"]);
  if (b.apartment_rooms.some((r) => textual.has(r.furniture_state) && !r.furniture_text?.trim())) return "refused_without_text";
  const furnished = new Set(b.variants.filter((v) => v.items.length > 0).map((v) => v.room_id));
  if (b.apartment_rooms.some((r) => r.furniture_state === "ready" && !furnished.has(r.id))) return "ready_without_items";
  if (b.apartment_rooms.some((r) => r.furniture_state !== "ready" && furnished.has(r.id))) return "items_in_unfurnished_room";
  if (b.trial.complete && b.apartment_rooms.some((r) => r.furniture_state === "pending")) return "complete_with_pending";
  if (b.apartment_rooms.some((r) => r.titleEn && CYRILLIC.test(r.titleEn))) return "cyrillic_in_english_title";
  if (hasShopField(b)) return "shop_field";
  return null;
}

const CYRILLIC = /[Ѐ-ԯ]/;
// второй замок к очистке сборщика (`trial_bundle.assert_public`). Товар как в /demo (T-20261110-25, владелец 10.11 TG 744): у товара
// предмета (`items[].sku`) и строки ленты — цена, фото-плитка витрины, ссылка https и магазин, только проверенного вида; ключей
// поставщика (`sid`, `mid`, `eid`), служебной прямой ссылки, бренда и прочих `*_url` — нигде; у самого предмета полей товара нет
const NEVER_FIELDS = new Set(["sid", "mid", "eid", "probe_url", "url_direct", "img_hd", "brand"]);
const GOODS_FIELDS = new Set(["url", "shop", "img", "price", "pid"]);
const GOODS_OK: Record<string, (v: unknown) => boolean> = {
  price: (v) => typeof v === "number" && Number.isFinite(v) && v >= 0,
  img: (v) => typeof v === "string" && /^img\/[0-9a-f]{16}\.jpg$/.test(v),
  url: (v) => typeof v === "string" && /^https:\/\/[^\s"'<>`\\]{4,2000}$/.test(v),
  shop: (v) => typeof v === "string" && v.length > 0 && v.length <= 80 && !/[<>"`\\]/.test(v),
  // публичный ключ товара (T-20261118-03/9): `p1:` + 24 hex, на месте товара; ключа поставщика в нём нет (`trial_bundle.pid_of`)
  pid: (v) => typeof v === "string" && /^p1:[0-9a-f]{24}$/.test(v),
};
const keysOf = (o: unknown): [string, unknown][] => (o && typeof o === "object" ? Object.entries(o) : []);
const never = (k: string): boolean => NEVER_FIELDS.has(k) || k.endsWith("_url");
function hasShopField(b: TrialBundle): boolean {
  const badGoods = (o: unknown): boolean => keysOf(o).some(([k, v]) => never(k) || (GOODS_FIELDS.has(k) && v !== null && GOODS_OK[k]?.(v) !== true));
  const badItem = (o: unknown): boolean => keysOf(o).some(([k]) => never(k) || GOODS_FIELDS.has(k));
  const items = b.variants.flatMap((v) => v.items);
  const rows = Object.values(b.feeds).flat();
  return items.some((it) => badItem(it) || badGoods((it as { sku?: unknown }).sku)) || rows.some(badGoods);
}

const lease = { id: z.string(), attempt: z.number().int().positive(), leaseToken: z.string().min(16).max(64) };

/** Тело публикации: `bundle` — ТОЧНЫЕ байты файла строкой, `sha256` — их хеш у воркера (проверяется до записи; сверка с тем, что собрали). */
export const trialBundleIn = z.object({
  ...lease, bundle: z.string().min(2), sha256: z.string().regex(/^[0-9a-f]{64}$/), spentUsd: z.number().nonnegative().max(100).optional(),
});
export type TrialBundleIn = z.infer<typeof trialBundleIn>;

/** Пересборка готового тура «как есть» (оператор, T-20261110-05): от какой версии собрано и точные байты новой. */
export const trialReissueIn = z.object({
  baseVersion: z.number().int().positive(), bundle: z.string().min(2), sha256: z.string().regex(/^[0-9a-f]{64}$/),
});

/** «Перечитать планировку» (оператор, T-20261111-02): какой тур; `requestId` — повтор постановки даёт ту же строку очереди. */
export const trialReparseIn = z.object({
  jobId: z.string().regex(/^[A-Za-z0-9_-]{22}$/), requestId: z.string().regex(/^[A-Za-z0-9_-]{8,64}$/),
});

/** Итог пересборки «Обустроить» (план agent-trial-08, Р1): `id` — id пересборки (её аренда), `jobId` — задание, чья это версия.
 *  `result` — только у пересборки по тексту агента (Р2-текст): план перечитан с размерами из текста, новый `floorplanResult` задания. */
const OP_KEY = /^(s\d{1,3}|u[A-Za-z0-9_-]{6,32})$/;   // = contracts/trial.ts:trialOpeningEditIn.key
const pt2 = z.tuple([z.number().finite(), z.number().finite()]);
const reparseRooms = z.array(z.object({
  panel: z.string().min(1).max(40), from: z.string().min(1).max(60), to: z.string().min(1).max(60),
  anchor: z.object({ x: z.number().finite(), y: z.number().finite() }),
})).max(100);
const reparseOpenings = z.array(z.object({
  panel: z.string().min(1).max(40), key: z.string().regex(OP_KEY), to: z.string().regex(OP_KEY), srcIdx: z.number().int().nonnegative().nullable(),
  srcC: pt2.nullable(), c: pt2,
})).max(200);
export const trialRebuildPublishIn = z.object({
  ...lease, jobId: z.string().regex(/^[A-Za-z0-9_-]{22}$/), bundle: z.string().min(2), sha256: z.string().regex(/^[0-9a-f]{64}$/),
  ...oblastPublishFields,   // `oblast` (Z44 К10): plan версии и заметки слияния
  spentUsd: z.number().nonnegative().max(100).optional(), result: z.unknown().optional(),
  /** Z177 Д (`kontrakt-d.md` § 2): что вызвало версию и какие комнаты страницы пересобраны (id страницы). Необязательны — старый воркер их не шлёт; подсказка, истина — подпись сцены у Е. */
  cause: z.enum(["upload", "edit_room", "edit_opening", "recompute"]).optional(),
  affectedRooms: z.array(z.string().min(1).max(60)).max(60).optional(),   // id страницы не сужаем регуляркой: чужой формат id не должен ронять публикацию
  /** Замеры стадий конвейера, с (`conveyor.py:timings`): хранятся в `trial_rebuilds.progress.timings` — по ним оценка следующих (T-20261111-16). */
  timings: z.record(z.string().max(40), z.number().nonnegative().max(86_400)).refine((t) => Object.keys(t).length <= 30).optional(),
  /** Только `reparse` (T-20261111-02): карта перечитанного плана — снятые комнаты новыми id страницы (ЗАМЕНЯЮТ накопленные) и правки
   *  агента, чьи комнаты/проёмы сменили номер (строки правок переписываются на новые id той же транзакцией, что и версия). */
  reparse: z.object({
    released: z.array(z.string().regex(/^[a-z0-9-]{1,40}$/)).max(40),
    rooms: reparseRooms,
    openings: reparseOpenings,
    /** T-20261111-16/2: масштаб перечитанного (см нового на см прежнего) — им сервер переводит центр проёма в `draft` подтверждённой строки. */
    k: z.number().finite().positive().optional(),
    /** Черновики, ни разу не подтверждённые: та же карта (`rooms`/`openings`) и не легшие с причиной (`dropped`: строка снимается). */
    drafts: z.object({
      rooms: reparseRooms, openings: reparseOpenings,
      dropped: z.array(z.object({ kind: z.enum(["room", "opening"]), panel: z.string().min(1).max(40), key: z.string().min(1).max(60),
        why: z.string().max(200) })).max(200),
    }).optional(),
  }).optional(),
});
export type TrialReparseMap = NonNullable<z.infer<typeof trialRebuildPublishIn>["reparse"]>;
