// Страница проверки владельца `/try/<id>/check?o=…` (T-try-etazhi-1, ADR-0498; владелец TG 4214/4216/4233): строка итога («чем прочитано, что сказал сторож»),
// масштаб бытовыми словами, подпись отметки. Чистые функции — проверяет `tests/unit/trial-owner-check.test.ts`. Страница только по-русски: она для владельца.

import type { EtazhiBlock, FloorplanResult, TrialMarkRow } from "@/contracts/trial";
import type { TrialLang } from "@/lib/trial/i18n";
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
  return `Размер не сходится с вашими цифрами: общая площадь ${scale.areaM2.toLocaleString("ru-RU")} м² не сошлась с начерченным.`;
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
  return Array.isArray(panels) ? panels.flatMap((p) => { const rs = obj(p)?.rooms; return roomNotes(Array.isArray(rs) ? rs : []); }) : [];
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

/** Что ещё не сделано на этом пути (строка «пока нет»). Ссылка Этажей — на проде с С2 (76a4734c4), из списка снята. */
export const PENDING_TEXT = "правка стен";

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
    return { ok: true, text: `Масштаб подтверждён по общей площади ${scale.areaM2.toLocaleString("ru-RU")} м²${src}: размеры комнат примерные, 3D строится по ним.` };
  }
  if (scale.areaM2) {
    return { ok: false, text: `Масштаб не подтверждён: площадь ${scale.areaM2.toLocaleString("ru-RU")} м² не сошлась с начерченным. Размеры в метрах не показываем — только лист рядом с ответом.` };
  }
  return { ok: false, text: "Масштаб не подтверждён: на листе и в объявлении нет общей площади. Размеры в метрах не показываем — только лист рядом с ответом." };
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
