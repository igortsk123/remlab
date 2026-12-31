// Данные состояния «tovary» экрана M4 «Магазины, товары, фиды» (Z3091, задача плана Астры №154, тип А: данные и ожидаемый вид).
// Состояние — вкладка «Товары» магазина hoff.ru в карантине, категория «Диваны › Угловые», пять строк-примеров.
// Источник строк и цифр: `maket-vse/vozdukh/m4/maket.html` (состояние `tovary`, SHOP_HEAD / PROD / FILTERS / TREE_HTML) и
// `maket-vse/sverka-en-dannye/izvlecheno.json` (ключ m4, состояние tovary — 110 строк текста, из них 79 не меню). Всё условное: магазин, артикулы, цены, фото — вымышленные.
// Что здесь: (1) входные данные в виде снимка каталога (`SnimokMagazin`, `SnimokTovar`, записи проверки), из которых настоящий код (`lib/admin/magaziny/view.ts`) собирает ответ;
// (2) ожидаемый вид экрана — счётчики, вкладки, фильтры, дерево, таблица, подписи, подсказки — буквально как в макете; (3) `tochkiMaketa` — правило значков «✓ ! ·».
// Без базы, сети и секретов; настоящих людей нет (имена отметивших — «тест-владелец»). Сверяет всё `tests/unit/lk-m4-tovary-fixture.test.ts`.

import type { Itog, SnimokMagazin, SnimokTovar, StatusProverki, Tovar } from "@/contracts/magaziny";
import type { ProverkaZapis } from "@/lib/admin/magaziny/proverka";

// ── Время и свежесть ────────────────────────────────────────────────────────

/** «Сейчас» для расчётов: через 4 часа после файла товаров (06:00 Лондон = UTC зимой) — снимок не устарел (товары живут 26 ч, магазины и фиды 3 ч). */
export const TOVARY_NOW = Date.parse("2026-12-30T10:00:00Z");
export const TOVARY_SDELANO = { fidy: "2026-12-30T09:00:00Z", tovary: "2026-12-30T06:00:00Z" } as const;

// ── Магазин hoff.ru (карантин) ──────────────────────────────────────────────

export const MID = 900154;

export const SHOP: SnimokMagazin = {
  mid: MID,
  magazin: "hoff.ru",
  tovarov: 23_009,
  aktivnyh: 16_774,
  v_nalichii: 0,                    // фид наличие не отдаёт: при активных > 0 экран пишет «нет данных», а не 0
  v_3d: 740,
  sostoyaniya: { model_est: 740, goden_net_modeli: 6_205, ne_goden: 9_829, ne_nuzhna: 6_235 },
  obnovlen: "2026-12-28T06:00:00Z",
  status: "karantin",
  model_prinyato: 12,
  pusto: false,
  fidov: 2,
  fidy_spisok: [],
  zapuskov: 0,
  posledniy_zapusk: null,
};

// ── Пять товаров на странице ────────────────────────────────────────────────

type Znak = "ok" | "fail" | "wip" | "wait" | "na";
const st = (znak: Znak, prichina = "") => ({ znak, prichina, s: null as string | null });

type Opis = {
  eid: string; article: string; name: string; price: number; nalichie: SnimokTovar["nalichie"]; foto: string | null;
  stadii: [Znak, Znak, Znak, Znak, Znak]; prichiny?: Partial<Record<number, string>>;
  sostoyanie: SnimokTovar["sostoyanie"]; prichina?: string; zamechanie?: string; v_3d: boolean; rol: string;
};

function tovar(o: Opis): SnimokTovar {
  const [a, b, c, d, e] = o.stadii.map((z, i) => st(z, o.prichiny?.[i] ?? ""));
  return {
    mid: MID, eid: o.eid, model_id: `${MID}_${o.eid}`, article: o.article, name: o.name, rol: o.rol, price: o.price, status: "active",
    nalichie: o.nalichie, proverka: null, videli: null, foto: o.foto, ssylka: `https://hoff.example/p/${o.eid}/`, stil: null, stili: {}, stili_goden: [],
    zamechanie: o.zamechanie ?? "", stadii: { vybor: a!, zagruzka: b!, gabarity: c!, stili: d!, model: e! },
    dostig: o.stadii.filter((z) => z === "ok").length, sostoyanie: o.sostoyanie, prichina: o.prichina ?? "",
    vedomost: { etap: null, itog: "", kod: "", ogrehi: [] }, v_3d: o.v_3d,
  };
}

