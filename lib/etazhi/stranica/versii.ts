// «Доработать»: рисунки версий листа. Версия 1 — картинки самой страницы; 2+ — по plan и result итога доработки.

import type { Api, Itog } from "@/lib/etazhi/stranica/api";
import { adres3d, narisovat, urovniPlana, type Uroven } from "@/lib/etazhi/stranica/risunok";

export type Versiya = { urovni: Uroven[]; itog: Itog | null; walk3d: string | null };
export type Original = { plans: string[]; walk: string | null };

async function tekst(url: string): Promise<string> {
  const r = await fetch(url);
  if (!r.ok) throw new Error(String(r.status));
  return r.text();
}

export function sdelatVersii(api: Api, css: string) {
  const kesh = new Map<string, Promise<Versiya>>();
  const odin = (kluch: string, f: () => Promise<Versiya>): Promise<Versiya> => {
    const bylo = kesh.get(kluch);
    if (bylo) return bylo;
    const p = f();
    kesh.set(kluch, p);
    p.catch(() => kesh.delete(kluch));                       // неудача не запоминается — следующий раз загрузим заново
    return p;
  };
  return {
    pervaya: (o: Original): Promise<Versiya> => odin(`1:${o.plans.join()}`, async () => {
      const svgs = await Promise.all(o.plans.map(tekst));
      const imena = o.walk ? urovniPlana(JSON.parse(await tekst(o.walk))) : [];
      return { urovni: svgs.map((svg, i) => ({ id: imena[i]?.id ?? `L${i}`, name: imena[i]?.name ?? `План ${i + 1}`, svg, url: o.plans[i]! })), itog: null, walk3d: null };
    }),
    izItoga: (id: string, pw: string | null): Promise<Versiya> => odin(id, async () => {
      const itog = await api.itog(id);
      const urovni = itog ? narisovat(itog, css) : [];
      if (!itog || !urovni.length) throw new Error("нет итога доработки");
      return { urovni, itog, walk3d: pw ? adres3d(pw, itog.plan) : null };
    }),
  };
}
