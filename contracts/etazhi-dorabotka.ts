// Контракт «Доработать» на этажах (план etazhi-dorabotka-01, T-20261208-23, ручки под страницу — T-20261208-43): тела ручек
// `/api/etazhi/dorabotka` (страница), `…/reshenie` (решение человека) и `…/worker` (воркер DEV). Числа потолков — `lib/etazhi/dorabotka.json`.

import { z } from "zod";
import CFG from "@/lib/etazhi/dorabotka.json";

/** Короче — «пусто» (совет 262, п.4). Кнопка на странице строже: 3 буквы или цифры (`lib/etazhi/stranica/dorabotka-tekst.ts`, тест сверяет числа). */
export const DORABOTKA_TEKST_MIN = 3;

export const dorabotkaSlug = z.string().regex(/^[a-z0-9][a-z0-9-]{0,79}$/);
const metry = z.number().finite().min(-1000).max(1000);
const versiya = z.number().int().min(1).max(999);

/** Рамка в метрах плана (x вправо, y вниз) или «весь план». */
export const dorabotkaOblast = z.union([
  z.literal("ves_plan"),
  z.object({ x1: metry, y1: metry, x2: metry, y2: metry }).strict()
    .refine((r) => r.x2 > r.x1 && r.y2 > r.y1, { message: "empty frame" }),
]);

export const dorabotkaIn = z.object({
  stranica: dorabotkaSlug,
  list: dorabotkaSlug,
  /** Версия листа, поверх которой правим: 1 — как на странице, 2+ — прежняя доработка. Должна быть показанной сейчас. */
  baza: versiya.default(1),
  /** Этаж плана (`levels[].id`); null — первый. */
  uroven: z.string().regex(/^[A-Za-z0-9_.-]{1,40}$/).nullable().default(null),
  oblast: dorabotkaOblast,
  tekst: z.string().trim().min(DORABOTKA_TEKST_MIN).max(CFG.tekst_max),
  request_id: z.string().regex(/^[A-Za-z0-9_-]{8,64}$/),
}).strict();

/** Решение человека: по итогу запроса («оставить» / «отменить», оно же отмена запроса из очереди) или возврат прежней версии листа. */
export const dorabotkaReshenieIn = z.union([
  z.object({
    id: z.string().min(1).max(128),
    delo: z.enum(["ostavit", "otmenit"]),
    /** «Доработать ещё»: итог принят ради следующей доработки — в истории серая пометка. */
    pered_novoj: z.boolean().optional(),
  }).strict(),
  z.object({ stranica: dorabotkaSlug, list: dorabotkaSlug, delo: z.literal("vernut"), versiya }).strict(),
]);

/** Итог проверки «вне рамки не тронуто» (по id, байт в байт): запись для разбора, не отказ (владелец, TG 4645). */
export const dorabotkaVne = z.object({
  n: z.number().int().nonnegative(),
  elementy: z.array(z.object({ uroven: z.string(), vid: z.string(), id: z.string(), chto: z.string() })).max(200),
});

const tochka = z.tuple([metry, metry]);
const tochki = z.array(tochka).min(2).max(200).nullable();

/** Что изменилось в плане ЦЕЛИКОМ — сравнение старого и нового по геометрии с допуском, не по id (`dorabotka_core.izmeneniya`).
 *  Только по этому списку страница подсвечивает и считает «вне рамки». Точки — в метрах плана: стена и лестница — 2 конца оси,
 *  проём — 2 конца вдоль стены, комната / подпись / площадь — контур комнаты, мебель — 4 угла. */
export const dorabotkaIzmenenie = z.object({
  uroven: z.string().max(80),
  vid: z.enum(["stena", "proem", "komnata", "podpis", "ploshchad", "mebel", "lestnica"]),
  chto: z.enum(["izmeneno", "udaleno", "dobavleno"]),
  v_ramke: z.boolean(),
  bylo: tochki,
  stalo: tochki,
}).strict();

export const dorabotkaWorkerIn = z.discriminatedUnion("ishod", [
  z.object({
    ishod: z.literal("gotovo"),
    id: z.string(), lease: z.string(),
    versiya: z.number().int().min(2).max(999),
    plan: z.record(z.string(), z.unknown()),
    result: z.record(z.string(), z.unknown()),
    /** План и сборка листа ДО правки: из них страница рисует «Было» тем же кодом, что «Стало». Нет (старый воркер) — «Было» из картинок страницы. */
    bylo: z.object({ plan: z.record(z.string(), z.unknown()), result: z.record(z.string(), z.unknown()) }).strict().optional(),
    /** Тур этой версии в формате `t/d/<лист>.json` страницы сотни (`dorabotka_tur.py`); нет — страница после «Оставить» остаётся на прежних данных листа. */
    tur: z.record(z.string(), z.unknown()).optional(),
    vne: dorabotkaVne,
    izmeneniya: z.array(dorabotkaIzmenenie).max(CFG.izmeneniya_max),
    zametki: z.string().max(4000),
    sek: z.number().nonnegative(),
  }),
  z.object({ ishod: z.literal("otkaz"), id: z.string(), lease: z.string(), prichina: z.string().max(2000) }),
  /** «позже»: лимит подписки или нет входа — задание возвращается в очередь, попытка не тратится. */
  z.object({ ishod: z.literal("pozzhe"), id: z.string(), lease: z.string(), prichina: z.string().max(2000) }),
]);

