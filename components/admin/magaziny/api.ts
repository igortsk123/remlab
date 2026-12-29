// Обращения экрана «Магазины» к ручкам a14 (`/api/admin/magaziny/**`, ответы — типы `contracts/magaziny.ts`). Экраны получают `Api` пропом:
// в тестах и при сборке кадров подставляется заглушка по макету (`zaglushki.ts`), на сайте — `realApi`.

import type { FidyOtvet, MagaziniOtvet, TovarKartaOtvet, TovaryOtvet } from "@/contracts/magaziny";
import type { Deystvie, StatusProverki } from "@/components/admin/magaziny/proverka";
import { tovaryParams, type ListQuery, toZapros } from "@/components/admin/magaziny/model";

export type Api = {
  magaziny: () => Promise<MagaziniOtvet>;
  tovary: (mid: number, q: ListQuery) => Promise<TovaryOtvet>;
  fidy: (mid: number) => Promise<FidyOtvet>;
  tovar: (mid: number, id: string) => Promise<TovarKartaOtvet>;
  /** Отметка владельца (ручка a14 , пока не готова): ответ — новый статус проверки. */
  otmetka: (mid: number, id: string, deystvie: Deystvie) => Promise<{ status_proverki: StatusProverki | null }>;
};

/** Ручка ответила не 2xx; `status` — код (404 = «нет такого магазина/товара», не поломка). */
export class ApiError extends Error {
  constructor(readonly status: number) {
    super(String(status));
  }
}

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
  otmetka: async (mid, id, deystvie) => {
    const r = await fetch(`/api/admin/magaziny/${mid}/tovary/${encodeURIComponent(id)}/otmetka`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ deystvie }) });
    if (!r.ok) throw new ApiError(r.status);
    return (await r.json()) as { status_proverki: StatusProverki | null };
  },
};

/** Ссылка «Скачать CSV» (ручка a14): те же фильтры, все найденные. */