export const TOVARY_ROWS: readonly SnimokTovar[] = [
  tovar({ eid: "5521", article: "NRD-5521", name: "Диван угловой Нордик левый", price: 71_300, nalichie: "in_stock", foto: "https://cdn.hoff.example/nrd-5521.jpg", rol: "диван",
    stadii: ["ok", "ok", "ok", "ok", "ok"], sostoyanie: "model_est", v_3d: true }),
  tovar({ eid: "2204", article: "MLD-2204", name: "Диван-кровать Мелоди серый", price: 38_490, nalichie: "out_of_stock", foto: "https://cdn.hoff.example/mld-2204.jpg", rol: "диван",
    stadii: ["ok", "ok", "ok", "ok", "ok"], sostoyanie: "model_est", v_3d: true }),
  tovar({ eid: "0118", article: "WND-0118", name: "Стул Виндзор, дуб", price: 8_990, nalichie: "in_stock", foto: "https://cdn.hoff.example/wnd-0118.jpg", rol: "стул",
    stadii: ["ok", "ok", "ok", "ok", "ok"], sostoyanie: "model_est", v_3d: true }),
  tovar({ eid: "7710", article: "SKD-7710", name: "Диван Скандик 3-местный", price: 52_000, nalichie: "in_stock", foto: null, rol: "диван",
    stadii: ["ok", "ok", "ok", "wait", "wait"], prichiny: { 3: "ждёт стилей" }, sostoyanie: "goden_net_modeli", prichina: "ждёт стилей", v_3d: false }),
  tovar({ eid: "3300", article: "LFT-3300", name: "Диван угловой Лофт", price: 64_900, nalichie: "unknown", foto: "https://cdn.hoff.example/lft-3300.jpg", rol: "диван",
    stadii: ["ok", "ok", "fail", "wait", "wait"], prichiny: { 2: "нет габаритов" }, sostoyanie: "ne_goden", prichina: "нет габаритов", v_3d: false }),
];

/** Отметки приёмки: Нордик — проверен; Мелоди — брак (идёт переделка); Виндзор — записи нет («Ожидает проверки»); у остальных проверки не бывает (не «Модель есть»). */
export const ZAPISI = new Map<string, ProverkaZapis>([
  [`${MID}_5521`, { status: "proveren", kto: "тест-владелец", kogda: "2026-12-29T15:00:00Z", itog: "proveren" satisfies Itog, gk: "gk-test-5521" }],
  [`${MID}_2204`, { status: "brak", kto: "тест-владелец", kogda: "2026-12-29T16:00:00Z", itog: "brak" satisfies Itog, gk: "gk-test-2204", comment: null }],
]);

// ── Ожидаемый вид (буквально по макету) ─────────────────────────────────────

export type Tochka = "✓" | "!" | "·";
export type StrokaVida = {
  model_id: string;
  nazvanie: string;
  podpis: string;                 // «артикул · цена»
  nalichie: "Есть" | "Нет" | "Нет данных";
  tochki: readonly Tochka[];      // пять стадий: выбор, загрузка, габариты, стили, модель
  foto: boolean;                  // false → заглушка с подсказкой «фото не загрузилось»
  model3d: boolean;               // false → заглушка с подсказкой «модели нет»
  sostoyanie: "Модель есть" | "Годен" | "Не годен";
  podpisPod3d: string | null;     // замечание (у «Модель есть» — вместо причины) или причина
  proverka: "Проверен" | "Ожидает переделки" | "Ожидает проверки" | null;
};

