// Данные состояния «kartochka» экрана q70 «Проверка мешей» (Z3111, задача плана Астры №361, тип А: данные и ожидаемый вид).
// Состояние — карточка одного товара #5 «Диван-кровать Мелоди серый» (магазин Divan.ru): владелец поставил «Брак» второй раз, вторая переделка стоит в очереди.
// Источник строк: `maket-vse/vozdukh/q70/maket.html` (константа CARD) и `maket-vse/sverka-en-dannye/izvlecheno.json` (ключ q70, состояние kartochka — 62 строки, из них 35 не меню).
// В выгрузке НЕТ значения цены «38 490 ₽», значков шагов «✓ ✓ ✓ ✓ 2» — они взяты из разметки макета (`MAKET_DOPOLNENIE`).
// Всё условное: магазин, артикул, цена, адреса — вымышленные (у адресов домен `.example`); людей нет — «Анна» взята из макета как условное имя отметившего, «конвейер» — не человек.
// Что здесь: (1) входные данные — НАСТОЯЩИЙ тип `Card` ручки `/api/lab/mesh-audit/cards` (lib/mesh-audit/cards-types.ts) + то, чего в нём нет (товар из каталога, история по всем поколениям модели);
// (2) `sobratVid` — чистая сборка экрана из входных (подписи, плашка, шаги, история); (3) `KARTOCHKA_VID` — ожидаемый вид буквально по макету; (4) `proverit` — согласованность входных с настоящими правилами кода;
// (5) `RASHOZHDENIYA` — где макет и код не совпадают (решает ведущая или владелец, не эта задача). Без базы, сети и секретов. Сверяет всё `tests/unit/lk-fixture-q70-kartochka.test.ts`.

import { fmtDateTime } from "@/lib/admin/dates";
import { checkStateLine, ownerStatus } from "@/lib/mesh-audit/marks";
import { MAX_MANUAL_REDO } from "@/lib/mesh-audit/rules";
import type { Card } from "@/lib/mesh-audit/cards-types";

/** Сколько переделок написано в макете («переделка 2 из 3»). В коде лимит другой — см. `RASHOZHDENIYA[0]`. */
export const PEREDELOK_V_MAKETE = 3;

/** Шаги «Путь в 3D» по порядку: выбор, фото, габариты, стили, модель. */
export const NAZVANIYA_SHAGOV = ["Выбор", "Фото", "Габариты", "Стили", "Модель"] as const;

/** Шаг пройден (✓) или идёт переделка модели (значок — номер переделки; бывает только у «Модели»). */
export type ZnakShaga = "ok" | "peredelka";

/** Событие истории товара — по ВСЕМ поколениям модели (журнал карточки `Card.marks/notes` хранит только текущее поколение). */
export type ZapisIstorii =
  | { vid: "brak"; kto: string; kogda: string; zamechanie: string }
  | { vid: "peredelka"; nomer: number; sostoyanie: "gotovo" | "v-ocheredi"; kogda: string };

export type KartochkaVhod = {
  nomer: number;
  magazin: string;
  /** Данные каталога: в `AuditItemView` цены, наличия, габаритов и фида нет. Габариты — см (ширина, глубина, высота). */
  tovar: { price: number; nalichie: "есть" | "нет"; gabarity: readonly [number, number, number]; fid: string };
  card: Card;
  put3d: readonly [ZnakShaga, ZnakShaga, ZnakShaga, ZnakShaga, ZnakShaga];
  istoriya: readonly ZapisIstorii[];
};

export type VidKartochki = {
  nazad: string;
  zagolovok: string;
  podzagolovok: string;
  plashka: { tekst: string; ton: "wa" } | null;
  knopki: readonly [string, string];
  otmetka: "ok" | "bad" | null;
  zamechanie: { podpis: string; tekst: string; sohraneno: string } | null;
  tovar: { zagolovok: string; stroki: readonly (readonly [string, string])[]; ssylki: readonly string[] };
  put3d: { zagolovok: string; shagi: readonly { znachok: string; nazvanie: string; ton: "ok" | "w" }[] };
  istoriya: { zagolovok: string; stroki: readonly { tekst: string; kogda: string }[] };
};

