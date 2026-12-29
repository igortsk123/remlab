// Контракт экрана «Каталог → Магазины → магазин → Товары / Фиды» (Z177-n59a; макет v2, согласован владельцем TG 656).
// Ручки только читают снимок каталога (JSON на диске, пишет конвейер на pakardev — c3): таблиц каталога на проде нет.
// Ключи — латиницей (как в других файлах проекта), надписи для людей — русские значения только там, где их видит владелец (статус магазина).

import { z } from "zod";

/** Размер страницы товаров (владелец: по 50). */
export const TOVARY_PER_PAGE = 50;
/** Порог «прошёл по стилю» (`rules/demo-swap.json: in_style_min`). */
export const STIL_POROG = 6.6;
/** Сколько дней истории «принято товаров» в карточке фида (график макета). */
export const ISTORIYA_DNEJ = 30;

/** Шесть стилей витрины, в порядке экрана. */
export const STILI = ["sovremennyj", "minimalizm", "neoklassika", "skandi", "dzhapandi", "loft"] as const;
export const stil = z.enum(STILI);
export type Stil = z.infer<typeof stil>;

/** Статус магазина по последнему запуску его фида. «Требуют внимания» = всё, кроме «Успех». */
export const statusMagazina = z.enum(["Успех", "Карантин", "Пусто", "Устарел"]);
export type StatusMagazina = z.infer<typeof statusMagazina>;

/** Откуда и как давно данные: время снятия снимка (ISO UTC). `null` — файла снимка нет. Экран показывает «данные на …» и предупреждает, если старше `staleAfterH`. */
export const svezhest = z.object({
  fidy: z.string().nullable(),
  tovary: z.string().nullable(),
  /** Через сколько часов снимок считается устаревшим: фиды 3, товары 30. */
  fidy_stale_after_h: z.number(),
  tovary_stale_after_h: z.number(),
  /** `true`, если хотя бы одного из двух снимков нет или он старше своего срока. */
  ustarel: z.boolean(),
});
export type Svezhest = z.infer<typeof svezhest>;

// ── Магазины ────────────────────────────────────────────────────────────────

export const magazin = z.object({
  /** mid магазина (`products.shop_mid`). */
  id: z.number().int(),
  domain: z.string(),
  tovarov: z.number().int(),
  /** Моделей допущено к показу (`offer_asset_binding.status = ready`). */
  v3d: z.number().int(),
  /** Активных товаров в наличии. */
  nalichie: z.number().int(),
  /** Не годны для 3D (состояние `ne_goden`). */
  ne_godny: z.number().int(),
  /** Когда последний раз обновлён каталог по этому фиду (ISO UTC, последняя успешная загрузка в базу); `null` — никогда. */
  obnovlen: z.string().nullable(),
  status: statusMagazina,
  fidov: z.number().int(),
  /** Адрес магазина для «Сайт ↗». */
  ssylka_sait: z.string().nullable(),
});
export type Magazin = z.infer<typeof magazin>;

export const magaziniOtvet = z.object({
  svezhest,
  itogo: z.object({ tovarov: z.number().int(), v3d: z.number().int(), trebuyut_vnimaniya: z.number().int() }),
  magaziny: z.array(magazin),
});
export type MagaziniOtvet = z.infer<typeof magaziniOtvet>;

// ── Фиды ────────────────────────────────────────────────────────────────────

/** Итог последнего запуска: ok — загружен; shrunk — карантин (принято меньше порога от прошлого успешного); stale — файл магазина устарел; empty — файл пустой. */
export const itogFida = z.enum(["ok", "shrunk", "stale", "empty"]);
export type ItogFida = z.infer<typeof itogFida>;

export const fid = z.object({
  /** Устойчивый номер фида внутри магазина; сейчас у каждого магазина один фид — `<mid>-1`. */
  id: z.string(),
  /** Адрес файла фида; `null`, если снимок его не отдал (экран пишет «hoff.ru/…» по домену магазина). */
  url: z.string().nullable(),
  /** Последняя загрузка в базу (ISO UTC); `null` — не загружался. */
  zagruzhen: z.string().nullable(),
  /** Последняя успешная загрузка (ISO UTC) и сколько принято тогда. */
  poslednij_uspeshnyj: z.object({ kogda: z.string().nullable(), prinyato: z.number().int().nullable() }),
  itog: itogFida,
  /** `true` = карантин: каталог не тронут, цены и наличие вчерашние. */
  karantin: z.boolean(),
  /** mid магазина. */
  magazin: z.number().int(),
  /** Взято из файла (офферов). */
  vzyato: z.number().int(),
  /** Принято в каталог. */
  prinyato: z.number().int(),
  /** Принято / было при прошлом успешном × 100 (порог карантина — 70). */
  dolya_pct: z.number().nullable(),
  /** Порог карантина, %. */
  porog_pct: z.number(),
  /** Товаров фида в базе (все статусы). */
  tovarov: z.number().int(),
  /** История: принято по дням, не больше 30, от старых к новым. */
  istoriya: z.array(z.object({ data: z.string(), prinyato: z.number().int(), itog: itogFida })),
});
export type Fid = z.infer<typeof fid>;

