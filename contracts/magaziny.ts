// Контракт экрана «Каталог → Магазины → магазин → Товары / Фиды» (Z177-n59a; макет v2, согласован владельцем TG 656).
// Ручки только читают снимок каталога (JSON на диске, пишет конвейер c3 `tools/scout/magaziny_snimok.py`): таблиц каталога на проде нет.
// Поля стадий, причин, стилей и ссылок — из справки a5/a9 `T-20261229-z177/konveyer-dlya-lk.md` и сверки c3 `T-20261229-n59/c3-sverka.md` (29.12 17:2x); не придуманы.
// Ключи — латиницей snake_case, надписи для людей — русские значения только там, где их видит владелец (статус магазина, наличие).

import { z } from "zod";

/** Размер страницы товаров (владелец: по 50). */
export const TOVARY_PER_PAGE = 50;
/** Порог «прошёл по стилю» (`rules/demo-swap.json: in_style_min`; не утверждён владельцем — на экране подписывать «наш порог»). Баллы и порог берём из снимка (c3, `stili_porog`). */
export const STIL_POROG = 6.6;
/** Сколько запусков истории «принято товаров» в карточке фида (график макета). */
export const ISTORIYA_DNEJ = 30;
/** Порог карантина feed_guard (`tools/scout/load3.py`): принято меньше 70 % от прошлого успешного. */
export const POROG_KARANTINA_PCT = 70;

/** Шесть стилей витрины, в порядке экрана. */
export const STILI = ["sovremennyj", "minimalizm", "neoklassika", "skandi", "dzhapandi", "loft"] as const;
export const stil = z.enum(STILI);
export type Stil = z.infer<typeof stil>;

/** Статус магазина (c3 § 1.5): Пусто — загрузки были, активных товаров нет (владелец TG 735: ничего из макета не убираем). Успех · Карантин (принято меньше порога, каталог не тронут) · Давно не обновлялся (нет успешной загрузки >3 суток) · Не запускался. «Требуют внимания» = всё, кроме «Успех». */
export const statusMagazina = z.enum(["Успех", "Карантин", "Давно не обновлялся", "Не запускался", "Пусто"]);
export type StatusMagazina = z.infer<typeof statusMagazina>;

/** Откуда и как давно данные. `fidy` — время снимка магазинов/фидов (час); `tovary` — время снимка товаров этого магазина (сутки); `null` — файла нет
 *  или ручка товаров не читала (список магазинов). `ustarel`: фиды старше 3 ч, товары старше 26 ч (c3 § 3) или нужного файла нет. Цифры при этом не прячем. */
export const svezhest = z.object({
  fidy: z.string().nullable(),
  tovary: z.string().nullable(),
  fidy_stale_after_h: z.number(),
  tovary_stale_after_h: z.number(),
  ustarel: z.boolean(),
});
export type Svezhest = z.infer<typeof svezhest>;

// ── Магазины ────────────────────────────────────────────────────────────────

/** Сколько товаров магазина в каждом из четырёх состояний; сумма = `tovarov`. */
export const sostoyaniya = z.object({ model_est: z.number().int(), goden: z.number().int(), ne_goden: z.number().int(), ne_nuzhna: z.number().int() });
export type Sostoyaniya = z.infer<typeof sostoyaniya>;

