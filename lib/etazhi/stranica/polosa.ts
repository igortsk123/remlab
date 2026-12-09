// «Доработать»: то, что добавляется к самой странице — кнопки у плана, значок листа, точки на стрелках, строка лимита.

import { byId, el, knopka } from "@/lib/etazhi/stranica/dom";
import { sosedi, tekushij } from "@/lib/etazhi/stranica/listalka";
import type { Sostoyanie } from "@/lib/etazhi/stranica/sostoyanie";

const ZNAK = { zhdem: "дорабатывается", srav: "готово", oshibka: "не получилось" } as const;

export function sdelatPolosu(s: Sostoyanie, on: { dorabotat: () => void; istoriya: () => void }) {
  const vidy = byId("v2d").parentElement!;
  const polosa = vidy.parentElement!;
  const bIst = knopka("", on.istoriya, { id: "bIst", hidden: true });
  const bDor = knopka("Доработать", on.dorabotat, { id: "dorab", disabled: true });
  polosa.insertBefore(bIst, polosa.firstChild);
  polosa.insertBefore(el("span", { class: "sled" }), polosa.querySelector(".gr"));
  polosa.insertBefore(bDor, vidy);
  const limit = el("div", { id: "limit", hidden: true });
  polosa.after(limit);
  const znak = el("span", { id: "znak", hidden: true });
  byId("num").after(znak);

  function knopki(): void {
    const x = tekushij(), z = s.sost.get(x.name), t = s.limitTekst(x.name);
    bIst.hidden = !z || (z.tekushaya === 1 && !z.istoriya.some((q) => q.reshenie || q.status === "cancelled"));
    if (z) bIst.replaceChildren("История", el("span", { class: "dl" }, ` · версия ${z.tekushaya}`));
    bDor.disabled = !z || !!t || !s.original(x).plans.length;
    bDor.title = t ?? "";
    limit.textContent = t ?? "";
    limit.hidden = !t;
  }

  function znachki(): void {
    const m = s.metka(tekushij().name);
    znak.hidden = !m;
    if (m) {
      znak.dataset.s = m;
      znak.textContent = ZNAK[m];
    }
    const { listy, mesto } = sosedi();
    for (const [id, chast, podpis] of [["prev", listy.slice(0, mesto), "Предыдущий лист"], ["next", listy.slice(mesto + 1), "Следующий лист"]] as const) {
      const tam = chast.map((x) => s.metka(x.name)).filter(Boolean);
      const tochka = tam.includes("srav") ? "srav" : tam[0] ?? "";
      const b = byId(id);
      if (tochka) b.dataset.znak = tochka; else delete b.dataset.znak;
      b.setAttribute("aria-label", podpis + (tochka === "srav" ? " (там готова доработка)" : tochka === "zhdem" ? " (там идёт доработка)" : ""));
    }
  }

  return { knopki, znachki };
}

export type Polosa = ReturnType<typeof sdelatPolosu>;
