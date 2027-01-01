// Данные состояния «Партнёр · договор» (план Астры № 319, M2, состояние partner-dogovor; Z3944): вкладка «Договор» страницы партнёра в «Админе» (`components/lk/PartnerPanels.tsx` → `DogovorPanel`)
// и то, что на ней должно получиться. Источник — макет (maket-vse/vozdukh/m2/maket.html, состояние `partner-dogovor`; строки есть в sverka-en-dannye/izvlecheno.json → m2.states["partner-dogovor"],
// кроме чисто цифровых значений «12» и «7700000000 / 770001001» — их извлечение пропускает, они взяты из самого макета). Партнёр, номера и даты условные: ни секретов, ни настоящих людей.
// Файл самостоятельный (чужие фикстуры не подключает). Тест — `tests/unit/lk-fixture-m2-partner-dogovor.test.ts`.
//
// `partnerDogovorView` — чистая функция «данные вкладки → вид»: повторяет, что делает `DogovorPanel` (какие строки, какие слова, сколько сканов), но без разметки — так проще сравнивать.
// `PARTNER_DOGOVOR_VID` — независимо записанный ответ: то, что рисует ЭКРАН. `PARTNER_DOGOVOR_MAKET` — то, что нарисовано в макете.
//
// НАХОДКА (экран не менялся, ведущему): экран и макет для одних и тех же данных говорят по-разному — у экрана 8 полей карточки («Номер договора», «Дата договора», «Юр. название», «ИНН», «КПП», «ОГРН», «Адрес»,
// «Подписант») и строка «Сверка: совпало: …», в макете 4 поля («Номер», «Дата», «Покупатель», «ИНН / КПП») и подсказки «?» вместо строки сверки. Данные (12, 3 дек 2026, ООО «Лофт-Дом», ИНН, КПП, скан, «28 дек · Подставлено»)
// совпадают. Приведут экран к макету — поменять `PARTNER_DOGOVOR_VID` (оно должно совпасть с макетом) и убрать тест о расхождении.

import { POLYA, POLE_LABEL, type Stroka, type Tekushchee } from "@/lib/partner/dogovor-polya";
import { DOGOVOR_STATUS, ruDate, shortDay, sverka } from "@/lib/admin/partner-page";
import type { FajlItem } from "@/lib/partner/dogovor-repo";

export type DogovorVhod = {
  partnerId: string;
  /** Поля карточки партнёра; `null` — карточка не пришла (берём запасные номер и дату). */
  tekushchee: Tekushchee | null;
  /** Загрузки договора, новые первыми; `null` — не загрузились. */
  faily: FajlItem[] | null;
  fallback: { no: string; date: string };
};

const stroka = (pole: Stroka["pole"], bylo: string): Stroka => ({ pole, label: POLE_LABEL[pole], bylo, stanet: bylo, status: "sovpalo", problema: null, evidence: null, stranica: 1, uverennost: "vysokaya", galochka: false });

/** Договор № 12 от 3 дек 2026, подставленный скан 28 дек: номер, дата, ИНН и КПП совпали с карточкой, подпись есть. */
export const PARTNER_DOGOVOR_VHOD: DogovorVhod = {
  partnerId: "p-loft-dom",
  tekushchee: { nomer: "12", data: "2026-12-03", nazvanie: "ООО «Лофт-Дом»", inn: "7700000000", kpp: "770001001", ogrn: null, adres: null, podpisant: null },
  faily: [{
    id: 1, name: "Договор № 12 (PDF)", mime: "application/pdf", size: 120000, uploadedAt: "2026-12-28T10:00:00Z", status: "primeneno", fileRemoved: false, error: null, costUsd: null, podpisan: "da",
    stroki: [stroka("nomer", "12"), stroka("data", "2026-12-03"), stroka("inn", "7700000000"), stroka("kpp", "770001001")],
    predupr: null, appliedAt: "2026-12-28T10:05:00Z", appliedFields: null,
  }],
  fallback: { no: "", date: "" },
};