/** План и сборка листа версии 1 (до первой доработки) — для страницы листа сотни: она рисует «Прежний план» и рамку тем же кодом, что версии 2+
 *  (`narisovat`). Нужны этажи и панели: без них рисовать нечего. Читает ручка страницы (`GET …&plan=1`); кладёт воркер DEV в своём конвейере
 *  (`POST …/worker/plan1`, тело — `dorabotkaPlan1In`). */
const planPole = z.record(z.string(), z.unknown()).refine((p) => Array.isArray(p.levels) && p.levels.length > 0, { message: "no levels" });
const resultPole = z.record(z.string(), z.unknown()).refine((r) => Array.isArray(r.panels) && r.panels.length > 0, { message: "no panels" });
export const dorabotkaPlan1 = z.object({ plan: planPole, result: resultPole }).strict();
export const dorabotkaPlan1In = z.object({ stranica: dorabotkaSlug, list: dorabotkaSlug, plan: planPole, result: resultPole }).strict();

/** Ручная правка комнаты (T-20261211-nazvanie-ploshchad, владелец TG 5237/5284): название и/или площадь — новой версией листа, без нейросети и воркера.
 *  `komnata` — id комнаты в сборке листа (`result.panels[].rooms[].id`, на странице `src_id`). Название 1–60 знаков, площадь 0 < м² ≤ 500; нужно одно из двух
 *  или `kak_bylo` («Как было» — вернуть название и площадь этой комнаты, какими их прочла нейросеть; ничего другого с ним не шлют). */
export const RUCHNAYA_NAME_MAX = 60;
export const RUCHNAYA_M2_MAX = 500;
export const dorabotkaRuchnaya = z.object({
  stranica: dorabotkaSlug,
  list: dorabotkaSlug,
  /** Показанная сейчас версия листа (как у `dorabotkaIn.baza`). */
  baza: versiya.default(1),
  komnata: z.string().regex(/^p\d{1,2}-r\d{1,3}$/),
  // 1–60 знаков, только печатные: без управляющих (перенос строки, табуляция) и невидимых знаков смены направления текста — то же правило у страницы (nameBad в index.html)
  name: z.string().trim().min(1).max(RUCHNAYA_NAME_MAX).regex(/^[^\p{Cc}\p{Cf}\p{Zl}\p{Zp}]+$/u).optional(),
  ploshchad: z.number().finite().gt(0).max(RUCHNAYA_M2_MAX).optional(),
  /** Площади других комнат после пересчёта примерных — как их насчитала страница тем же модулем (`lib/trial/areas-approx.ts`), чтобы сервер и страница не разошлись. */
  drugie: z.array(z.object({
    komnata: z.string().regex(/^p\d{1,2}-r\d{1,3}$/),
    ploshchad: z.number().finite().gt(0).max(RUCHNAYA_M2_MAX),
    primernaya: z.boolean(),
  }).strict()).max(60).optional(),
  kak_bylo: z.literal(true).optional(),
  request_id: z.string().regex(/^[A-Za-z0-9_-]{8,64}$/),
}).strict().refine((r) => (r.kak_bylo
  ? r.name === undefined && r.ploshchad === undefined && r.drugie === undefined
  : (r.name !== undefined || r.ploshchad !== undefined) && (r.drugie === undefined || r.ploshchad !== undefined)), { message: "nothing to change" });

/** Что человек правил в комнатах листа (накопительно от версии без правок): страница накладывает это на данные тура версии. `bylo` — как прочла нейросеть. */
export type DorabotkaPravka = {
  komnata: string;
  name: string;
  areaM2: number | null;
  area_approx: boolean;
  area_by: string | null;
  bylo: { name: string; areaM2: number | null; area_approx: boolean; area_by: string | null };
};

export type DorabotkaIn = z.infer<typeof dorabotkaIn>;
export type DorabotkaRuchnaya = z.infer<typeof dorabotkaRuchnaya>;
export type DorabotkaPlan1= z.infer<typeof dorabotkaPlan1>;
export type DorabotkaPlan1In = z.infer<typeof dorabotkaPlan1In>;
export type DorabotkaReshenieIn = z.infer<typeof dorabotkaReshenieIn>;
export type DorabotkaIzmenenie = z.infer<typeof dorabotkaIzmenenie>;
export type DorabotkaWorkerIn = z.infer<typeof dorabotkaWorkerIn>;
