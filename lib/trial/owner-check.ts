// Страница проверки владельца `/try/<id>/check?o=…` (T-try-etazhi-1, ADR-0498; владелец TG 4214/4216/4233): строка итога («чем прочитано, что сказал сторож»),
// масштаб бытовыми словами, подпись отметки. Чистые функции — проверяет `tests/unit/trial-owner-check.test.ts`. Страница только по-русски: она для владельца.

import type { EtazhiBlock, FloorplanResult, TrialMarkRow } from "@/contracts/trial";
import type { TrialLang } from "@/lib/trial/i18n";
import RULES from "@/tools/floorplan/komnaty_rules.json";
import { ZADANIE_VERSIYA, zadanieText } from "@/lib/trial/uluchsh-zadanie";

/** Ключи правки/владельца в ссылках: форма та же, что проверяют ручки (`validId`-подобная для `k`, `owner-key.ts` для `o`). */
const K_RE = /^[A-Za-z0-9_-]{22}$/;
const O_RE = /^[A-Za-z0-9_-]{32,128}$/;
export const okEditKey = (k: unknown): k is string => typeof k === "string" && K_RE.test(k);
export const okOwnerKey = (o: unknown): o is string => typeof o === "string" && O_RE.test(o);

/** Адрес страницы проверки: ключ владельца обязателен, ключ правки (для тура и картинки листа) — если есть. */
export const checkHref = (id: string, o: string, k?: string | null): string =>
  `/try/${encodeURIComponent(id)}/check?o=${o}${okEditKey(k) ? `&k=${k}` : ""}`;

// ── Страница итога Э4 (план try-skvoznoy-02, С1; макет remlab-logs/try-E4-maket/E4-A.html): всё — по ключу владельца `o` (ADR-0418) ──
/** Лист человека для страницы итога: исходный файл-картинка или превью (`app/api/trial/[id]/sheet`). */
export const ownerSheetHref = (id: string, o: string): string => `/api/trial/${encodeURIComponent(id)}/sheet?o=${o}`;
/** Плоский план Этажей (plan.v1) задания; `lang` — язык заголовка плана в просмотрщике (сервер подменяет `name`, см. `planTitle`). */
export const ownerPlanHref = (id: string, o: string, lang: TrialLang = "ru", v?: number): string =>
  `/api/trial/${encodeURIComponent(id)}/plan?o=${o}&lang=${lang}${v ? `&v=${v}` : ""}`;
/** Просмотрщик Planwalk (свой, `public/vendor/planwalk/`, MIT): план — по адресу в `?plan=` (просмотрщик берёт только полный http(s)-адрес). */
export const PLANWALK_PAGE = "/vendor/planwalk/planwalk.html";
/** `v` — версия данных (С4: после пересборки с правками окон и дверей просмотрщик берёт новый план, не прежний из кэша). */
export const viewer3dHref = (origin: string, id: string, o: string, lang: TrialLang = "ru", v?: number): string =>
  `${PLANWALK_PAGE}?plan=${encodeURIComponent(origin + ownerPlanHref(id, o, lang, v))}`;
/** Правка окон и дверей владельца (С4): GET — что рисовать, POST — «Сохранить». */
export const ownerOpeningEditHref = (id: string, o: string): string => `/api/trial/${encodeURIComponent(id)}/owner-opening-edit?o=${o}`;
/** Заголовок плана в просмотрщике вместо `name` агента (у агента — английское описание квартиры; директор 29.11), файл плана не меняется. */
export const planTitle = (lang: TrialLang): string => (lang === "en" ? "Apartment plan" : "План квартиры");
/** «Отправить» → снова загрузка (Э1) с тем же ключом владельца. */
export const startHref = (o: string): string => `/try?lang=ru&o=${o}`;

const PLAIN: Record<EtazhiBlock["verdict"], string> = {
  ready: "Прочитано, проверка прошла",
  partial: "Прочитано, проверено частично",
  fix: "Прочитано, проверка нашла расхождения",
  refused: "Лист не прочитан",
};
/** Строка итога бытовыми словами: что сказал сторож и номер записи (запись шагов, Э2); номера нет — строка без него. */
export function resultLine(e: EtazhiBlock, runId: number | null = null): string {
  return `${PLAIN[e.verdict]}${runId ? ` · запись № ${runId}` : ""}`;
}