export type DogovorVid = {
  /** Строки блока «Договор»: подпись и значение; пустое — «—», чего в базе нет — «появится позже». */
  pola: [string, string][];
  /** Строки блока «Скан» (не больше пяти): слева «день · статус», справа имя файла; `ssylka` — адрес файла, `null` — файл убран. */
  skany: { metka: string; imya: string; ssylka: string | null }[];
  /** Вместо списка сканов — слова, если скана нет или список не загрузился; иначе `null`. */
  skanaNet: string | null;
  /** Строка «Сверка» под сканом; сверки нет — `null`. */
  sverka: string | null;
};

const SKANA_NET = "Скана нет. Загрузите подписанный договор — номер, дату и реквизиты сверим с карточкой.";
const SKANY_NE_ZAGRUZILIS = "Сканы не загрузились — обновите страницу.";
const POZZHE = "появится позже";

export function partnerDogovorView(v: DogovorVhod): DogovorVid {
  const znachenie = (k: (typeof POLYA)[number]): string => {
    const x = v.tekushchee ? v.tekushchee[k] : k === "nomer" ? v.fallback.no || null : k === "data" ? v.fallback.date || null : null;
    if (x === null || x === "") return "—";
    return k === "data" ? ruDate(x) : x;
  };
  const top = v.faily?.[0] ?? null;
  return {
    pola: [...POLYA.map((k): [string, string] => [POLE_LABEL[k], znachenie(k)]), ["ЭДО", POZZHE], ["Цена (ступень)", POZZHE]],
    skany: (v.faily ?? []).slice(0, 5).map((f) => ({
      metka: `${shortDay(f.uploadedAt)} · ${DOGOVOR_STATUS[f.status]}`,
      imya: f.fileRemoved ? `${f.name} · файл убран` : f.name,
      ssylka: f.fileRemoved ? null : `/api/admin/partners/${encodeURIComponent(v.partnerId)}/dogovor/${f.id}`,
    })),
    skanaNet: v.faily === null ? SKANY_NE_ZAGRUZILIS : v.faily.length === 0 ? SKANA_NET : null,
    sverka: top ? sverka(top.stroki, top.podpisan) : null,
  };
}

/** Ответ экрана на этих данных, записанный независимо от кода. */
export const PARTNER_DOGOVOR_VID: DogovorVid = {
  pola: [
    ["Номер договора", "12"],
    ["Дата договора", "3 дек 2026"],
    ["Юр. название", "ООО «Лофт-Дом»"],
    ["ИНН", "7700000000"],
    ["КПП", "770001001"],
    ["ОГРН", "—"],
    ["Адрес", "—"],
    ["Подписант", "—"],
    ["ЭДО", "появится позже"],
    ["Цена (ступень)", "появится позже"],
  ],
  skany: [{ metka: "28 дек · Подставлено", imya: "Договор № 12 (PDF)", ssylka: "/api/admin/partners/p-loft-dom/dogovor/1" }],
  skanaNet: null,
  sverka: "совпало: номер договора, дата договора, ИНН, КПП · подпись: есть",
};

/** Что нарисовано в макете (vozdukh/m2, `partner-dogovor`). */
export const PARTNER_DOGOVOR_MAKET = {
  zagolovki: ["Договор", "Скан"],
  knopki: ["Изменить", "Загрузить скан"],
  pola: [
    ["Номер", "12"],
    ["Дата", "3 дек 2026"],
    ["Покупатель", "ООО «Лофт-Дом»"],
    ["ИНН / КПП", "7700000000 / 770001001"],
    ["ЭДО", "появится позже"],
    ["Цена (ступень)", "появится позже"],
  ],
  skan: { imya: "Договор № 12 (PDF)", den: "28 дек", status: "Подставлено" },
  podskazki: ["В счёте строкой «Основание»: Договор № 12 от 3 дек 2026", "Номер, дата и реквизиты совпали с карточкой"],
} as const;
