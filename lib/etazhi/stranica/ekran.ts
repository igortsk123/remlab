// «Доработать»: показать то, что положено текущему листу, — ожидание, «было | стало», сбой или ничего.

import type { Zapis } from "@/lib/etazhi/stranica/api";
import type { Deystviya } from "@/lib/etazhi/stranica/deystviya";
import { el, knopka } from "@/lib/etazhi/stranica/dom";
import { ekranOshibka, ekranZhdem, zakrytIstoriyu } from "@/lib/etazhi/stranica/ekrany";
import { naiti, tekushij } from "@/lib/etazhi/stranica/listalka";
import type { Okno } from "@/lib/etazhi/stranica/okno";
import type { Polosa } from "@/lib/etazhi/stranica/polosa";
import { idyot, type Sostoyanie } from "@/lib/etazhi/stranica/sostoyanie";
import { ekranSravnenie } from "@/lib/etazhi/stranica/sravnenie";

export function sdelatEkran(s: Sostoyanie, okno: Okno, polosa: Polosa, d: () => Deystviya) {
  function oshibka(tekst: string, ves: boolean, eshche: () => void, zakryt: () => void): void {
    okno.otkryt("oshibka");
    ekranOshibka(okno.box, { tekst, ves, eshche, zakryt });
  }

  async function sravnit(name: string, z: Zapis, moj: string): Promise<void> {
    okno.otkryt("srav");
    okno.box.append(el("div", { class: "zhdem", role: "status" }, el("i"), el("span", {}, "Открываю «Стало»…")));
    okno.kluch = moj;
    try {
      const m = naiti(name)!;
      const stalo = await s.versii.izItoga(z.id, m.nabor.pw);
      const bylo = stalo.bylo ?? (await s.versiya(name, z.baza)).urovni;
      if (okno.kluch !== moj) return;
      okno.box.replaceChildren();
      ekranSravnenie({
        box: okno.box, alt: `План ${name}`, bylo, stalo: stalo.urovni, oblast: z.oblast, uroven: z.uroven,
        izmeneniya: stalo.itog?.izmeneniya, zametka: s.limitTekst(name), ostavit: () => void d().reshit(name, z, "ostavit"),
        otmenit: () => void d().reshit(name, z, "otmenit"), eshche: () => void d().reshit(name, z, "ostavit", true),
      });
    } catch {
      if (okno.kluch === moj) okno.box.replaceChildren(el("div", { class: "zhdem", role: "alert" }, el("b", {}, "!"),
        el("span", {}, "Не удалось открыть «Стало»"), knopka("Ещё раз", () => { okno.kluch = ""; ekran(); }, { class: "dgl" })));
    }
  }

  function narisovat(name: string, z: Zapis | null, moj: string): void {
    const neUshlo = s.neUshlo.get(name);
    if (neUshlo) {
      oshibka(neUshlo.text, neUshlo.ves, () => void d().otpravit(name, neUshlo), () => {
        s.neUshlo.delete(name);
        s.chernoviki.set(name, neUshlo);
        ekran();
      });
    } else if (!z || idyot(z.status)) {
      okno.otkryt("zhdem");
      ekranZhdem(okno.box, { chuzhoj: !!z && !s.svoj(z.id), otmenit: z ? () => void d().otmenit(name, z) : null });
    } else if (z.status === "failed") {
      oshibka(z.tekst, z.oblast === "ves_plan", () => void d().eshcheRaz(name, z), () => void d().zakrytOshibku(name, z));
    } else void sravnit(name, z, moj);
    okno.kluch = moj;
  }

  function ekran(): void {
    const name = tekushij().name, z = s.aktivnyj(name);
    const moj = s.neUshlo.has(name) ? `${name}:ne-ushlo` : s.shlyom.has(name) ? `${name}:shlyom` : z ? `${name}:${z.id}:${z.status}` : "";
    if (moj && moj !== okno.kluch) {
      zakrytIstoriyu();
      narisovat(name, s.shlyom.has(name) ? null : z, moj);
    } else if (!moj && okno.rezhim && !(okno.rezhim === "vybor" && okno.list === name)) okno.otkryt(null);   // выделение не сбивать
    polosa.knopki();
    polosa.znachki();
  }

  return ekran;
}