/** План, не пропущенный проверкой, показываем всё равно — с пометкой «возможно неверно» словами сторожа (владелец TG 2037). Прошёл — null. */
export function maybeWrong(e: EtazhiBlock): string | null {
  if (e.verdict === "ready") return null;
  const why = e.verdictText.trim() || e.rules.map((r) => r.text).join("; ");
  return `Возможно неверно${why ? `: ${why}` : ""}.`.replace(/\.\.$/, ".");
}

/** Пометка (только пометка, TG 1987): общая площадь есть, но с начерченным не сошлась. Сошлась или площади нет — null. */
export function sizeNote(scale: FloorplanResult["scale"]): string | null {
  if (scale.status === "area" || !scale.areaM2) return null;
  const area = scale.areaM2.toLocaleString("ru-RU");
  if (scale.devPct !== undefined && scale.drawnM2 !== undefined) {         // с числом: на сколько не сошлось (масштаб ошибки), владелец TG 2363 / 2505
    return `Размер не сходится с вашими цифрами: общая площадь ${area} м², начерчено ${m2Ru(scale.drawnM2)} м² — на ${Math.abs(scale.devPct)} % ${scale.devPct > 0 ? "больше" : "меньше"}.`;
  }
  return `Размер не сходится с вашими цифрами: общая площадь ${area} м² не сошлась с начерченным.`;
}

const SRC_IN_EN: Record<string, string> = { text: "in the listing", sheet: "on the sheet", both: "in the listing and on the sheet", person: "by your figures" };
const m2En = (v: number): string => v.toLocaleString("en-GB", { maximumFractionDigits: 1 });
const SRC_IN: Record<string, string> = { text: "в объявлении", sheet: "на листе", both: "в объявлении и на листе", person: "по вашим цифрам" };
/** «Погрешность планировки: 10 % больше (начерчено 45,9 м², в объявлении 41,8 м²).» — ВСЕГДА с числом, когда оно есть (владелец TG 2505): площадь внутри стен против опоры,
 *  знак словами. Нет чисел (старое задание, нет опоры) — null. */
export function deviationLine(scale: FloorplanResult["scale"], lang: TrialLang = "ru"): string | null {
  if (scale.devPct === undefined || scale.drawnM2 === undefined || !scale.areaM2) return null;
  if (lang === "en") {                                                  // страница на EN: те же числа и знак, слова и десятичная точка английские (T-20261216-try-prosto/5)
    const way = scale.devPct > 0 ? " larger" : scale.devPct < 0 ? " smaller" : "";
    return `Plan deviation: ${Math.abs(scale.devPct)} %${way} (drawn ${m2En(scale.drawnM2)} m², ${SRC_IN_EN[scale.areaSrc ?? "text"] ?? "in the listing"} ${m2En(scale.areaM2)} m²).`;
  }
  const way = scale.devPct > 0 ? " больше" : scale.devPct < 0 ? " меньше" : "";
  return `Погрешность планировки: ${Math.abs(scale.devPct)} %${way} (начерчено ${m2Ru(scale.drawnM2)} м², ${SRC_IN[scale.areaSrc ?? "text"] ?? "в объявлении"} ${m2Ru(scale.areaM2)} м²).`;
}

/** Пометка комнаты на Э4 (T-plan-ruki, ответ советника 99 ❓2 и совет 100): серая — цифра человека уложена в план («по вашим цифрам…»),
 *  жёлтая — не уложилась («…— поправьте») или размер не сходится с листом (сверка С5). Тексты пишет код плана (`plan-ruki.json`), страница их не придумывает. */
export type RoomNote = { id: string; name: string; tone: "grey" | "yellow"; text: string; textEn?: string };
type Obj = Record<string, unknown>;
const str = (v: unknown): string => (typeof v === "string" ? v.trim() : "");
const obj = (v: unknown): Obj | null => (v && typeof v === "object" && !Array.isArray(v) ? (v as Obj) : null);
const en = (v: unknown): { textEn?: string } => (str(v) ? { textEn: str(v) } : {});
/** Текст пометки на языке страницы: EN — `tekst_en` (`plan-ruki.json:teksty_en`), у старых заданий его нет — русский. */
export const noteText = (n: RoomNote, lang: TrialLang): string => (lang === "en" && n.textEn ? n.textEn : n.text);
/** Комнаты `result.json` (`rooms[].ruki` {status, tekst, tekst_en}, `rooms[].sverka` {tekst, tekst_en}) → пометки по порядку комнат; у комнаты сперва правка, потом сверка.
 *  Чужие формы и пустые тексты — пропускаются (старые задания без полей — пустой список). */