// ── Входные данные ──────────────────────────────────────────────────────────

const ANNA = "Анна";                                 // условное имя из макета
const T_BRAK_1 = "2026-12-28T14:02:00Z";             // первое «Брак» (модель прежнего поколения)
const T_PEREDELKA_1 = "2026-12-29T06:15:00Z";        // первая переделка готова — это и есть текущее поколение модели (попытка 2)
const T_BRAK_2 = "2026-12-30T11:40:00Z";             // второе «Брак» по текущему поколению
const T_PEREDELKA_2 = "2026-12-30T11:41:00Z";        // вторая переделка встала в очередь конвейера

export const KARTOCHKA_VHOD: KartochkaVhod = {
  nomer: 5,
  magazin: "Divan.ru",
  tovar: { price: 38_490, nalichie: "нет", gabarity: [204, 92, 88], fid: "основной" },
  card: {
    item: {
      id: 5, sku: "80412345", generationKey: "gk-test-80412345-g2", role: "диван", name: "Диван-кровать Мелоди серый",
      imageUrl: "https://cdn.divan.example/80412345.jpg", posterUrl: "https://cdn.divan.example/80412345-poster.jpg", modelPath: "meshes/80412345/g2.glb",
      seed: 4242, attempt: 2, generatedAt: T_PEREDELKA_1, photoStale: false, variantsNote: null,
      manualAttempts: 2, status: "redo_queued", reworkStatus: "queued", reworkError: null, redoneAt: T_PEREDELKA_1, seenAt: "2026-12-30T11:39:00Z",
      posterHdUrl: "https://cdn.divan.example/80412345-poster-hd.jpg", mark: "bad", markBy: ANNA, markWasBad: false, reviewState: "brak",
      note: "спинка кривая, подлокотник справа плоский", noteSeq: 1,
    },
    modelUrl: "https://models.test.example/80412345/g2.glb",
    decision: { id: 11, verdict: "redo", manualAttemptNo: 2, reviewer: ANNA, comment: "подлокотник плоский", createdAt: T_BRAK_2 },
    marks: [{ id: 31, mark: "bad", applied: true, reason: null, reviewer: ANNA, wasBad: true, decisionId: 11, cancelledDecisionId: null, createdAt: T_BRAK_2 }],
    marksTotal: 1,
    notes: [{ id: 21, body: "спинка кривая, подлокотник справа плоский", reviewer: ANNA, applied: true, reason: null, createdAt: T_BRAK_2 }],
    notesTotal: 1,
  },
  put3d: ["ok", "ok", "ok", "ok", "peredelka"],
  istoriya: [
    { vid: "brak", kto: ANNA, kogda: T_BRAK_1, zamechanie: "спинка кривая" },
    { vid: "peredelka", nomer: 1, sostoyanie: "gotovo", kogda: T_PEREDELKA_1 },
    { vid: "brak", kto: ANNA, kogda: T_BRAK_2, zamechanie: "подлокотник плоский" },
    { vid: "peredelka", nomer: 2, sostoyanie: "v-ocheredi", kogda: T_PEREDELKA_2 },
  ],
};

// ── Сборка вида ─────────────────────────────────────────────────────────────

/** «30 дек 11:40»: как в макете — дата и время через пробел, без запятой. Время по Лондону, как везде в «Админе» (lib/admin/dates.ts). */
export function kogda(iso: string): string {
  return fmtDateTime(iso).replace(", ", " ");
}

/** 38490 → «38 490» (обычный пробел, как в макете). Целое неотрицательное, иначе `RangeError`. */
export function rub(n: number): string {
  if (!Number.isInteger(n) || n < 0) throw new RangeError(`цена: ждём целое неотрицательное, пришло ${String(n)}`);
  return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, " ");
}

const idetPeredelka = (status: string): boolean => status === "redo_requested" || status === "redo_queued";