export const fidyOtvet = z.object({ svezhest, fidy: z.array(fid) });
export type FidyOtvet = z.infer<typeof fidyOtvet>;

// ── Товары ──────────────────────────────────────────────────────────────────

/** Пять стадий пути в 3D, по порядку конвейера. */
export const STADII = ["vybor", "zagruzka", "gabarity", "stili", "model"] as const;
export const stadiya = z.enum(STADII);
export type Stadiya = z.infer<typeof stadiya>;

/** ok ✓ прошёл · net ✕ не прошёл · zhdet ⏳ в работе · ne_doshel ○ не дошёл (предыдущая стадия не пройдена) · ne_nuzhno — стадия не нужна (ковёр плоскостью и т.п.). */
export const stadiyaStatus = z.enum(["ok", "zhdet", "net", "ne_doshel", "ne_nuzhno"]);
export type StadiyaStatus = z.infer<typeof stadiyaStatus>;

export const nalichie = z.enum(["есть", "нет", "?"]);
export type Nalichie = z.infer<typeof nalichie>;

/** Общее состояние товара: модель есть · годен (модели ещё нет) · не годен · модель не нужна. */
export const sostoyanie = z.enum(["model_est", "goden", "ne_goden", "ne_nuzhna"]);
export type Sostoyanie = z.infer<typeof sostoyanie>;

/** Одна стадия пути. `tekst` — короткая фраза для карточки («активен, в наличии», «ждёт поворота»); `null`, если сказать нечего. */
export const stadiyaTovara = z.object({ stadiya, status: stadiyaStatus, tekst: z.string().nullable() });
export type StadiyaTovara = z.infer<typeof stadiyaTovara>;

export const tovar = z.object({
  /** `<mid>_<external_id>` — он же id модели на сайте. */
  id: z.string(),
  nazvanie: z.string(),
  artikul: z.string().nullable(),
  /** Цена, ₽; `null` — не указана. */
  cena: z.number().nullable(),
  /** Адрес картинки (https, `image_url_hd`, иначе `image_url`); `null` или фото мёртвое — экран рисует заглушку. */
  preview: z.string().nullable(),
  /** id фида (`fid.id`). */
  fid: z.string(),
  nalichie,
  /** Ровно 5 элементов в порядке STADII. */
  put3d: z.array(stadiyaTovara).length(5),
  sostoyanie,
  /** Причина первой непройденной стадии, 1–2 слова (+ «+N», если причин несколько); `null`, если всё в порядке. */
  prichina: z.string().nullable(),
  /** Карточка товара в магазине (`direct_url`). */
  ssylka_sait: z.string().nullable(),
});
export type Tovar = z.infer<typeof tovar>;

/** Фильтры списка: подстрока в названии/артикуле, фид, наличие, состояние. Страницы — с 1, по 50. */
export const tovaryZapros = z.object({
  q: z.string().trim().max(100).optional(),
  fid: z.string().max(64).optional(),
  nalichie: nalichie.optional(),
  sostoyanie: sostoyanie.optional(),
  page: z.coerce.number().int().min(1).max(100000).default(1),
});
export type TovaryZapros = z.infer<typeof tovaryZapros>;

export const tovaryOtvet = z.object({
  svezhest,
  magazin: z.object({ id: z.number().int(), domain: z.string() }),
  /** Сколько товаров подошло под фильтры / сколько всего у магазина. */
  naideno: z.number().int(),
  vsego: z.number().int(),
  page: z.number().int(),
  per_page: z.number().int(),
  stranic: z.number().int(),
  items: z.array(tovar),
});
export type TovaryOtvet = z.infer<typeof tovaryOtvet>;

// ── Карточка товара ─────────────────────────────────────────────────────────