export const magazin = z.object({
  /** mid магазина (`products.shop_mid`). */
  id: z.number().int(),
  domain: z.string(),
  tovarov: z.number().int(),
  /** Активных товаров в фиде. */
  aktivnyh: z.number().int(),
  /** Активных в наличии; `null` — фид наличие не отдаёт (у hoff.ru, mdm-complect.ru, ormatek.com подтверждённого наличия нет): экран пишет «нет данных», не 0. */
  v_nalichii: z.number().int().nullable(),
  /** «Модель есть» (`sostoyaniya.model_est`, c3 § 1.2) — единственное число «в 3D», совпадает с фильтром «Модель есть»; `v_3d` снимка и «2 506» не показывать. */
  model_est: z.number().int(),
  sostoyaniya,
  /** «Из них принято» — принятые модели (источник a5, TG 870: 1 324 в сумме); `null` — снимок пока не отдаёт, экран пишет «нет данных». */
  model_prinyato: z.number().int().nullable(),
  /** Не годны для 3D (= `sostoyaniya.ne_goden`; у hoff.ru это в основном «в архиве» и «пропал из фида» — в шапке без акцента). */
  ne_godny: z.number().int(),
  /** Когда последний раз успешно обновлён каталог по этому магазину (ISO UTC); `null` — никогда. */
  obnovlen: z.string().nullable(),
  status: statusMagazina,
  /** Фид отдал 0 офферов или активных товаров 0 (c3 § 5). У h-f-l.ru: «Давно не обновлялся» + `pusto` — экран показывает оба. */
  pusto: z.boolean(),
  fidov: z.number().int(),
  /** Строка «Второй фид: не подключён»: у магазина один фид (c3: у divan.ru один фид за всю историю); два и больше — false. */
  vtoroj_fid_ne_podklyuchen: z.boolean(),
  /** Адрес магазина для «Сайт ↗». */
  ssylka_sait: z.string().nullable(),
});
export type Magazin = z.infer<typeof magazin>;

export const magaziniOtvet = z.object({
  svezhest,
  itogo: z.object({ tovarov: z.number().int(), model_est: z.number().int(), /** Сумма принятых по магазинам; `null` — ни один магазин пока не отдаёт. */ model_prinyato: z.number().int().nullable(), trebuyut_vnimaniya: z.number().int() }),
  magaziny: z.array(magazin),
  /** Файлы фидов, которым не нашёлся магазин (c3 `fajly_fidov.bez_magazina`): строкой «Фид без магазина: пусто».
   *  `null` — снимок не знает файлов фидов вовсе (нет снимка или нет `feed-freshness.json`, c3 тогда пишет `[]`): «не знаю», а не «потерянных нет» (Z4216). */
  fidy_bez_magazina: z.array(z.object({ fid: z.string(), offerov: z.number().int(), data_fajla: z.string().nullable() })).nullable(),
});
export type MagaziniOtvet = z.infer<typeof magaziniOtvet>;

// ── Фиды ────────────────────────────────────────────────────────────────────

/** Итог последнего запуска: ok — загружен; shrunk — карантин; stale — файл магазина давно не обновлялся; net_zapuskov — запусков нет; empty — принято 0. */
export const itogFida = z.enum(["ok", "shrunk", "stale", "empty", "net_zapuskov"]);
export type ItogFida = z.infer<typeof itogFida>;

export const fid = z.object({
  /** Откуда фид: «Гдеслон», «свой загрузчик (advcake)»; `null` — снимок не сказал. Адрес файла (с ключом в пути) наружу не отдаём. */
  istochnik: z.string().nullable(),
  /** Устойчивый номер фида внутри магазина; сейчас у каждого магазина один фид — `<mid>-1`. */
  id: z.string(),
  /** Адрес файла фида; снимок его не отдаёт — `null` (экран пишет «<домен>/…»). */
  url: z.string().nullable(),
  /** Последний запуск (ISO UTC); `null` — запусков не было. */
  zagruzhen: z.string().nullable(),
  /** Последняя успешная загрузка в каталог (ISO UTC) и сколько принято тогда. */
  poslednij_uspeshnyj: z.object({ kogda: z.string().nullable(), prinyato: z.number().int().nullable() }),
  itog: itogFida,
  /** `true` = карантин: каталог не тронут, цены и наличие вчерашние. */
  karantin: z.boolean(),
  /** Загрузку приняли принудительно (последний запуск). */
  prinuditelno: z.boolean(),
  /** mid магазина. */
  magazin: z.number().int(),
  /** Взято из файла (офферов) / принято в каталог / принято при прошлом успешном. */
  vzyato: z.number().int(),
  prinyato: z.number().int(),
  bylo: z.number().int(),
  /** Расписание загрузки словами («каждый день 06:00»); `null` — конвейер пока не отдаёт, экран пишет «нет данных». Не выдумываем. */
  raspisanie: z.string().nullable(),
  /** Ближайший старт ежедневного цикла (ISO UTC); `null` — снимок не отдаёт. */
  sleduyushchij_start: z.string().nullable(),
  /** Файл фида: дата файла (как в снимке, часовой пояс не подтверждён), офферов, fresh|stale; `null` — файла не нашли. */
  fajl: z.object({ data_fajla: z.string().nullable(), offerov: z.number().int(), sostoyanie: z.string() }).nullable(),
  /** Кнопка «Принять всё равно» (владелец TG 735 — остаётся в макете). `false` — приёмки в конвейере ещё нет: экран показывает кнопку с пометкой «скоро». Ручка только читает. */
  prinyat_dostupno: z.boolean(),
  /** Принято / было × 100; `null` — не с чем сравнить. */
  dolya_pct: z.number().nullable(),
  porog_pct: z.number(),
  /** Товаров магазина в базе (все статусы). */
  tovarov: z.number().int(),
  /** Запусков всего в снимке (≤ 60) и история «принято» по дням, не больше 30, от старых к новым. */
  istoriya: z.array(z.object({ data: z.string(), prinyato: z.number().int(), itog: itogFida })),
});
export type Fid = z.infer<typeof fid>;

