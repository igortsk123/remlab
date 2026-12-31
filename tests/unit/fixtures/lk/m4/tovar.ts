// Z3097 · задача плана Астры №163 (тип А, M4, состояние «tovar»): данные состояния «Карточка товара» для тестов — входные данные, из них собранный ответ ручки и ожидаемый вид.
// Источник строк — макет M4 (`maket-vse/sverka-en-dannye/izvlecheno.json`, ключ `m4`, состояние `tovar`; `vozdukh/m4/maket.html`). Данные условные: магазин, товар и артикул из макета
// («Макет · данные условные»), ссылки — на `example.test`, «кто отметил» — маска; настоящих людей, телефонов и ключей здесь нет.
// Всё чистое: ни времени, ни случайных чисел, ни обращений к сети — одинаковый вход даёт одинаковый ответ и одинаковый ожидаемый вид. Страницу и чужие фикстуры файл не трогает.

import { STADII, type StadiyaStatus, type TovarKartaOtvet } from "@/contracts/magaziny";

export type TovarVhod = Readonly<{
  magazin: Readonly<{ id: number; domain: string }>;
  nazvanie: string;
  artikul: string | null;
  cena: number | null;
  tip: string | null;
  nalichie: "есть" | "нет" | "?";
  sostoyanie: "model_est" | "goden" | "ne_goden" | "ne_nuzhna";
  /** Только у «Модель есть»; у остальных `null`. */
  proverka: "ozhidaet_proverki" | "proveren" | "ozhidaet_peredelki" | null;
  /** Пять стадий по порядку `STADII`. */
  put3d: readonly [StadiyaStatus, StadiyaStatus, StadiyaStatus, StadiyaStatus, StadiyaStatus];
  gabarity: Readonly<{ w: number; d: number; h: number }> | null;
  /** Баллы шести стилей в порядке `STILI_PORYADOK`; `null` — не оценён. */
  ocenki: readonly (number | null)[] | null;
  stil: "sovremennyj" | "minimalizm" | "neoklassika" | "skandi" | "dzhapandi" | "loft" | null;
  fidName: string;
}>;

/** Порядок шести стилей карточки и порог «нашего» прохода (как в ответе ручки). */
export const STILI_PORYADOK = ["sovremennyj", "minimalizm", "neoklassika", "skandi", "dzhapandi", "loft"] as const;
export const POROG_STILEJ = 6.6;
export const ETAPOV_VSEGO = STADII.length; // 5
export const STILEJ_VSEGO = STILI_PORYADOK.length; // 6

const T0 = "2026-12-29T09:00:00.000Z"; // «сейчас» всех состояний — фиксированная точка, не часы машины
const SVEZHEST = { fidy: "2026-12-29T08:42:00.000Z", tovary: "2026-12-29T06:00:00.000Z", fidy_stale_after_h: 3, tovary_stale_after_h: 26, ustarel: false } as const;

/** Состояние из макета: hoff.ru · «Диван угловой Нордик левый» · NRD-5521 · «Есть в наличии» · «Модель есть» · «Ожидает проверки». */
export const GLAVNOE: TovarVhod = {
  magazin: { id: 101, domain: "hoff.ru" },
  nazvanie: "Диван угловой Нордик левый",
  artikul: "NRD-5521",
  cena: 71300,
  tip: "Диван",
  nalichie: "есть",
  sostoyanie: "model_est",
  proverka: "ozhidaet_proverki",
  put3d: ["ok", "ok", "ok", "ok", "ok"],
  gabarity: { w: 280, d: 175, h: 86 },
  ocenki: [8.2, 6.9, 4.1, 7.4, 5.8, 3],
  stil: "skandi",
  fidName: "Основной фид",
};