export function roomNotes(rooms: readonly unknown[] | null | undefined): RoomNote[] {
  const out: RoomNote[] = [];
  for (const r of rooms ?? []) {
    const o = obj(r);
    if (!o) continue;
    const id = str(o.id);
    const name = str(o.name);
    const ruki = obj(o.ruki);
    const rt = str(ruki?.tekst);
    if (rt && (ruki?.status === "primeneno" || ruki?.status === "ne_ulozhilos")) {
      out.push({ id, name, tone: ruki?.status === "primeneno" ? "grey" : "yellow", text: rt, ...en(ruki?.tekst_en) });
    }
    const sv = obj(o.sverka);
    const st = str(sv?.tekst);
    if (st) out.push({ id, name, tone: "yellow", text: st, ...en(sv?.tekst_en) });
  }
  return out;
}
/** Пометки всего результата (все этажи по порядку) — для ручки итога Э4 (`GET …/mark`, `summary.notes`). Схема результата (`floorplanResult`)
 *  поля `ruki`/`sverka` срезает, поэтому читаем сырой `result.json`. */
export function resultRoomNotes(result: unknown): RoomNote[] {
  const panels = obj(result)?.panels;
  const rooms = Array.isArray(panels) ? panels.flatMap((p) => { const rs = obj(p)?.rooms; return roomNotes(Array.isArray(rs) ? rs : []); }) : [];
  return [...rooms, ...bezKomnaty(obj(result)?.ruki_bez_komnaty)];
}
/** Правки человека, не легшие ни на одну комнату плана (`result.ruki_bez_komnaty` [{name, tekst, tekst_en}], `try_etazhi.ruki_v_result`: не нашли
 *  комнату / номер не сверен, T-nomera-komnat) — жёлтой строкой с именем строки таблицы, после пометок комнат. */
function bezKomnaty(v: unknown): RoomNote[] {
  return Array.isArray(v) ? v.flatMap((b) => { const o = obj(b); const t = str(o?.tekst);
    return o && t ? [{ id: "", name: str(o.name), tone: "yellow" as const, text: t, ...en(o.tekst_en) }] : []; }) : [];
}
/** Пометки из ответа ручки (`summary.notes`) → только целые {id, name, tone grey|yellow, text непустой}. */
export function noteList(v: unknown): RoomNote[] {
  if (!Array.isArray(v)) return [];
  return v.flatMap((n) => {
    const o = obj(n);
    const text = str(o?.text);
    return o && text && (o.tone === "grey" || o.tone === "yellow") ? [{ id: str(o.id), name: str(o.name), tone: o.tone, text, ...en(o.textEn) }] : [];
  });
}

/** Улучшенный лист (WEBP улучшателя) — по ключу владельца; есть, когда `uluchshenie.chitali === "ishodnik+uluchshennoe"`. */
export const ownerUluchshHref = (id: string, o: string): string => `/api/trial/${encodeURIComponent(id)}/uluchsh/image?o=${o}`;

/** Картинка листа во вкладке тура «План квартиры» (`tour-source.ts`): только по ключу правки. */
export const sheetImageHref = (id: string, k: string): string => `/try/${encodeURIComponent(id)}/tour/source?k=${k}`;
export const sheetFileHref = (id: string, k: string): string => `/try/${encodeURIComponent(id)}/tour/source/file?k=${k}`;
export const tourLink = (id: string, k?: string | null): string => `/try/${encodeURIComponent(id)}/tour?lang=ru${okEditKey(k) ? `&k=${k}` : ""}`;

/** «Прочитано путём Этажей · снимок 20261128-0400 от 28.11.2026 04:00 (Лондон) · контрольная сумма cc5727…» */
export function readerLine(e: EtazhiBlock): string {
  return `Прочитано путём Этажей · снимок ${e.snapshot.name} от ${e.snapshot.date} · контрольная сумма ${e.snapshot.sha256.slice(0, 8)}… · лист ${e.sheetSha.slice(0, 8)}…`;
}