export const fidyOtvet = z.object({ svezhest, /** Сколько фидов у магазина и «второй не подключён» (то же, что в списке магазинов). */ fidov: z.number().int(), vtoroj_fid_ne_podklyuchen: z.boolean(), fidy: z.array(fid) });
export type FidyOtvet = z.infer<typeof fidyOtvet>;

// ── Товары ──────────────────────────────────────────────────────────────────

/** Пять стадий пути в 3D, по порядку конвейера. */
export const STADII = ["vybor", "zagruzka", "gabarity", "stili", "model"] as const;
export const stadiya = z.enum(STADII);
export type Stadiya = z.infer<typeof stadiya>;

/** ok ✓ прошёл · net ✕ не прошёл · zhdet ⏳ в работе · ne_doshel ○ не дошёл (предыдущая стадия не пройдена) · ne_nuzhno — не нужна (модель не нужна). Из снимка: ok/fail/wip/wait/na. */
export const stadiyaStatus = z.enum(["ok", "zhdet", "net", "ne_doshel", "ne_nuzhno"]);
export type StadiyaStatus = z.infer<typeof stadiyaStatus>;

export const nalichie = z.enum(["есть", "нет", "?"]);
export type Nalichie = z.infer<typeof nalichie>;

/** Общее состояние товара: модель есть · годен (стадии 1–4 пройдены, модель ещё не готова; слово «годен» ждёт формулировки №2) · не годен · модель не нужна. */
export const sostoyanie = z.enum(["model_est", "goden", "ne_goden", "ne_nuzhna"]);
export type Sostoyanie = z.infer<typeof sostoyanie>;

/** Одна стадия пути. `tekst` — причина этой стадии словами снимка («ждёт вырезки», «нет габаритов»); `null` — сказать нечего. `kogda` — время последнего изменения исходной метки стадии (ISO UTC), не «с какого часа в стадии»: подпись «по последней проверке»; `null` — метки нет. */
export const stadiyaTovara = z.object({ stadiya, status: stadiyaStatus, tekst: z.string().nullable(), kogda: z.string().nullable() });
export type StadiyaTovara = z.infer<typeof stadiyaTovara>;

/** Проверка владельцем (TG 872): ждёт проверки — модель есть, приёмки нет; проверен; ждёт переделки — брак. `null` — не «Модель есть» или хранилище приёмки пока не подключено (экран: «нет данных»). */
export const statusProverki = z.enum(["ozhidaet_proverki", "proveren", "ozhidaet_peredelki"]);
export type StatusProverki = z.infer<typeof statusProverki>;

/** Итог владельца по текущей модели (Z177-n99; единственный источник — `lib/mesh-audit/marks.ownerStatus`): ждёт проверки · проверен · брак (идёт переделка) · не брак (брак снят) ·
 *  замена (переделки кончились — третье «Брак» = «нужна замена товара или фото», модель отвяжется). Экран рисует плашку по `itog`, а не по трём значениям `status_proverki`. */
export const itog = z.enum(["ozhidaet", "proveren", "brak", "ne_brak", "zamena"]);
export type Itog = z.infer<typeof itog>;

