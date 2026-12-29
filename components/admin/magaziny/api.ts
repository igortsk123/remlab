// Обращения экрана «Магазины» к ручкам a14 (`/api/admin/magaziny/**`, ответы — типы `contracts/magaziny.ts`). Экраны получают `Api` пропом:
// в тестах и при сборке кадров подставляется заглушка по макету (`zaglushki.ts`), на сайте — `realApi`.

import { otmetkaOshibkaKod, type FidyOtvet, type MagaziniOtvet, type OtmetkaOshibkaKod, type OtmetkaOtvet, type OtmetkaZapros, type TovarKartaOtvet, type TovaryOtvet } from "@/contracts/magaziny";
import type { Deystvie } from "@/components/admin/magaziny/proverka";
import { tovaryParams, type ListQuery, toZapros } from "@/components/admin/magaziny/model";

/** Тело отметки: контракт a11 + необязательное `comment` («Что не так» при браке, ≤300 символов) — поле принимает ручка (a14/a11), в `contracts/magaziny.ts` его заводит a14. */
export type OtmetkaTelo = OtmetkaZapros & { comment?: string };

export type Api = {
  magaziny: () => Promise<MagaziniOtvet>;
  tovary: (mid: number, q: ListQuery) => Promise<TovaryOtvet>;
  fidy: (mid: number) => Promise<FidyOtvet>;
  tovar: (mid: number, id: string) => Promise<TovarKartaOtvet>;
  /** Отметка владельца (ручка a11: POST …/tovary/<id>/otmetka {action, gk}); gk — ключ модели из карточки/списка. Отказ — ApiError с кодом из тела. */
  otmetka: (mid: number, id: string, action: Deystvie, gk: string, comment?: string) => Promise<OtmetkaOtvet>;
};

/** Ручка ответила не 2xx; `status` — код (404 = «нет такого магазина/товара», не поломка). */
export class ApiError extends Error {
  /** `code` — поле `error` из тела ответа (контракт `otmetkaOshibkaKod`); неизвестный или пустой — `null`. */
  constructor(readonly status: number, readonly code: OtmetkaOshibkaKod | null = null) {
    super(code ? `${status} ${code}` : String(status));
  }
}

/** Код отказа из тела ответа ручки (`{error: <код>}`); тело не разобрать или код неизвестен — `null`. */
export const kodOtkaza = (body: unknown): OtmetkaOshibkaKod | null => {
  const r = otmetkaOshibkaKod.safeParse((body as { error?: unknown } | null | undefined)?.error);
  return r.success ? r.data : null;
};

/** Ответ «нет такого» (404): экран говорит «Магазина нет»/«Товара нет», а не «Не загрузилось» с бесполезной кнопкой «Повторить». */
export const isNotFound = (e: unknown): boolean => e instanceof ApiError && e.status === 404;

async function get<T>(url: string): Promise<T> {
  const r = await fetch(url, { cache: "no-store" });
  if (!r.ok) throw new ApiError(r.status);
  return (await r.json()) as T;
}

export const realApi: Api = {
  magaziny: () => get<MagaziniOtvet>("/api/admin/magaziny"),
  tovary: (mid, q) => get<TovaryOtvet>(`/api/admin/magaziny/${mid}/tovary?${tovaryParams(toZapros(q))}`),
  fidy: (mid) => get<FidyOtvet>(`/api/admin/magaziny/${mid}/fidy`),
  tovar: (mid, id) => get<TovarKartaOtvet>(`/api/admin/magaziny/${mid}/tovary/${encodeURIComponent(id)}`),
  otmetka: async (mid, id, action, gk, comment) => {
    const zapros: OtmetkaTelo = { action, gk, ...(comment ? { comment } : {}) };
    const r = await fetch(`/api/admin/magaziny/${mid}/tovary/${encodeURIComponent(id)}/otmetka`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(zapros) });
    if (!r.ok) throw new ApiError(r.status, kodOtkaza(await r.json().catch(() => null)));
    return (await r.json()) as OtmetkaOtvet;
  },
};

/** Ссылка «Скачать CSV» (ручка a14): те же фильтры, все найденные. */
