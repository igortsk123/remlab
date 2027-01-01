// M7 «Инструкция для программиста» — состояние `d-spisok` (план Астры №628, Z3130): обычный вид страницы, когда всё есть —
// оглавление, пять языков, четыре шага, плашка «ВАШ_КЛЮЧ → ваш ключ». Тут только данные и чистая функция: входные значения → ожидаемый вид.
// Тексты макета — дословно из `sverka-en-dannye/izvlecheno.json` (ключ m7, состояние d-spisok); где живая страница пишет иначе — явный список расхождений ниже.
// Страницу и чужие фикстуры не трогаем.
// Без секретов и настоящих людей: ключ — условная строка, компания — «условно» (как в макете).

import { keyBar, LANGS, STEPS, type KeyBar, type Lang, type Step } from "@/lib/partner-api/primery-koda";

/** Что знает страница: ключи партнёра (`primery`) и что выбрано на странице. */
export type DSpisokVhod = {
  serverNone: boolean; // у компании нет ни одного рабочего ключа
  canCreate: boolean; // администратор компании может создать ключ прямо здесь
  keysHref: string | null; // куда ведёт «Ключи →»; без входа — null
  key: string | null; // ключ, подставленный в примеры (только до закрытия вкладки)
  created: boolean; // ключ создан на этой странице
  lang: Lang; // выбранный язык примеров
  step: Step; // выбранный шаг
};

export type DSpisokVid = {
  pusto: boolean; // в инструкции нет ни одного раздела
  razdely: string[]; // оглавление «Разделы» по порядку
  yazyki: { podpis: string; aktivnyj: boolean }[];
  shagi: { n: Step; zagolovok: string; podskazka: string; aktivnyj: boolean }[];
  plashka: { vid: KeyBar; tekst: string; knopka: string | null };
  schetchiki: { razdelov: number; yazykov: number; shagov: number };
};

/** Известные входные макета: ключ есть у компании, в примерах метка «ВАШ_КЛЮЧ», первый язык и первый шаг. */
export const D_SPISOK_VHOD: DSpisokVhod = { serverNone: false, canCreate: false, keysHref: "/lk/klyuchi", key: null, created: false, lang: "curl", step: 1 };

/** Вид, как в макете (слова дословно): 16 разделов («Примеры кода» — сразу после «Быстрого старта»), 5 языков, 4 шага. */
export const D_SPISOK_MAKET: DSpisokVid = {
  pusto: false,
  razdely: [
    "Быстрый старт", "Примеры кода", "Все методы", "Подключение и ключи", "Как идёт одна планировка", "Отправить планировку", "Статус планировки", "Продлить тур",
    "Чертёж", "Сообщения на ваш адрес", "Лимит и ограничения", "Ошибки", "Данные и срок хранения", "Проверка связи", "Версии", "Частые вопросы",
  ],
  yazyki: [
    { podpis: "cURL", aktivnyj: true }, { podpis: "Python", aktivnyj: false }, { podpis: "JavaScript", aktivnyj: false }, { podpis: "PHP", aktivnyj: false }, { podpis: "C#", aktivnyj: false },
  ],
  shagi: [
    { n: 1, zagolovok: "Отправить планировку", podskazka: "Файл плана → номер задания", aktivnyj: true },
    { n: 2, zagolovok: "Дождаться готовности", podskazka: "Раз в 30 секунд, обычно 4–10 минут", aktivnyj: false },
    { n: 3, zagolovok: "Забрать тур и чертёж", podskazka: "Ссылка на тур и чертёж (SVG)", aktivnyj: false },
    { n: 4, zagolovok: "Если ошибка", podskazka: "Код и подсказка; 429 и 503 — повторить позже", aktivnyj: false },
  ],
  plashka: { vid: "have", tekst: "ВАШ_КЛЮЧ → ваш ключ", knopka: "Ключи →" },
  schetchiki: { razdelov: 16, yazykov: 5, shagov: 4 },
};