export const tovar = z.object({
  /** `<mid>_<external_id>` — он же id модели на сайте. */
  id: z.string(),
  nazvanie: z.string(),
  artikul: z.string().nullable(),
  /** Цена, ₽; `null` — не указана. */
  cena: z.number().nullable(),
  /** Адрес картинки магазина (https); `null` — нет фото (136 товаров) → заглушка. Показ с чужого CDN из кабинета не проверен (hotlink). */
  preview: z.string().nullable(),
  /** id фида (`fid.id`). */
  fid: z.string(),
  nalichie,
  /** Ровно 5 элементов в порядке STADII. */
  put3d: z.array(stadiyaTovara).length(5),
  sostoyanie,
  /** Причина «почему нет 3D»: первая +N («ждёт поворота +1», как отдаёт снимок); `null` — причины нет. У «Модель есть» всегда `null`, замечание — в `zamechanie`. */
  prichina: z.string().nullable(),
  /** У «Модель есть»: замечание вместо причины («нет в наличии», «ждёт оценки фото»); значок, не ✅ чистый (a5 § 9). */
  zamechanie: z.string().nullable(),
  status_proverki: statusProverki.nullable(),
  /** Итог владельца из пяти значений; `null` — не «Модель есть» или хранилище приёмки не отвечает («нет данных»). */
  itog: itog.nullable(),
  /** Ключ модели, которую видит экран (поколение в приёмке мешей); экран возвращает его в теле отметки — защита «модель обновилась». `null` — товара нет в приёмке (отметка недоступна). */
  gk: z.string().nullable(),
  /** Сколько дней товар стоит на текущем этапе ведомости; `null` — снимок пока не отдаёт (экран: «нет данных»). */
  vozrast_v_etape_dnej: z.number().int().nullable(),
  /** Карточка товара в магазине (`direct_url`, с `?erid=`). */
  ssylka_sait: z.string().nullable(),
});
export type Tovar = z.infer<typeof tovar>;

/** Фильтры списка: подстрока в названии/артикуле, фид, наличие, состояние. Страницы — с 1, по 50. */
export const tovaryZapros = z.object({
  q: z.string().trim().max(100).optional(),
  fid: z.string().max(64).optional(),
  nalichie: nalichie.optional(),
  sostoyanie: sostoyanie.optional(),
  /** Только товары с этим статусом проверки. */
  status: statusProverki.optional(),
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
  /** Кто и когда отметил товар («проверен» или «брак»); `null` — отметки нет. */
  proverka: z.object({ kto: z.string(), kogda: z.string(), /** «Что не так» владельца к «Брак» (≤300, без разметки); только при браке/замене, после «Не брак» — `null`. */ brak_comment: z.string().max(300).nullable().optional() }).nullable(),
  /** Тип товара (роль): «диван», «шкаф»… */
  tip: z.string().nullable(),
  /** Габариты, см; `null` — снимок c3 пока не отдаёт (экран: «нет данных»). */
  gabarity: z.object({ w: z.number(), d: z.number(), h: z.number() }).nullable(),
  /** Оценки по шести стилям (0–10) и порог 6,6 («наш порог», не утверждён владельцем); `null` — снимок баллов пока не отдаёт (экран: порог и шесть строк с «нет данных», не числа). */
  stili: z
    .object({ porog: z.number(), ocenki: z.array(z.object({ stil, ocenka: z.number().nullable(), proshel: z.boolean().nullable() })), ocenen_kogda: z.string().nullable() })
    .nullable(),
  /** Главный стиль (`top_style`), ключ из STILI; `null` — не оценён. Баллов по стилям и порога 6,6 в снимке нет и на экране не показываем (c2 п.5). */
  stil: stil.nullable(),
  /** Наличие подробно: чем подтверждено и когда. «карточка» — проба страницы магазина; «фид» — только флаг фида; «нет» — не проверено. */
  nalichie_svedeniya: z.object({ osnovanie: z.enum(["kartochka", "fid", "net"]), provereno_kogda: z.string().nullable(), fid_videl_kogda: z.string().nullable() }),
  /** Статус в каталоге: active / missing / archived. */
  status_kataloga: z.enum(["active", "missing", "archived"]),
  fid_domain: z.string(),
  /** Этап ведомости (1–10) и его код как есть — для разбора («site_blocked:[…]», «photo_not_assessed»). */
  etap: z.number().int().nullable(),
  kod: z.string().nullable(),
  /** Исходник модели `/test/mesh-pilot10/<id>/model.glb` (публичный) — только где состояние «Модель есть» и снимок отметил её опубликованной (`v_3d`); иначе `null`. Лёгкой копии `/rt/` в снимке нет. */
  ssylka_3d: z.string().nullable(),
  /** Причины непрохода: из кода ведомости; для «модель не допущена» — все коды допуска по порядку справочника, код как есть + фраза (неизвестный — «причина: <код>»). */
  prichiny: z.array(z.object({ kod: z.string(), fraza: z.string() })),
  /** Замечания у готового (огрехи ведомости), словами. */
  zamechaniya: z.array(z.string()),
});
export type TovarKarta = z.infer<typeof tovarKarta>;

