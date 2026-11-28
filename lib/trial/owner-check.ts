// Страница проверки владельца `/try/<id>/check?o=…` (T-try-etazhi-1, ADR-0498; владелец TG 4214/4216/4233): строка итога («чем прочитано, что сказал сторож»),
// масштаб бытовыми словами, подпись отметки. Чистые функции — проверяет `tests/unit/trial-owner-check.test.ts`. Страница только по-русски: она для владельца.

import type { EtazhiBlock, FloorplanResult, TrialMarkRow } from "@/contracts/trial";

/** Ключи правки/владельца в ссылках: форма та же, что проверяют ручки (`validId`-подобная для `k`, `owner-key.ts` для `o`). */
const K_RE = /^[A-Za-z0-9_-]{22}$/;
const O_RE = /^[A-Za-z0-9_-]{32,128}$/;
export const okEditKey = (k: unknown): k is string => typeof k === "string" && K_RE.test(k);
export const okOwnerKey = (o: unknown): o is string => typeof o === "string" && O_RE.test(o);

/** Адрес страницы проверки: ключ владельца обязателен, ключ правки (для тура и картинки листа) — если есть. */
export const checkHref = (id: string, o: string, k?: string | null): string =>
  `/try/${encodeURIComponent(id)}/check?o=${o}${okEditKey(k) ? `&k=${k}` : ""}`;

/** Картинка листа во вкладке тура «План квартиры» (`tour-source.ts`): только по ключу правки. */
export const sheetImageHref = (id: string, k: string): string => `/try/${encodeURIComponent(id)}/tour/source?k=${k}`;
export const sheetFileHref = (id: string, k: string): string => `/try/${encodeURIComponent(id)}/tour/source/file?k=${k}`;
export const tourLink = (id: string, k?: string | null): string => `/try/${encodeURIComponent(id)}/tour?lang=ru${okEditKey(k) ? `&k=${k}` : ""}`;

/** «Прочитано путём Этажей · снимок 20261128-0400 от 28.11.2026 04:00 (Лондон) · контрольная сумма cc5727…» */
export function readerLine(e: EtazhiBlock): string {
  return `Прочитано путём Этажей · снимок ${e.snapshot.name} от ${e.snapshot.date} · контрольная сумма ${e.snapshot.sha256.slice(0, 8)}… · лист ${e.sheetSha.slice(0, 8)}…`;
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

export const MARK_LABEL = { build: "Можно строить", fix: "Нужна правка" } as const;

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
