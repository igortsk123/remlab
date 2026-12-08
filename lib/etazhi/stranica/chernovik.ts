// «Доработать»: этаж базовой версии листа и черновик из прежнего запроса.

import type { Zapis } from "@/lib/etazhi/stranica/api";
import { dolyaIz, viewBoxOf } from "@/lib/etazhi/stranica/geom";
import type { Otpravka, Sostoyanie } from "@/lib/etazhi/stranica/sostoyanie";

/** Этаж запроса (или первый) в версии `baza` и рамка его рисунка. */
export async function etazh(s: Sostoyanie, name: string, baza: number, uroven: string | null) {
  const v = await s.versiya(name, baza).catch(() => null);
  const u = v?.urovni.find((x) => x.id === uroven) ?? v?.urovni[0];
  const vb = u ? viewBoxOf(u.svg) : null;
  return u && vb ? { u, vb, urovni: v!.urovni } : null;
}

/** Рамку и текст прежнего запроса — обратно в черновик. */
export async function vChernovik(s: Sostoyanie, name: string, z: Zapis): Promise<Otpravka | null> {
  const e = await etazh(s, name, z.baza, z.uroven);
  if (!e) return null;
  const c: Otpravka = { ramka: dolyaIz(z.oblast, e.vb), ves: z.oblast === "ves_plan", text: z.tekst, uroven: e.u.id, baza: z.baza };
  s.chernoviki.set(name, c);
  return c;
}