export function sobratVid(v: KartochkaVhod): VidKartochki {
  const { item } = v.card;
  const peredelka = `переделка ${item.manualAttempts} из ${PEREDELOK_V_MAKETE}`;
  const posledneeZamechanie = [...v.card.notes].reverse().find((n) => n.applied) ?? null;
  const [a, b, c] = v.tovar.gabarity;
  return {
    nazad: "‹ Проверка мешей",
    zagolovok: `#${v.nomer} · ${item.name ?? ""}`,
    podzagolovok: `${v.magazin} · артикул ${item.sku} · попытка ${item.attempt ?? ""}`,
    plashka: idetPeredelka(item.status) ? { tekst: peredelka, ton: "wa" } : null,
    knopki: ["✓ Ок", "✕ Брак"],
    otmetka: item.mark === "ok" || item.mark === "bad" ? item.mark : null,
    zamechanie: item.note && posledneeZamechanie
      ? { podpis: "Что не так", tekst: item.note, sohraneno: `Сохранено · ${kogda(posledneeZamechanie.createdAt)} · ${posledneeZamechanie.reviewer}` }
      : null,
    tovar: {
      zagolovok: "Товар",
      stroki: [["Цена", `${rub(v.tovar.price)} ₽`], ["Наличие", v.tovar.nalichie], ["Габариты", `${a} × ${b} × ${c} см`], ["Фид", v.tovar.fid]],
      ssylki: ["Открыть в магазине ↗", "Карточка в «Магазинах» ›"],
    },
    put3d: {
      zagolovok: "Путь в 3D",
      shagi: v.put3d.map((znak, i) => ({
        znachok: znak === "ok" ? "✓" : String(item.manualAttempts),
        nazvanie: znak === "ok" ? NAZVANIYA_SHAGOV[i]! : `${NAZVANIYA_SHAGOV[i]!} · ${peredelka}`,
        ton: znak === "ok" ? ("ok" as const) : ("w" as const),
      })),
    },
    istoriya: {
      zagolovok: "История",
      stroki: v.istoriya.map((z) =>
        z.vid === "brak"
          ? { tekst: `✕ Брак — «${z.zamechanie}»`, kogda: `${kogda(z.kogda)} · ${z.kto}` }
          : { tekst: `Переделка ${z.nomer} из ${PEREDELOK_V_MAKETE} — ${z.sostoyanie === "gotovo" ? "готово" : "в очереди"}`, kogda: `${kogda(z.kogda)} · конвейер` },
      ),
    },
  };
}

/** Все видимые строки вида подряд (для сверки с выгрузкой макета). */
export function tekstyVida(w: VidKartochki): string[] {
  return [
    w.nazad, w.zagolovok, w.podzagolovok, ...(w.plashka ? [w.plashka.tekst] : []), ...w.knopki,
    ...(w.zamechanie ? [w.zamechanie.podpis, w.zamechanie.tekst, w.zamechanie.sohraneno] : []),
    w.tovar.zagolovok, ...w.tovar.stroki.flat(), ...w.tovar.ssylki,
    w.put3d.zagolovok, ...w.put3d.shagi.flatMap((s) => [s.znachok, s.nazvanie]),
    w.istoriya.zagolovok, ...w.istoriya.stroki.flatMap((s) => [s.tekst, s.kogda]),
  ];
}

// ── Проверка входных данных по настоящим правилам кода ──────────────────────