type Uluchshenie = NonNullable<EtazhiBlock["uluchshenie"]>;
const ULUCHSH_WHY_RU: Record<string, string> = {
  chertezh: "улучшенная схема не прошла проверку чертежа", oshibka: "улучшить не получилось", potolok: "на сегодня достигнут потолок чтений",
  limit: "лимит подписки", vremya: "улучшение не успело за 3 минуты", vyklyuchen: "улучшение выключено", net_zapuska: "улучшение не запускалось",
  ne_plohoj: "лист не плохой — улучшать не нужно", net_snimka: "не нашёлся снимок читателя с улучшением",
};

/** Строка Э4 «читали: исходник + улучшенное» / «читали: только исходник (причина)». Улучшателя не было (поля нет) — null. */
export function uluchshenieLine(e: EtazhiBlock): string | null {
  const u = e.uluchshenie;
  if (!u) return null;
  if (u.chitali === "ishodnik+uluchshennoe") return "читали: исходник + улучшенное";
  const why = u.why ? (ULUCHSH_WHY_RU[u.why] ?? u.why) : "";
  return `читали: только исходник${why ? ` — ${why}` : ""}`;
}

const EFFORT_Q: Record<string, { ru: string; en: string }> = {
  "плохой": { ru: "плохой", en: "bad" }, "граница": { ru: "пограничный", en: "borderline" }, "хороший": { ru: "хороший", en: "good" }, "нет": { ru: "не оценён", en: "not rated" },
};
/** ЕДИНСТВЕННОЕ место подписей уровней размышления (владелец TG 2710/2713: максимум — это max, xhigh — предмаксимальный; T-20261130-podpis-effort). */
const EFFORT_LEVEL: Record<string, { ru: string; en: string }> = {
  low: { ru: "низкий", en: "low" }, medium: { ru: "средний", en: "medium" }, high: { ru: "высокий", en: "high" },
  xhigh: { ru: "xhigh (предмаксимальный)", en: "xhigh (near-max)" }, max: { ru: "max (максимум)", en: "max (maximum)" },
};
/** Главная причина вердикта OpenCV (слова `kachestvo-lista.json → groups`) — по-английски; незнакомое слово остаётся как есть. */
const EFFORT_WHY_EN: Record<string, string> = {
  "фото": "a photo", "размыто": "blurry", "не чертёж": "not a drawing", "несколько планов": "several plans", "мелко": "too small", "обрезано": "cropped",
  "нет цифр": "no digits", "фото бумаги": "a photo of paper", "повёрнут": "rotated", "под углом": "at an angle",
};
const EFFORT_SRC: Record<string, { ru: string; en: string }> = {
  net_ocenki: { ru: " (оценка не получилась — взят запас)", en: " (rating failed — safe level used)" },
  env: { ru: " (задано вручную, правило выключено)", en: " (set by hand, rule off)" },
  umolchanie: { ru: " (правило выключено, уровень по умолчанию)", en: " (rule off, default level)" },
};

/** Служебная строка Э4: «Качество листа: плохой (фото) → размышление: xhigh (предмаксимальный)» / “Sheet quality: bad (a photo) → reasoning: xhigh (near-max)”. Агента не было (поля нет) — null. */
export function effortLine(e: EtazhiBlock, lang: TrialLang = "ru"): string | null {
  const f = e.effort;
  if (!f) return null;
  const L = lang === "en" ? "en" : "ru";
  const q = (EFFORT_Q[f.kachestvo] ?? { ru: f.kachestvo, en: f.kachestvo })[L];
  const why = f.prichina ? (L === "en" ? (EFFORT_WHY_EN[f.prichina] ?? f.prichina) : f.prichina) : "";
  const lvl = (EFFORT_LEVEL[f.effort] ?? { ru: f.effort, en: f.effort })[L];
  const src = EFFORT_SRC[f.istochnik]?.[L] ?? "";
  const over = f.perekryto ? (L === "en" ? `; manual setting “${f.perekryto}” overridden by the rule` : `; ручное «${f.perekryto}» перекрыто правилом`) : "";
  return L === "en"
    ? `Sheet quality: ${q}${why ? ` (${why})` : ""} → reasoning: ${lvl}${src}${over}`
    : `Качество листа: ${q}${why ? ` (${why})` : ""} → размышление: ${lvl}${src}${over}`;
}

