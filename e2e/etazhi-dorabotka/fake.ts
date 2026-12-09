// Поддельные ручки `/api/etazhi/dorabotka` для проверки страницы (T-20261208-34): состояние в памяти, нейросети нет.
// Тело постановки проверяется НАСТОЯЩИМ контрактом c4; поля сверх него — формы из «нужно от c4».

import { dorabotkaIn } from "../../contracts/etazhi-dorabotka";
import type { Itog, ListSvodka, Zapis } from "../../lib/etazhi/stranica/api";

type Zadanie = Zapis & { list: string };
export type Zapros = { method: string; url: URL; body: unknown };
export type Otvet = { status: number; json: unknown };

export function sdelatFake(itog: Omit<Itog, "versiya">) {
  const zadaniya: Zadanie[] = [];
  const itogi = new Map<string, Itog>();
  const tekushie = new Map<string, number>();
  const prislano: unknown[] = [];
  let limit: "limit_day" | null = null;
  let nomer = 0;
  const lista = (list: string) => zadaniya.filter((z) => z.list === list);
  const zanyat = (list: string) => lista(list).some((z) => !z.reshenie && (z.status === "queued" || z.status === "running" || z.status === "done"));
  const postavit = (list: string, z: Partial<Zadanie>): Zadanie => {
    const novoe: Zadanie = {
      list, id: `zad-${++nomer}`, status: "queued", createdAt: new Date(Date.UTC(2026, 11, 8, 18, nomer)).toISOString(), tekst: "", oblast: "ves_plan",
      uroven: null, baza: tekushie.get(list) ?? 1, versiya: null, reshenie: null, kto: "владелец", ...z,
    };
    zadaniya.push(novoe);
    return novoe;
  };

  function otvetit({ method, url, body }: Zapros): Otvet {
    const q = url.searchParams, ok = (j: object, status = 200): Otvet => ({ status, json: { ok: true, ...j } });
    const net = (status: number, error: string): Otvet => ({ status, json: { ok: false, error } });
    if (method === "GET" && q.has("id")) {
      const z = zadaniya.find((x) => x.id === q.get("id"));
      return z ? ok({ zadanie: { id: z.id, status: z.status, itog: itogi.get(z.id) ?? null } }) : net(404, "not_found");
    }
    if (method === "GET" && q.has("list")) {
      const list = q.get("list")!;
      return ok({ istoriya: lista(list), tekushaya: tekushie.get(list) ?? 1, limit });
    }
    if (method === "GET") {
      const listy: ListSvodka[] = [...new Set(zadaniya.map((z) => z.list))].map((list) => {
        const z = lista(list).at(-1)!;
        return { list, id: z.id, status: z.status, reshenie: z.reshenie, tekushaya: tekushie.get(list) ?? 1 };
      });
      return ok({ listy });
    }
    if (url.pathname.endsWith("/reshenie")) {
      const b = body as { id?: string; delo: string; list?: string; versiya?: number; pered_novoj?: boolean };
      if (b.delo === "vernut") { tekushie.set(b.list!, b.versiya!); return ok({ tekushaya: b.versiya }); }
      const z = zadaniya.find((x) => x.id === b.id);
      if (!z || z.reshenie) return net(409, "resheno");
      if (b.delo === "ostavit") {
        if (z.status !== "done") return net(409, "ne_gotovo");
        Object.assign(z, { reshenie: "ostavleno", pered_novoj: !!b.pered_novoj });
        tekushie.set(z.list, z.versiya!);
      } else if (z.status === "queued" || z.status === "running") z.status = "cancelled";
      else z.reshenie = "otmeneno";
      return ok({ tekushaya: tekushie.get(z.list) ?? 1 });
    }
    prislano.push(body);
    const p = dorabotkaIn.safeParse(body);
    if (!p.success) return net(400, "bad_request");
    if (limit) return net(429, limit);
    if (zanyat(p.data.list)) return net(409, "busy");
    const { list, tekst, oblast, uroven, baza } = p.data;
    return ok({ id: postavit(list, { tekst, oblast, uroven, baza }).id }, 201);
  }

  const poslednee = (list: string) => lista(list).at(-1)!;
  return {
    otvetit,
    prislano,
    poslednee,
    /** Воркер понарошку: готово или сбой. */
    gotovo(list: string) {
      const z = poslednee(list);
      const versiya = Math.max(1, ...lista(list).map((x) => x.versiya ?? 1)) + 1;
      Object.assign(z, { status: "done", versiya });
      itogi.set(z.id, { ...itog, versiya });
    },
    sboj(list: string) { poslednee(list).status = "failed"; },
    chuzhoj(list: string) { postavit(list, { status: "running", tekst: "запрос из другой вкладки" }); },
    ischerpat() { limit = "limit_day"; },
  };
}