/** Пустой список — входные согласованы; иначе строки-причины. Правила берутся из кода (`ownerStatus`, `checkStateLine`, `MAX_MANUAL_REDO`), а не переписаны здесь. */
export function proverit(v: KartochkaVhod): string[] {
  const e: string[] = [];
  const { item, decision } = v.card;
  const vRabote = idetPeredelka(item.status);
  if (!Number.isInteger(v.nomer) || v.nomer < 1) e.push("номер товара: ждём целое от 1");
  if (!item.name || !item.sku) e.push("у карточки нет названия или артикула");
  if (item.attempt === null || item.attempt < 1) e.push("попытка: ждём число от 1");
  if (!Number.isInteger(v.tovar.price) || v.tovar.price < 0) e.push("цена: ждём целое неотрицательное");
  if (v.tovar.gabarity.some((g) => !Number.isInteger(g) || g < 1)) e.push("габариты: ждём целые положительные");
  if (ownerStatus(item) !== item.reviewState) e.push(`итог владельца: по коду «${ownerStatus(item)}», в данных «${item.reviewState}»`);
  if (item.manualAttempts < 0 || item.manualAttempts > MAX_MANUAL_REDO) e.push(`переделок ${item.manualAttempts}: по коду от 0 до ${MAX_MANUAL_REDO}`);
  if (vRabote) {
    if (!decision) e.push("идёт переделка, а решения нет");
    else if (decision.manualAttemptNo !== item.manualAttempts) e.push(`номер переделки в решении ${decision.manualAttemptNo}, в карточке ${item.manualAttempts}`);
    if (checkStateLine(item) === null) e.push("идёт переделка, а код не пишет строку состояния");
  }
  if (v.card.marksTotal < v.card.marks.length) e.push("marksTotal меньше показанных отметок");
  if (v.card.notesTotal < v.card.notes.length) e.push("notesTotal меньше показанных замечаний");
  const posledneeZamechanie = [...v.card.notes].reverse().find((n) => n.applied) ?? null;
  if ((item.note ?? null) !== (posledneeZamechanie?.body ?? null)) e.push("замечание карточки не совпало с последним применённым в журнале");
  v.put3d.forEach((znak, i) => {
    if (znak === "peredelka" && i !== v.put3d.length - 1) e.push("переделка бывает только у шага «Модель»");
  });
  if ((v.put3d[v.put3d.length - 1] === "peredelka") !== vRabote) e.push("шаг «Модель» и статус карточки не согласованы: переделка идёт только в статусах redo_requested и redo_queued");
  const broki = v.istoriya.filter((z) => z.vid === "brak").length;
  const peredelki = v.istoriya.filter((z): z is Extract<ZapisIstorii, { vid: "peredelka" }> => z.vid === "peredelka");
  if (broki !== peredelki.length || broki !== item.manualAttempts) e.push(`в истории «Брак» ${broki}, переделок ${peredelki.length}, в карточке ${item.manualAttempts}: каждая переделка идёт после «Брак»`);
  peredelki.forEach((p, i) => {
    if (p.nomer !== i + 1) e.push("номера переделок в истории идут не подряд с 1");
    if (p.sostoyanie === "v-ocheredi" && i !== peredelki.length - 1) e.push("в очереди может стоять только последняя переделка");
  });
  const vremena = v.istoriya.map((z) => Date.parse(z.kogda));
  if (vremena.some((t) => Number.isNaN(t))) e.push("время события истории не ISO");
  else if (vremena.some((t, i) => i > 0 && t < vremena[i - 1]!)) e.push("история идёт не по возрастанию времени");
  return e;
}

// ── Ожидаемый вид (буквально по макету) ─────────────────────────────────────

export const KARTOCHKA_VID: VidKartochki = {
  nazad: "‹ Проверка мешей",
  zagolovok: "#5 · Диван-кровать Мелоди серый",
  podzagolovok: "Divan.ru · артикул 80412345 · попытка 2",
  plashka: { tekst: "переделка 2 из 3", ton: "wa" },
  knopki: ["✓ Ок", "✕ Брак"],
  otmetka: "bad",
  zamechanie: { podpis: "Что не так", tekst: "спинка кривая, подлокотник справа плоский", sohraneno: "Сохранено · 30 дек 11:40 · Анна" },
  tovar: {
    zagolovok: "Товар",
    stroki: [["Цена", "38 490 ₽"], ["Наличие", "нет"], ["Габариты", "204 × 92 × 88 см"], ["Фид", "основной"]],
    ssylki: ["Открыть в магазине ↗", "Карточка в «Магазинах» ›"],
  },
  put3d: {
    zagolovok: "Путь в 3D",
    shagi: [
      { znachok: "✓", nazvanie: "Выбор", ton: "ok" },
      { znachok: "✓", nazvanie: "Фото", ton: "ok" },
      { znachok: "✓", nazvanie: "Габариты", ton: "ok" },
      { znachok: "✓", nazvanie: "Стили", ton: "ok" },
      { znachok: "2", nazvanie: "Модель · переделка 2 из 3", ton: "w" },
    ],
  },
  istoriya: {
    zagolovok: "История",
    stroki: [
      { tekst: "✕ Брак — «спинка кривая»", kogda: "28 дек 14:02 · Анна" },
      { tekst: "Переделка 1 из 3 — готово", kogda: "29 дек 06:15 · конвейер" },
      { tekst: "✕ Брак — «подлокотник плоский»", kogda: "30 дек 11:40 · Анна" },
      { tekst: "Переделка 2 из 3 — в очереди", kogda: "30 дек 11:41 · конвейер" },
    ],
  },
};