const LISTA_WHY: Record<string, { ru: string; en: string }> = {
  maloe: { ru: "лист меньше 800 точек по длинной стороне", en: "the sheet is under 800 px on its long side" },
  prokhody: { ru: "узкие проходы между стенами", en: "narrow passages between walls" },
  ne_trogali: { ru: "не увеличивали: лист не мелкий, проходы не узкие", en: "left as is: the sheet is not small and the passages are not narrow" },
};
const numLang = (n: number, L: "ru" | "en", d = 2): string => { const s = String(Math.round(n * 10 ** d) / 10 ** d); return L === "ru" ? s.replace(".", ",") : s; };

/** Служебная строка Э4: «Лист для модели: 1184×1417 → 2152×2576, ×1,82 (узкие проходы между стенами); узкий проход 6 → 11 т.; контраст поднят» / English.
 *  Размер до → после, узкий проход (p10) до → после, во сколько увеличили и почему, контраст. Поля нет (агента не было / прежний раннер) — null. */
export function listaLine(e: EtazhiBlock, lang: TrialLang = "ru"): string | null {
  const f = e.lista;
  if (!f) return null;
  const L = lang === "en" ? "en" : "ru";
  const sz = (a: number[]) => `${a[0]}×${a[1]}`;
  const why = (LISTA_WHY[f.pochemu] ?? { ru: f.pochemu, en: f.pochemu })[L];
  const k = f.k > 1 ? `, ×${numLang(f.k, L)}` : "";
  const after = f.p10Posle != null ? numLang(f.p10Posle, L, 1) : "?";
  const gap = f.p10Do != null
    ? (L === "en" ? `; narrowest passages (p10) ${numLang(f.p10Do, L, 1)} → ${after} px` : `; узкий проход (p10) ${numLang(f.p10Do, L, 1)} → ${after} т.`)
    : f.maska === "pusta" ? (L === "en" ? "; wall mask is empty — passages not measured" : "; маска стен пуста — проходы не мерили") : "";
  const c = L === "en" ? (f.kontrast ? "; contrast raised" : "; contrast unchanged") : (f.kontrast ? "; контраст поднят" : "; контраст не менялся");
  const head = L === "en" ? "Sheet for the model" : "Лист для модели";
  return `${head}: ${sz(f.razmerDo)} → ${sz(f.razmerPosle)}${k} (${why})${gap}${c}`;
}

const ISPRAVLENO_SIDE: Record<string, { ru: string; en: string }> = {
  right: { ru: "справа от окна", en: "to the right of the window" },
  left: { ru: "слева от окна", en: "to the left of the window" },
  middle: { ru: "посередине стены (окна рядом нет)", en: "in the middle of the wall (no window next to it)" },
};

/** Служебные строки Э4 «Исправлено кодом» (T-20261130-dver-balkona, TG 2730/2732): по строке на исправление —
 *  «Исправлено кодом: дверь на балкон добавлена справа от окна (не было ни одной)» / «Fixed by code: balcony door added to the right of the window (there was none)».
 *  Взгляд — из комнаты на балкон. Балкон назван («Лоджия») — слово в строке: «дверь на лоджию». Поля нет / пусто — []. */
export function ispravlenoLines(e: EtazhiBlock, lang: TrialLang = "ru"): string[] {
  const L = lang === "en" ? "en" : "ru";
  return (e.ispravleno ?? []).map((f) => {
    const side = (ISPRAVLENO_SIDE[f.storona] ?? { ru: f.storona, en: f.storona })[L];
    const loggia = /лодж|loggia/i.test(f.komnata ?? "");
    if (L === "en") return `Fixed by code: ${loggia ? "loggia" : "balcony"} door added ${side} (there was none)`;
    return `Исправлено кодом: дверь на ${loggia ? "лоджию" : "балкон"} добавлена ${side} (не было ни одной)`;
  });
}

/** Служебные строки «Целостность плана» (T-20261130-celostnost-plana, TG 2857, совет 132): по строке на вид огреха, из `etazhi.celostnost`; не звонок и не отказ — справка для проверки плана глазом.
 *  «Целостность плана: двери в пустоту: 2 (рядом «Коридор», «Кухня»)» / «Plan integrity: doors into nothing: 2 (next to “Коридор”, “Кухня”)».
 *  Нет перечня комнат (лист «не легло» или вид без комнат) — только число. Стены `steny` у `kontur_ne_zamknut` — id внутренних стен у внешней границы. Поля нет / пусто — []. */