export const TOVARY_VID = {
  shapka: { nazad: "‹ Магазины", zagolovok: "hoff.ru", status: "Карантин", podpis: "фид принят не полностью", knopkaSajt: "Сайт ↗", svezhest: "Данные на 30.12 06:00" },
  schetchiki: [
    { podpis: "Товаров", znachenie: "23 009" },
    { podpis: "Активных", znachenie: "16 774" },
    { podpis: "В наличии", znachenie: "—", primechanie: "нет данных" },
    { podpis: "Модель есть", znachenie: "740", primechanie: "принято 12" },
    { podpis: "Годен", znachenie: "6 205" },
    { podpis: "Не годен", znachenie: "9 829" },
    { podpis: "Не нужна", znachenie: "6 235" },
  ],
  vkladki: [{ nazvanie: "Товары", chislo: "23 009", aktivna: true }, { nazvanie: "Фиды", chislo: "2", aktivna: false }],
  filtry: {
    poisk: "⌕ Название или артикул",
    vypadayushchie: ["Фид: все", "Наличие: все", "Проверка: все"],
    sostoyaniya: { aktivnoe: "Все", varianty: ["Модель есть", "Годен", "Не годен", "Не нужна"] },
    chipy: ["Категория: Диваны › Угловые ×", "Наличие: есть ×"],
    sbrosit: "Сбросить всё",
    legenda: "Путь в 3D: ✓ пройдено · ! замечание · · ещё нет",
  },
  derevo: {
    zagolovok: "Категории",
    vse: { nazvanie: "Все товары", chislo: "23 009" },
    uzly: [
      { nazvanie: "Диваны", chislo: "1 240", raskryt: true, deti: [{ nazvanie: "Прямые", chislo: "640" }, { nazvanie: "Угловые", chislo: "410", tekushchij: true }, { nazvanie: "Диван-кровати", chislo: "190" }] },
      { nazvanie: "Кресла", chislo: "980" }, { nazvanie: "Столы", chislo: "3 120" }, { nazvanie: "Стулья", chislo: "2 760" },
      { nazvanie: "Кровати", chislo: "1 310" }, { nazvanie: "Шкафы", chislo: "2 940" }, { nazvanie: "Без категории", chislo: "1 065" },
    ],
  },
  tablica: {
    zagolovki: ["Товар", "Наличие", "Путь в 3D", "3D и проверка"],
    stroki: [
      { model_id: `${MID}_5521`, nazvanie: "Диван угловой Нордик левый", podpis: "NRD-5521 · 71 300 ₽", nalichie: "Есть", tochki: ["✓", "✓", "✓", "✓", "✓"], foto: true, model3d: true, sostoyanie: "Модель есть", podpisPod3d: null, proverka: "Проверен" },
      { model_id: `${MID}_2204`, nazvanie: "Диван-кровать Мелоди серый", podpis: "MLD-2204 · 38 490 ₽", nalichie: "Нет", tochki: ["✓", "✓", "✓", "✓", "!"], foto: true, model3d: true, sostoyanie: "Модель есть", podpisPod3d: null, proverka: "Ожидает переделки" },
      { model_id: `${MID}_0118`, nazvanie: "Стул Виндзор, дуб", podpis: "WND-0118 · 8 990 ₽", nalichie: "Есть", tochki: ["✓", "✓", "✓", "✓", "✓"], foto: true, model3d: true, sostoyanie: "Модель есть", podpisPod3d: null, proverka: "Ожидает проверки" },
      { model_id: `${MID}_7710`, nazvanie: "Диван Скандик 3-местный", podpis: "SKD-7710 · 52 000 ₽", nalichie: "Есть", tochki: ["✓", "✓", "✓", "·", "·"], foto: false, model3d: false, sostoyanie: "Годен", podpisPod3d: "ждёт стилей", proverka: null },
      { model_id: `${MID}_3300`, nazvanie: "Диван угловой Лофт", podpis: "LFT-3300 · 64 900 ₽", nalichie: "Нет данных", tochki: ["✓", "✓", "!", "·", "·"], foto: true, model3d: false, sostoyanie: "Не годен", podpisPod3d: "нет габаритов", proverka: null },
    ] satisfies StrokaVida[],
  },
  straniczy: { tekst: "1–20 из 410", nazad: "Назад", nazadNedostupna: true, vperyod: "Вперёд" },
  podskazki: [
    { tekst: "Шаги: Выбор · Загрузка · Габариты · Стили · Модель", gde: "data-tip" },
    { tekst: "Подсказка", gde: "aria-label" },
    { tekst: "фото не загрузилось", gde: "title" },
    { tekst: "модели нет", gde: "title" },
  ],
  podpisMaketa: "Макет · данные условные",
} as const;

/** Те же 5 строк в порядке снимка — для сверки «что получилось из входных данных». */
export const TOVARY_MODEL_IDS: readonly string[] = TOVARY_ROWS.map((t) => t.model_id);

/**
 * Значки «Путь в 3D» как в макете: ✓ — стадия пройдена, ! — не прошла (`net`) или у «Модель есть» владелец поставил «Брак» (ждёт переделки), · — ещё нет (в работе / не дошёл / не нужна).
 * Пять значков по порядку выбор → загрузка → габариты → стили → модель; вход — товар, собранный `mapTovar`.
 */
export function tochkiMaketa(t: Pick<Tovar, "put3d" | "sostoyanie" | "status_proverki">): Tochka[] {
  const tochki = t.put3d.map((s): Tochka => (s.status === "ok" ? "✓" : s.status === "net" ? "!" : "·"));
  if (t.sostoyanie === "model_est" && t.status_proverki === "ozhidaet_peredelki" && tochki[4] === "✓") tochki[4] = "!";
  return tochki;
}

/** Подпись проверки владельца из статуса (`status_proverki`); не «Модель есть» — нет подписи. */
export const PODPIS_PROVERKI: Record<StatusProverki, "Проверен" | "Ожидает переделки" | "Ожидает проверки"> = {
  proveren: "Проверен", ozhidaet_peredelki: "Ожидает переделки", ozhidaet_proverki: "Ожидает проверки",
};

// ── Пустое: поиск без совпадений ────────────────────────────────────────────

/** Поиск, которому в этих пяти строках ничего не соответствует: ответ — 0 строк, диапазон «0» (отдельное состояние «Ничего не найдено» — `pusto-tovarov`, свои задачи). */
export const POISK_BEZ_REZULTATA = { q: "холодильник" } as const;
export const POISK_PO_ARTIKULU = { q: "lft-3300", ozhidaemo: [`${MID}_3300`] } as const;
/** Фильтр «Наличие: есть» из чипа макета: из пяти строк подходят три (Нордик, Виндзор, Скандик). */
export const FILTR_NALICHIE_EST = { nalichie: "есть" as const, ozhidaemo: [`${MID}_5521`, `${MID}_0118`, `${MID}_7710`] };