export const tovarKartaOtvet = z.object({ svezhest, tovar: tovarKarta });
export type TovarKartaOtvet = z.infer<typeof tovarKartaOtvet>;

/** POST …/tovary/<id>/otmetka (Z177-n59л): отметка владельца. proveren — принял; brak — в переделку; ne_brak — снять брак.
 *  `gk` — ключ модели, который экран получил вместе с карточкой (`tovar.gk`): модель за это время пересобрали → 409 `stale` «модель обновилась, обновите страницу», запись не делается (Z177-n99, a8). */
/** `comment` — «Что не так», только к «Брак»; необязательный: сервер уберёт разметку и обрежет до 300 знаков, при других действиях игнорирует. */
export const otmetkaZapros = z.object({ action: z.enum(["proveren", "brak", "ne_brak"]), gk: z.string().min(1).max(200), comment: z.string().max(5000).optional() });
export type OtmetkaZapros = z.infer<typeof otmetkaZapros>;
export const otmetkaOtvet = z.object({
  ok: z.literal(true),
  id: z.string(),
  status_proverki: statusProverki,
  /** Итог из пяти значений после записи. */
  itog,
  kto: z.string().nullable(),
  kogda: z.string().nullable(),
  /** Тот же ключ модели (не менялся). */
  gk: z.string(),
  /** Уже было так — повторное нажатие ничего не изменило. */
  povtor: z.literal(true).optional(),
});
export type OtmetkaOtvet = z.infer<typeof otmetkaOtvet>;
/** Коды отказа ручки отметки (поле `error`); экран пишет фразу по коду, а не по числу 409. */
export const otmetkaOshibkaKod = z.enum([
  "bad_body", "forbidden", "not_found", "net_modeli", "stale", "state_conflict", "brak_stoit", "pending", "queued", "limit", "hranilishche_ne_podklyucheno", "server_error",
]);
export type OtmetkaOshibkaKod = z.infer<typeof otmetkaOshibkaKod>;

// ── Снимок: ровно то, что пишет `tools/scout/magaziny_snimok.py` (ветка c3/z177-n59-snimok), образец `T-20261229-z195/snimok/` ─────────

/** Запуск фида (`catalog_import_runs`). Время — как в базе: «2026-12-29 11:38:39.23822+00». */
export const snimokZapusk = z.object({
  data: z.string(),
  vremya: z.string().nullable().default(null),
  vzyato: z.number(),
  prinyato: z.number(),
  dubli: z.number().default(0),
  bylo: z.number().nullable().default(null),
  procent: z.number().nullable().default(null),
  itog: z.string(),
  karantin: z.boolean().default(false),
  prinuditelno: z.boolean().default(false),
});
export type SnimokZapusk = z.infer<typeof snimokZapusk>;