export function celostnostLines(e: EtazhiBlock, lang: TrialLang = "ru"): string[] {
  const L = lang === "en" ? "en" : "ru";
  const head = L === "en" ? "Plan integrity" : "Целостность плана";
  const q = (xs: string[] | undefined) => (xs ?? []).map((x) => (L === "en" ? `“${x}”` : `«${x}»`)).join(", ");
  return (e.celostnost ?? []).map((f) => {
    const rooms = q(f.komnaty);
    const near = rooms ? (L === "en" ? ` (next to ${rooms})` : ` (рядом ${rooms})`) : "";
    const named = rooms ? ` (${rooms})` : "";
    switch (f.kod) {
      case "nalozhenie":
        return L === "en" ? `${head}: rooms overlap, pairs: ${f.n}${named}` : `${head}: комнаты налезают друг на друга, пар: ${f.n}${named}`;
      case "samoperesechenie":
        return L === "en" ? `${head}: room outline crosses itself, rooms: ${f.n}${named}` : `${head}: контур комнаты пересекает сам себя, комнат: ${f.n}${named}`;
      case "proyom_za_stenoj":
        return L === "en" ? `${head}: openings sticking out past the end of their wall: ${f.n}` : `${head}: проёмы вылезли за конец своей стены: ${f.n}`;
      case "dver_v_pustotu":
        return L === "en" ? `${head}: doors into nothing: ${f.n}${near}` : `${head}: двери в пустоту: ${f.n}${near}`;
      case "proyomy_nalezayut":
        return L === "en" ? `${head}: openings on one wall overlap each other: ${f.n}` : `${head}: проёмы одной стены налезают друг на друга: ${f.n}`;
      case "kontur_ne_zamknut": {
        const w = (f.steny ?? []).join(", ");
        if (L === "en") return `${head}: outer walls do not close the outline${w ? ` (interior walls on the outer edge: ${w})` : ""}`;
        return `${head}: наружные стены не замыкают контур${w ? ` (внутренние стены на внешнем краю: ${w})` : ""}`;
      }
    }
  });
}

/** Текст, который ушёл улучшателю и читателю П: задание версии из записи (нет такой версии в сборке — null), строка площади и строка Б. */
export function uluchshenieTask(u: Uluchshenie): string | null {
  if (u.versiya !== ZADANIE_VERSIYA) return null;
  const parts = [`Задание улучшателю — версия ${u.versiya}${u.md5 ? ` (md5 ${u.md5})` : ""}:\n${zadanieText(u.W ?? null, u.H ?? null)}`];
  if (u.ploshchad) parts.push(`${u.ploshchad}`);
  if (u.stroka) parts.push(`Читателю вместе со схемой (строка Б${u.snapshotP ? `, снимок ${u.snapshotP}` : ""}):\n${u.stroka}`);
  return parts.join("\n\n");
}

const SRC: Record<string, string> = { text: "из текста объявления", sheet: "с самого листа", both: "лист и объявление сошлись", person: "ваша" };

/** Что с масштабом, словами: подтверждён по площади — 3D по размерам; нет — честно «размеры в метрах не показываем». */
export function scaleSentence(scale: FloorplanResult["scale"]): { ok: boolean; text: string } {
  if (scale.status === "area" && scale.areaM2) {
    const src = scale.areaSrc ? ` (${SRC[scale.areaSrc] ?? scale.areaSrc})` : "";
    if (scale.tier === "approx") {                                           // 5–15 %: не «подтверждён» — только «примерный», с числом погрешности
      return { ok: true, text: `Масштаб примерный по общей площади ${scale.areaM2.toLocaleString("ru-RU")} м²${src}: погрешность планировки ${Math.abs(scale.devPct ?? 0)} %, 3D строится по ним.` };
    }
    return { ok: true, text: `Масштаб подтверждён по общей площади ${scale.areaM2.toLocaleString("ru-RU")} м²${src}: размеры комнат примерные, 3D строится по ним.` };
  }
  if (scale.areaM2) {
    return { ok: false, text: `Масштаб не подтверждён: площадь ${scale.areaM2.toLocaleString("ru-RU")} м² не сошлась с начерченным. Размеры в метрах не показываем — только лист рядом с ответом.` };
  }
  return { ok: false, text: "Масштаб не подтверждён: на листе и в объявлении нет общей площади. Размеры в метрах не показываем — только лист рядом с ответом." };
}

