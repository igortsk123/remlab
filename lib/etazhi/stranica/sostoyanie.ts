// «Доработать»: что известно о листах — ответы сервера, черновики и показанная версия.

import type { Api, ListSostoyanie, ListSvodka, Zapis } from "@/lib/etazhi/stranica/api";
import { LIMIT_TEKST } from "@/lib/etazhi/stranica/dom";
import { naiti, type List } from "@/lib/etazhi/stranica/listalka";
import { sdelatVersii, type Original, type Versiya } from "@/lib/etazhi/stranica/versii";
import type { Chernovik } from "@/lib/etazhi/stranica/vybor";

/** `baza` — версия листа, на которой нарисована рамка черновика; `rid` — номер отправки для повтора после обрыва. */
export type Otpravka = Chernovik & { baza?: number; rid?: string };
export type Metka = "zhdem" | "srav" | "oshibka" | "";
export const idyot = (s: string): boolean => s === "queued" || s === "running";

const SVOI = "etazhi-dorabotka-svoi";

export function sdelatSostoyanie(api: Api, css: string, listy: ListSvodka[]) {
  const versii = sdelatVersii(api, css);
  const sost = new Map<string, ListSostoyanie>();
  const shlyom = new Map<string, Otpravka>();                 // POST в пути
  const neUshlo = new Map<string, Otpravka>();                // сервер не принял
  const originaly = new Map<string, Original>();
  const original = (x: List): Original => originaly.get(x.name) ?? originaly.set(x.name, x.nash).get(x.name)!;
  const svoi = (): string[] => { try { return JSON.parse(localStorage.getItem(SVOI) ?? "[]") as string[]; } catch { return []; } };
  const s = {
    api, versii, sost, shlyom, neUshlo, original,
    svodka: new Map(listy.map((x) => [x.list, x])),
    chernoviki: new Map<string, Otpravka>(),
    pokazano: new Map<string, { v: number; walk3d: string | null }>(),
    /** Запрос этого браузера (его можно отменить) — чужой показывается как «лист уже дорабатывается». */
    svoj: (id: string): boolean => svoi().includes(id),
    zapomnit(id: string): void {
      try { localStorage.setItem(SVOI, JSON.stringify([...svoi(), id].slice(-100))); } catch { /* закрытое хранилище */ }
    },
    /** Нерешённый запрос листа. */
    aktivnyj(name: string): Zapis | null {
      const z = sost.get(name)?.istoriya.at(-1);
      return z && !z.reshenie && z.status !== "cancelled" ? z : null;
    },
    limitTekst(name: string): string | null {
      const l = sost.get(name)?.limit;
      return l ? LIMIT_TEKST[l] : null;
    },
    /** Для значка листа и точки на стрелке: что с его запросом. */
    metka(name: string): Metka {
      if (neUshlo.has(name)) return "oshibka";
      if (shlyom.has(name)) return "zhdem";
      const z = s.svodka.get(name);
      if (!z || z.reshenie || z.status === "cancelled") return "";
      return idyot(z.status) ? "zhdem" : z.status === "done" ? "srav" : "oshibka";
    },
    /** Рисунки версии `v` листа: 1 — из страницы, дальше — из итога той доработки, что её создала. */
    async versiya(name: string, v: number): Promise<Versiya> {
      const m = naiti(name)!;
      if (v === 1) return versii.pervaya(original(m.x));
      const z = sost.get(name)?.istoriya.find((q) => q.versiya === v);
      if (!z) throw new Error(`нет версии ${v}`);
      return versii.izItoga(z.id, m.nabor.pw);
    },
    /** Поставить в страницу рисунки версии `v`. → изменилось ли показанное. */
    async primenit(name: string, v: number): Promise<boolean> {
      const m = naiti(name);
      if (!m || (s.pokazano.get(name)?.v ?? 1) === v) return false;
      const o = original(m.x);
      if (v === 1) {
        m.x.nash = o;
        s.pokazano.delete(name);
        return true;
      }
      const ver = await s.versiya(name, v).catch(() => null);
      if (!ver) return false;
      m.x.nash = { plans: ver.urovni.map((u) => u.url), walk: o.walk && `${o.walk}#v${v}` };
      s.pokazano.set(name, { v, walk3d: ver.walk3d });
      return true;
    },
  };
  return s;
}

export type Sostoyanie = ReturnType<typeof sdelatSostoyanie>;
