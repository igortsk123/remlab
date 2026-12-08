// «Доработать» на странице этажей (T-20261208-34): обращения к ручкам `/api/etazhi/dorabotka` и формы ответов.
// Тело постановки — из контракта c4; поля сверх него (решение, текущая версия, список изменённого) — формы из
// «нужно от c4» (ход T-34). Нет их на сервере — кнопка на странице не появляется (`stranica()` вернёт null).

import type { DorabotkaIn } from "@/contracts/etazhi-dorabotka";

export type Oblast = DorabotkaIn["oblast"];
export type Status = "queued" | "running" | "done" | "failed" | "cancelled";
export type Reshenie = "ostavleno" | "otmeneno" | null;
export type Limit = "limit_hour" | "limit_day" | null;
export type Zapis = {
  id: string; status: Status; createdAt: string; tekst: string; oblast: Oblast; uroven: string | null; baza: number;
  versiya: number | null; reshenie: Reshenie; pered_novoj?: boolean; kto?: string;
};
export type ListSvodka = { list: string; id: string; status: Status; reshenie: Reshenie; tekushaya: number };
export type ListSostoyanie = { istoriya: Zapis[]; tekushaya: number; limit: Limit };
export type Tochka = [number, number];
export type Izmenenie = {
  uroven: string; vid: "stena" | "proem" | "komnata" | "podpis" | "ploshchad" | "mebel" | "lestnica";
  chto: "izmeneno" | "udaleno" | "dobavleno"; v_ramke: boolean; bylo: Tochka[] | null; stalo: Tochka[] | null;
};
export type Itog = { versiya: number; plan: Record<string, unknown>; result: { panels?: unknown[] }; izmeneniya?: Izmenenie[] };

export type Postavleno = { ok: true; id: string } | { ok: false; error: string };

export type Api = ReturnType<typeof sdelatApi>;

/** `key` — ключ владельца из адреса страницы (`?o=`). `referrerPolicy: "origin"` — страховка: у страницы `no-referrer`, а на POST с
 *  `Origin: null` сервер ответил бы «чужой источник». Chromium шлёт настоящий Origin и без неё (замер 08.12), Safari не проверен.
 *  В Referer при ней уходит только адрес сайта, без пути и ключа. */
export function sdelatApi(stranica: string, key: string, base = "/api/etazhi/dorabotka") {
  const adres = (put: string, q: Record<string, string> = {}) => `${base}${put}?${new URLSearchParams({ o: key, ...q })}`;
  const opcii: RequestInit = { cache: "no-store", referrerPolicy: "origin" };
  async function get<T>(q: Record<string, string>): Promise<T | null> {
    try {
      const r = await fetch(adres("", q), opcii);
      return r.ok ? ((await r.json()) as T) : null;
    } catch {
      return null;
    }
  }
  async function post(put: string, body: unknown): Promise<{ status: number; json: Record<string, unknown> }> {
    try {
      const r = await fetch(adres(put), { ...opcii, method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      return { status: r.status, json: (await r.json().catch(() => ({}))) as Record<string, unknown> };
    } catch {
      return { status: 0, json: {} };
    }
  }
  return {
    /** Листы с нерешённым запросом или с версией не первой; null — выключено, чужой ключ или сервер без нужных полей. */
    async stranica(): Promise<ListSvodka[] | null> {
      const j = await get<{ listy?: ListSvodka[] }>({ stranica });
      return Array.isArray(j?.listy) ? j.listy : null;
    },
    async list(list: string): Promise<ListSostoyanie | null> {
      const j = await get<Partial<ListSostoyanie>>({ stranica, list });
      return Array.isArray(j?.istoriya) ? { istoriya: j.istoriya, tekushaya: j.tekushaya ?? 1, limit: j.limit ?? null } : null;
    },
    async itog(id: string): Promise<Itog | null> {
      return (await get<{ zadanie?: { itog?: Itog | null } }>({ id }))?.zadanie?.itog ?? null;
    },
    async postavit(body: Omit<DorabotkaIn, "stranica">): Promise<Postavleno> {
      const r = await post("", { stranica, ...body });
      return r.status === 200 || r.status === 201 ? { ok: true, id: String(r.json.id) } : { ok: false, error: String(r.json.error ?? "set") };
    },
    async reshit(id: string, delo: "ostavit" | "otmenit", peredNovoj = false): Promise<boolean> {
      return (await post("/reshenie", { id, delo, ...(peredNovoj ? { pered_novoj: true } : {}) })).status === 200;
    },
    async vernut(list: string, versiya: number): Promise<boolean> {
      return (await post("/reshenie", { stranica, list, delo: "vernut", versiya })).status === 200;
    },
  };
}