// ── Серая «по чертежу» на Э4 (T-pravila-98-dobavki, (в); ответ 98 § 5 п.1): площадь контура комнаты после Opus против площади таблицы Э2 ──
export type ChertezhNote = { kind: "room" | "total"; name: string | null; tablM2: number; chertezhM2: number; razn: number };
const DOPUSK = { komnata: Number(RULES.chertezh_dopusk_komnata), obshchaya: Number(RULES.chertezh_dopusk_obshchaya) };
const normName = (s: string): string => s.toLowerCase().replace(/ё/g, "е").replace(/[^a-zа-я0-9]+/g, " ").trim();
/** Площадь кольца контура (см) → м², формулой площади многоугольника. */
export function contourM2(ring: ReadonlyArray<readonly [number, number]>): number {
  let a = 0;
  for (let i = 0; i < ring.length; i++) { const p = ring[i]!, q = ring[(i + 1) % ring.length]!; a += p[0] * q[1] - q[0] * p[1]; }
  return Math.abs(a) / 2 / 10000;
}
const outdoor = (flags: readonly string[]): boolean => flags.some((f) => f === "outdoor" || f === "outdoor_outline");
/**
 * Где таблица Э2 и нарисованный план расходятся больше допуска (пороги — `tools/floorplan/komnaty_rules.json`, 7 % комната / 10 % общая).
 * Комната таблицы сопоставляется с комнатой плана по имени и только когда имя во всём плане одно (двое «Спальня» — не гадаем, серого нет);
 * общая — сумма контуров всех жилых комнат (балкон, лоджия, терраса не считаются). Нет таблицы в результате — пусто.
 */
export function chertezhNotes(result: Pick<FloorplanResult, "panels" | "etazhi">): ChertezhNote[] {
  const t = result.etazhi?.tablica;
  if (!t) return [];
  const rooms = result.panels.flatMap((p) => p.rooms).filter((r) => !outdoor(r.flags));
  const out: ChertezhNote[] = [];
  const razn = (tabl: number, ch: number): number => Math.abs(ch - tabl) / tabl;
  for (const row of t.komnaty) {
    const same = rooms.filter((r) => normName(r.name) === normName(row.name));
    if (same.length !== 1 || normName(row.name) === "") continue;
    const ch = contourM2(same[0]!.contour), d = razn(row.m2, ch);
    if (d > DOPUSK.komnata) out.push({ kind: "room", name: row.name, tablM2: row.m2, chertezhM2: ch, razn: d });
  }
  if (t.obshchaya && rooms.length) {
    const ch = rooms.reduce((s, r) => s + contourM2(r.contour), 0), d = razn(t.obshchaya, ch);
    if (d > DOPUSK.obshchaya) out.push({ kind: "total", name: null, tablM2: t.obshchaya, chertezhM2: ch, razn: d });
  }
  return out;
}
const m2Ru = (v: number): string => v.toLocaleString("ru-RU", { maximumFractionDigits: 1 });
/** Серая строка: «Спальня: по чертежу 13,5 м², в таблице 10 м²». */
export function chertezhLine(n: ChertezhNote): string {
  return `${n.name ?? "Общая площадь"}: по чертежу ${m2Ru(n.chertezhM2)} м², в таблице ${m2Ru(n.tablM2)} м²`;
}

export const MARK_LABEL = { build: "Можно строить", fix: "Нужна правка", learn: "Общий комментарий" } as const;

const DAY = new Intl.DateTimeFormat("ru-RU", { timeZone: "Europe/London", day: "numeric", month: "long" });
const CLOCK = new Intl.DateTimeFormat("ru-RU", { timeZone: "Europe/London", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
/** «28 ноября, 21:05» — без союза «в», который зависит от версии ICU. */
const stamp = (iso: string): string => `${DAY.format(Date.parse(iso))}, ${CLOCK.format(Date.parse(iso))}`;

/** «Сохранено: нужна правка — «комментарий» · 28 ноября, 21:05 (Лондон)» */
export function savedLine(m: TrialMarkRow): string {
  const c = m.comment.trim();
  return `Сохранено: ${MARK_LABEL[m.mark].toLowerCase()}${c ? ` — «${c.length > 120 ? `${c.slice(0, 120)}…` : c}»` : ""} · ${stamp(m.createdAt)} (Лондон)`;
}

/** Тон плашки итога по исходу сторожа. */
export const verdictTone = (v: EtazhiBlock["verdict"]): "ok" | "warn" | "bad" => (v === "ready" ? "ok" : v === "refused" ? "bad" : "warn");
