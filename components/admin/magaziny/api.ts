// Обращения экрана «Магазины» к ручкам a14 (`/api/admin/magaziny/**`, ответы — типы `contracts/magaziny.ts`). Экраны получают `Api` пропом:
// в тестах и при сборке кадров подставляется заглушка по макету (`zaglushki.ts`), на сайте — `realApi`.

import type { FidyOtvet, MagaziniOtvet, TovarKartaOtvet, TovaryOtvet } from "@/contracts/magaziny";
import { tovaryParams, type ListQuery, toZapros } from "@/components/admin/magaziny/model";

export type Api = {
  magaziny: () => Promise<MagaziniOtvet>;
  tovary: (mid: number, q: ListQuery) => Promise<TovaryOtvet>;
  fidy: (mid: number) => Promise<FidyOtvet>;
  tovar: (mid: number, id: string) => Promise<TovarKartaOtvet>;
};

async function get<T>(url: string): Promise<T> {
  const r = await fetch(url, { cache: "no-store" });
  if (!r.ok) throw new Error(String(r.status));
  return (await r.json()) as T;
}

export const realApi: Api = {
  magaziny: () => get<MagaziniOtvet>("/api/admin/magaziny"),
  tovary: (mid, q) => get<TovaryOtvet>(`/api/admin/magaziny/${mid}/tovary?${tovaryParams(toZapros(q))}`),
  fidy: (mid) => get<FidyOtvet>(`/api/admin/magaziny/${mid}/fidy`),
  tovar: (mid, id) => get<TovarKartaOtvet>(`/api/admin/magaziny/${mid}/tovary/${encodeURIComponent(id)}`),
};

/** Ссылка «Скачать CSV» (ручка a14): те же фильтры, все найденные. */
export const csvHref = (mid: number, q: ListQuery): string => `/api/admin/magaziny/${mid}/tovary.csv?${tovaryParams(toZapros(q))}`;