/** Одно расхождение «макет ↔ живая страница»: либо подпись раздела в оглавлении, либо подсказка шага под его заголовком. */
export type DSpisokRashozhdenie = { gde: "razdel"; maket: string; stranica: string } | { gde: "podskazka-shaga"; n: Step; maket: string; stranica: string };

/**
 * Известные расхождения «макет ↔ живая страница» (страницу не меняем, решает владелец макета): четыре — подпись раздела «Сообщения на ваш адрес»
 * и подсказки шагов 1–3 (у шага 4 подсказка совпала). Тест сверяет страницу с макетом ПОСЛЕ этих замен: любое новое расхождение уронит тест,
 * а поправят страницу или макет — запись надо убрать (тест подскажет).
 */
export const D_SPISOK_RASHOZHDENIYA: readonly DSpisokRashozhdenie[] = [
  { gde: "razdel", maket: "Сообщения на ваш адрес", stranica: "Сообщения на ваш адрес (вебхуки)" },
  { gde: "podskazka-shaga", n: 1, maket: "Файл плана → номер задания", stranica: "Отдаёте файл плана — получаете номер задания" },
  { gde: "podskazka-shaga", n: 2, maket: "Раз в 30 секунд, обычно 4–10 минут", stranica: "Спрашиваем раз в 30 секунд; обычно 4–10 минут" },
  { gde: "podskazka-shaga", n: 3, maket: "Ссылка на тур и чертёж (SVG)", stranica: "Ссылка на 3D-тур и чертёж (файл SVG)" },
];

/** Вид макета так, как его должна нарисовать живая страница: макет с применёнными записями расхождений. */
export function stranicaPoMaketu(maket: DSpisokVid, rashozhdeniya: readonly DSpisokRashozhdenie[] = D_SPISOK_RASHOZHDENIYA): DSpisokVid {
  const razdely = maket.razdely.map((r) => rashozhdeniya.find((x) => x.gde === "razdel" && x.maket === r)?.stranica ?? r);
  const shagi = maket.shagi.map((s) => {
    const x = rashozhdeniya.find((y) => y.gde === "podskazka-shaga" && y.n === s.n && y.maket === s.podskazka);
    return { ...s, podskazka: x ? x.stranica : s.podskazka };
  });
  return { ...maket, razdely, shagi, yazyki: maket.yazyki.map((y) => ({ ...y })), plashka: { ...maket.plashka }, schetchiki: { ...maket.schetchiki } };
}

const PLASHKA_TEKST: Record<KeyBar, string> = { have: "ВАШ_КЛЮЧ → ваш ключ", none: "Ключа нет", filled: "Ключ подставлен · до закрытия вкладки" };

/** Чистая функция: входные значения + оглавление страницы → вид. Оглавление приходит снаружи (его строит сама страница из текста инструкции). */
export function dSpisok(vhod: DSpisokVhod, razdely: readonly string[]): DSpisokVid {
  const vid = keyBar({ key: vhod.key, serverNone: vhod.serverNone, created: vhod.created });
  const knopka = vid === "have" ? (vhod.keysHref ? "Ключи →" : null) : vid === "none" ? (vhod.canCreate ? "Создать ключ" : vhod.keysHref ? "Ключи →" : null) : null;
  return {
    pusto: razdely.length === 0,
    razdely: [...razdely],
    yazyki: LANGS.map((l) => ({ podpis: l.tab, aktivnyj: l.id === vhod.lang })),
    shagi: STEPS.map((s) => ({ n: s.n, zagolovok: s.title, podskazka: s.why, aktivnyj: s.n === vhod.step })),
    plashka: { vid, tekst: PLASHKA_TEKST[vid], knopka },
    schetchiki: { razdelov: razdely.length, yazykov: LANGS.length, shagov: STEPS.length },
  };
}