export const snimokMagazin = z.object({
  mid: z.number().int(),
  magazin: z.string(),
  tovarov: z.number(),
  aktivnyh: z.number(),
  v_nalichii: z.number(),
  v_3d: z.number().default(0),
  sostoyaniya: z.object({ model_est: z.number(), goden_net_modeli: z.number(), ne_goden: z.number(), ne_nuzhna: z.number() }),
  obnovlen: z.string().nullable(),
  status: z.enum(["ok", "karantin", "ustarel", "net_zapuskov"]),
  /** Принятые модели магазина (a5: привязка ready + published_3d + mesh_status ready); снимок пока не отдаёт — нет поля = null. */
  model_prinyato: z.number().int().nullable().default(null),
  pusto: z.boolean().default(false),
  fidov: z.number().default(1),
  /** Список фидов магазина (c3): источник и состояние файла; адрес с ключом наружу не отдаём. */
  fidy_spisok: z.array(z.object({ fid: z.string().optional(), istochnik: z.string().nullable().optional() }).passthrough()).default([]),
  zapuskov: z.number().default(0),
  posledniy_zapusk: snimokZapusk.nullable().default(null),
});
export type SnimokMagazin = z.infer<typeof snimokMagazin>;

/** Расписание ежедневного цикла (c3: cron pakardev `40 10 * * *`, загрузка в базу около 11:30). */
export const snimokRaspisanie = z.object({ cron: z.string(), posledniaya_zagruzka: z.string().nullable().default(null), sleduyushchij_start: z.string().nullable().default(null), zagruzka_okolo: z.string().nullable().default(null) });
export const snimokFajlFida = z.object({ fid: z.string(), sostoyanie: z.string(), offerov: z.number(), data_fajla: z.string().nullable().default(null), mids: z.array(z.number()).default([]), bez_magazina: z.boolean().default(false) });

/** `magaziny.json` — раз в час. `fidy` — запуски по mid, новые первыми. */
export const snimokMagaziny = z.object({
  sdelano: z.string(),
  raspisanie: snimokRaspisanie.nullable().default(null),
  fajly_fidov: z.array(snimokFajlFida).default([]),
  stili_porog: z.number().default(STIL_POROG),
  magaziny: z.array(snimokMagazin),
  fidy: z.record(z.string(), z.array(snimokZapusk)).default({}),
});
export type SnimokMagaziny = z.infer<typeof snimokMagaziny>;

/** Знак стадии в снимке: ok ✅ · fail ❌ · wip ⏳ · wait ○ · na — (не нужна). */
export const snimokZnak = z.enum(["ok", "fail", "wip", "wait", "na"]);
export const snimokStadiya = z.object({ znak: snimokZnak, prichina: z.string().default(""), s: z.string().nullable().default(null) });

export const snimokTovar = z.object({
  mid: z.number().int(),
  eid: z.string(),
  model_id: z.string(),
  article: z.string().nullable().default(null),
  name: z.string(),
  rol: z.string().nullable().default(null),
  price: z.number().nullable().default(null),
  status: z.string().default("active"),
  nalichie: z.enum(["in_stock", "out_of_stock", "unknown"]),
  proverka: z.string().nullable().default(null),
  videli: z.string().nullable().default(null),
  foto: z.string().nullable().default(null),
  ssylka: z.string().nullable().default(null),
  stil: z.string().nullable().default(null),
  /** Баллы по шести стилям (ключи — русские названия), `{}` — «ждёт оценки»; сырые, не калиброванные (c3). */
  stili: z.record(z.string(), z.number()).default({}),
  stili_goden: z.array(z.string()).default([]),
  zamechanie: z.string().default(""),
  stadii: z.object({ vybor: snimokStadiya, zagruzka: snimokStadiya, gabarity: snimokStadiya, stili: snimokStadiya, model: snimokStadiya }),
  dostig: z.number().default(0),
  sostoyanie: z.enum(["model_est", "goden_net_modeli", "ne_goden", "ne_nuzhna"]),
  prichina: z.string().default(""),
  vedomost: z.object({ etap: z.number().nullable().default(null), itog: z.string().default(""), kod: z.string().default(""), ogrehi: z.array(z.string()).default([]) }),
  v_3d: z.boolean().default(false),
});
export type SnimokTovar = z.infer<typeof snimokTovar>;

/** `tovary-<mid>.json` — раз в сутки, по файлу на магазин (hoff.ru ≈ 22 МБ). */
export const snimokTovaryFajl = z.object({ sdelano: z.string(), mid: z.number().int(), magazin: z.string(), tovary: z.array(z.unknown()) });
export type SnimokTovaryFajl = z.infer<typeof snimokTovaryFajl>;