export const tovarKarta = tovar.extend({
  /** Тип товара (роль): «диван», «шкаф»… */
  tip: z.string().nullable(),
  /** Габариты, см (ширина × глубина × высота); `null`, если нет. */
  gabarity: z.object({ w: z.number(), d: z.number(), h: z.number() }).nullable(),
  /** Оценки по шести стилям (0–10) + порог прохождения; `null` — не оценён (обувницы, модули и т.п. — «не оценён», а не «не прошёл»). */
  stili: z
    .object({ porog: z.number(), ocenki: z.array(z.object({ stil, ocenka: z.number().nullable(), proshel: z.boolean().nullable() })), ocenen_kogda: z.string().nullable() })
    .nullable(),
  /** Наличие подробно: чем подтверждено и когда. */
  nalichie_svedeniya: z.object({ osnovanie: z.enum(["kartochka", "fid", "net"]), provereno_kogda: z.string().nullable(), fid_videl_kogda: z.string().nullable() }),
  /** Статус в каталоге: active / missing / archived. */
  status_kataloga: z.enum(["active", "missing", "archived"]),
  fid_domain: z.string(),
  /** Адрес 3D-модели (`/rt/<id>.glb`) — только если опубликована; иначе `null`. */
  ssylka_3d: z.string().nullable(),
  /** Все причины непрохода модели: код как есть + фраза (неизвестный код — фраза «причина: <код>»). */
  prichiny: z.array(z.object({ kod: z.string(), fraza: z.string() })),
});
export type TovarKarta = z.infer<typeof tovarKarta>;

export const tovarKartaOtvet = z.object({ svezhest, tovar: tovarKarta });
export type TovarKartaOtvet = z.infer<typeof tovarKartaOtvet>;

// ── Снимок (то, что пишет конвейер c3 и читает сервер; ручки наружу этих полей не отдают как есть) ──────────────────

/** `magaziny-fidy.json` — раз в час. Время снятия — `snyat` (ISO UTC). */
export const snimokFidyFid = z.object({
  mid: z.number().int(),
  magazin: z.string(),
  fid_url: z.string().nullable().default(null),
  itog: itogFida,
  zagruzhen_utc: z.string().nullable(),
  uspeshnyj_utc: z.string().nullable(),
  uspeshnyj_prinyato: z.number().int().nullable(),
  vzyato: z.number().int(),
  prinyato: z.number().int(),
  dolya_pct: z.number().nullable(),
  tovarov: z.number().int(),
  aktivnyh: z.number().int(),
  v_nalichii: z.number().int(),
  modelej_dopusheno: z.number().int(),
  istoriya: z.array(z.object({ data: z.string(), prinyato: z.number().int(), itog: itogFida })).default([]),
});
export type SnimokFidyFid = z.infer<typeof snimokFidyFid>;
export const snimokFidy = z.object({ snyat: z.string(), fidy: z.array(snimokFidyFid) });
export type SnimokFidy = z.infer<typeof snimokFidy>;

/** Строка `magaziny-tovary.json` — раз в сутки. Названия полей — как в `tovary-stadii-c3.md` § 6 там, где поле есть в базе. */
export const snimokTovar = z.object({
  shop_mid: z.number().int(),
  external_id: z.string(),
  name: z.string(),
  article: z.string().nullable().default(null),
  cat_role: z.string().nullable().default(null),
  price_rub: z.number().nullable().default(null),
  status: z.enum(["active", "missing", "archived"]),
  availability_state: z.enum(["in_stock", "out_of_stock", "unknown"]),
  stock_probe_at: z.string().nullable().default(null),
  last_seen: z.string().nullable().default(null),
  photo_alive: z.boolean().nullable().default(null),
  image_url_hd: z.string().nullable().default(null),
  image_url: z.string().nullable().default(null),
  direct_url: z.string().nullable().default(null),
  w_cm: z.number().nullable().default(null),
  d_cm: z.number().nullable().default(null),
  h_cm: z.number().nullable().default(null),
  scores: z.record(z.string(), z.number()).nullable().default(null),
  scored_at: z.string().nullable().default(null),
  published_3d: z.boolean().default(false),
  /** Пять статусов стадий по порядку STADII (считает конвейер: «стадия идёт следом, только если предыдущая ✓»). */
  stadii: z.array(stadiyaStatus).length(5),
  /** Короткие фразы стадий (по порядку), `null` — нет. */
  stadii_tekst: z.array(z.string().nullable()).length(5).default([null, null, null, null, null]),
  sostoyanie,
  /** Коды причин модели (`offer_asset_binding.reasons`). */
  model_reasons: z.array(z.string()).default([]),
});
export type SnimokTovar = z.infer<typeof snimokTovar>;
export const snimokTovary = z.object({ snyat: z.string(), tovary: z.array(snimokTovar) });
export type SnimokTovary = z.infer<typeof snimokTovary>;
