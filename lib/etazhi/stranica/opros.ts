// «Доработать»: опрос сервера — готовые доработки на этом и других листах, запросы из других вкладок.

import type { ListSvodka } from "@/lib/etazhi/stranica/api";
import { vsplyvashka } from "@/lib/etazhi/stranica/ekrany";
import { naiti, tekushij } from "@/lib/etazhi/stranica/listalka";
import { idyot, type Sostoyanie } from "@/lib/etazhi/stranica/sostoyanie";

const OPROS_MS = 5000;
/** Когда ничего не ждём, спрашиваем раз в столько тиков (30 с). */
const REDKO = 6;

const inache = (a?: ListSvodka, b?: ListSvodka): boolean =>
  a?.id !== b?.id || a?.status !== b?.status || a?.reshenie !== b?.reshenie || a?.tekushaya !== b?.tekushaya;

type Svyaz = { obnovit: (name: string) => Promise<void>; znachki: () => void; otkryt: (i: number, j: number) => void };

export function zapustitOpros(s: Sostoyanie, { obnovit, znachki, otkryt }: Svyaz): void {
  let tik = 0;
  async function opros(): Promise<void> {
    tik += 1;
    const zhdyom = [...s.svodka.values()].some((x) => idyot(x.status));
    if (document.hidden || (!zhdyom && tik % REDKO)) return;
    const novaya = await s.api.stranica();
    if (!novaya) return;
    const bylo = s.svodka;
    s.svodka = new Map(novaya.map((x) => [x.list, x]));
    const zdes = tekushij().name;
    for (const [name, x] of s.svodka) {
      const p = bylo.get(name);
      if (name === zdes || !p || !idyot(p.status) || (x.status !== "done" && x.status !== "failed")) continue;
      const m = naiti(name);
      if (m) vsplyvashka(`Лист ${m.j + 1}${x.status === "done" ? ": готово" : ": не получилось"} · открыть`, () => otkryt(m.i, m.j));
    }
    if (inache(bylo.get(zdes), s.svodka.get(zdes))) await obnovit(zdes);
    znachki();
  }
  setInterval(() => void opros(), OPROS_MS);
}