/** Не меню строки состояния из `izvlecheno.json` (q70 → kartochka), 35 штук, дословно. Последняя — подпись самого макета, в экран не идёт. */
export const MAKET_STROKI: readonly string[] = [
  "‹ Проверка мешей", "#5 · Диван-кровать Мелоди серый", "Divan.ru · артикул 80412345 · попытка 2", "переделка 2 из 3", "✓ Ок", "✕ Брак", "Что не так",
  "спинка кривая, подлокотник справа плоский", "Сохранено · 30 дек 11:40 · Анна", "Товар", "Цена", "Наличие", "нет", "Габариты", "204 × 92 × 88 см", "Фид", "основной",
  "Открыть в магазине ↗", "Карточка в «Магазинах» ›", "Путь в 3D", "Выбор", "Фото", "Габариты", "Стили", "Модель · переделка 2 из 3", "История",
  "✕ Брак — «спинка кривая»", "28 дек 14:02 · Анна", "Переделка 1 из 3 — готово", "29 дек 06:15 · конвейер", "✕ Брак — «подлокотник плоский»", "30 дек 11:40 · Анна",
  "Переделка 2 из 3 — в очереди", "30 дек 11:41 · конвейер", "Макет · данные условные",
];
export const PODPIS_MAKETA = "Макет · данные условные";

/** Есть в разметке макета, но нет в выгрузке: значение цены, четыре значка ✓ и значок «2» у шага модели. */
export const MAKET_DOPOLNENIE: readonly string[] = ["38 490 ₽", "✓", "2"];

// ── Где макет и код расходятся (решать не здесь) ────────────────────────────

export type Rashozhdenie = { chto: string; maket: string; kod: string; reshaet: string };

export const RASHOZHDENIYA: readonly Rashozhdenie[] = [
  {
    chto: "сколько переделок на товар",
    maket: "«переделка 2 из 3», «Переделка 1 из 3 — готово»",
    kod: `MAX_MANUAL_REDO = ${MAX_MANUAL_REDO} (lib/mesh-audit/rules.ts, решение владельца 05.09: две ручные переделки, третье «Брак» → «нужна замена»); checkStateLine даёт «на переделке 2 из 2»`,
    reshaet: "владелец или ведущая: либо «из 2», либо в макете третья попытка — замена",
  },
  {
    chto: "вид даты и времени",
    maket: "«30 дек 11:40» (без запятой)",
    kod: "общий вид «Админа» fmtDateTime (lib/admin/dates.ts, ❓59): «30 дек, 11:40»; фикстура убирает запятую, чтобы совпасть с макетом",
    reshaet: "ведущая: привести макет к общему виду или оставить исключение",
  },
  {
    chto: "история по всем поколениям модели",
    maket: "«История» показывает и событие 28 дек прежней модели, и события текущей",
    kod: "GET /api/lab/mesh-audit/cards отдаёт журнал отметок и замечаний только по ТЕКУЩЕМУ поколению (cards-types.ts, repo-cards.ts)",
    reshaet: "ведущая: нужен источник истории по товару; в фикстуре это отдельный вход `istoriya`",
  },
  {
    chto: "цена, наличие, габариты, фид в карточке",
    maket: "блок «Товар» с четырьмя строками",
    kod: "в AuditItemView этих полей нет; отдельной страницы карточки в app/lab/mesh-check нет (есть layout.tsx и page.tsx)",
    reshaet: "ведущая: откуда экран берёт блок «Товар»; в фикстуре это вход `tovar`",
  },
];