/** Остальные состояния: каждое меняет вход так, чтобы изменился вид (плашки, кнопки, «нет данных», счётчики). */
export const PROVEREN: TovarVhod = { ...GLAVNOE, proverka: "proveren" };
export const NA_PEREDELKE: TovarVhod = { ...GLAVNOE, proverka: "ozhidaet_peredelki" };
export const BEZ_MODELI: TovarVhod = {
  ...GLAVNOE, nazvanie: "Люстра Орбита", artikul: "ORB-0412", cena: 7990, tip: "Люстра", nalichie: "нет", sostoyanie: "ne_goden", proverka: null,
  put3d: ["ok", "net", "ne_doshel", "ne_doshel", "ne_doshel"], gabarity: null, ocenki: null, stil: null,
};
export const NALICHIE_NEIZVESTNO: TovarVhod = { ...GLAVNOE, nalichie: "?" };
export const BEZ_ARTIKULA_I_CENY: TovarVhod = { ...GLAVNOE, artikul: null, cena: null };

export const SOSTOYANIYA_TOVAR = { GLAVNOE, PROVEREN, NA_PEREDELKE, BEZ_MODELI, NALICHIE_NEIZVESTNO, BEZ_ARTIKULA_I_CENY } as const;

const ID = (v: TovarVhod): string => `${v.magazin.id}_${(v.artikul ?? "bez-artikula").toLowerCase().replace(/[^a-z0-9]+/g, "-")}`;
const ITOG_PO_STATUSU = { ozhidaet_proverki: "ozhidaet", proveren: "proveren", ozhidaet_peredelki: "brak" } as const;

/** Ответ ручки `…/tovary/<id>` по входным данным: те же поля и типы, что у настоящего ответа (`contracts/magaziny.ts`), значения — только из входа. */
export function sobratKartu(v: TovarVhod): TovarKartaOtvet {
  const id = ID(v);
  const put3d = STADII.map((stadiya, k) => ({ stadiya, status: v.put3d[k]!, tekst: null, kogda: null }));
  const model = v.sostoyanie === "model_est";
  return {
    svezhest: { ...SVEZHEST },
    tovar: {
      id, nazvanie: v.nazvanie, artikul: v.artikul, cena: v.cena, preview: null, fid: `${v.magazin.id}-1`, nalichie: v.nalichie, put3d, sostoyanie: v.sostoyanie,
      prichina: model ? null : "нет модели в конвейере", zamechanie: null, status_proverki: v.proverka, itog: v.proverka ? ITOG_PO_STATUSU[v.proverka] : null,
      gk: model ? `gk-${id}` : null, vozrast_v_etape_dnej: null, ssylka_sait: `https://example.test/p/${id}`,
      proverka: v.proverka === "proveren" ? { kto: "+7 ••• 12-34", kogda: T0 } : null,
      tip: v.tip, gabarity: v.gabarity ? { ...v.gabarity } : null,
      stili: v.ocenki ? { porog: POROG_STILEJ, ocenen_kogda: T0, ocenki: STILI_PORYADOK.map((stil, k) => ({ stil, ocenka: v.ocenki![k] ?? null, proshel: v.ocenki![k] == null ? null : v.ocenki![k]! >= POROG_STILEJ })) } : null,
      stil: v.stil, nalichie_svedeniya: { osnovanie: "kartochka", provereno_kogda: T0, fid_videl_kogda: T0 }, status_kataloga: "active", fid_domain: v.magazin.domain,
      etap: null, kod: null, ssylka_3d: model ? `https://example.test/model/${id}.glb` : null, prichiny: [], zamechaniya: [],
    },
  };
}

/** Что должен увидеть человек (по макету M4 «tovar»): подписи и счётчики, выведенные из входа независимо от кода страницы. */
export type OzhidaemyVid = Readonly<{
  zagolovok: string;
  lead: string;
  plashki: readonly string[];
  /** Кнопки отметки: владелец видит, сотрудник — нет (плашка статуса остаётся у обоих). */
  knopkiVladelca: readonly string[];
  knopkiSotrudnika: readonly string[];
  podskazkaOtmetki: string | null;
  vkladki: readonly string[];
  gabarity: string;
  schetchiki: Readonly<{ etapovProshlo: number; etapovVsego: number; stilejProshlo: number | null; stilejVsego: number }>;
}>;

export const PODSKAZKA_OTMETKI = "Отметка общая с «Проверкой мешей»";
export const VKLADKI_TOVARA = ["Характеристики", "Путь в 3D", "Стили", "Наличие"] as const;

const NALICHIE_PLASHKA = { "есть": "Есть в наличии", "нет": "Нет в наличии", "?": "Нет данных" } as const;
const SOSTOYANIE_PLASHKA = { model_est: "Модель есть", goden: "Годен", ne_goden: "Не годен", ne_nuzhna: "Не нужна" } as const;
const STATUS_PLASHKA = { ozhidaet_proverki: "Ожидает проверки", proveren: "Проверен", ozhidaet_peredelki: "Ожидает переделки" } as const;
const KNOPKI_PO_STATUSU = { ozhidaet_proverki: ["✓ Проверен", "✕ Брак"], proveren: [], ozhidaet_peredelki: ["Не брак"] } as const;

export function ozhidaemyVid(v: TovarVhod): OzhidaemyVid {
  const model = v.sostoyanie === "model_est";
  const knopki = model && v.proverka ? [...KNOPKI_PO_STATUSU[v.proverka]] : [];
  return {
    zagolovok: v.nazvanie,
    lead: `${v.magazin.domain} · артикул ${v.artikul ?? "—"}`,
    plashki: [NALICHIE_PLASHKA[v.nalichie], SOSTOYANIE_PLASHKA[v.sostoyanie], ...(model && v.proverka ? [STATUS_PLASHKA[v.proverka]] : [])],
    knopkiVladelca: knopki,
    knopkiSotrudnika: [],
    podskazkaOtmetki: knopki.length > 0 ? PODSKAZKA_OTMETKI : null,
    vkladki: [...VKLADKI_TOVARA],
    gabarity: v.gabarity ? `${v.gabarity.w} × ${v.gabarity.d} × ${v.gabarity.h}` : "нет данных",
    schetchiki: {
      etapovProshlo: v.put3d.filter((s) => s === "ok").length, etapovVsego: ETAPOV_VSEGO,
      stilejProshlo: v.ocenki ? v.ocenki.filter((o) => o != null && o >= POROG_STILEJ).length : null, stilejVsego: STILEJ_VSEGO,
    },
  };
}

/** Пустое состояние («Товара нет», ответ ручки 404) и ошибка списка карточки — тексты макета M4 / `ProductBody`. */
export const PUSTO = { zagolovok: "Товара нет", podskazka: "Такого артикула нет в снимке магазина — возможно, ссылка устарела.", status: 404 } as const;
export const OSHIBKA = { tekst: "Не загрузилось: товар", knopka: "Повторить", status: 500 } as const;

/** Видимые строки состояния «tovar» из макета M4 (`izvlecheno.json` → `m4.states.tovar`, без меню): с ними сверяются подписи ожидаемого вида. */
export const STROKI_MAKETA: readonly string[] = [
  "‹ hoff.ru", "Диван угловой Нордик левый", "hoff.ru · артикул NRD-5521 ·", "Есть в наличии", "Модель есть", "Ожидает проверки", "активен", "Диваны › Угловые", "✓ Проверен", "✕ Брак",
  PODSKAZKA_OTMETKI, "Открыть в магазине ↗", "Открыть в «Проверке мешей» ›", "Характеристики", "Путь в 3D", "Стили", "Наличие", "Тип", "Диван", "Категория", "Габариты, см",
  "Главный стиль", "Скандинавский", "Фид", "Основной фид", "В каталоге", "Показать все", "Макет · данные условные",
];
