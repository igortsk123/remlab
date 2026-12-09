// «Доработать»: окно поверх плана и что в нём сейчас — выделение, ожидание, «было | стало» или сбой.

import { byId, el } from "@/lib/etazhi/stranica/dom";
import { tekushij } from "@/lib/etazhi/stranica/listalka";
import { zabytStseny } from "@/lib/etazhi/stranica/stsena";

export type Rezhim = "vybor" | "zhdem" | "srav" | "oshibka" | null;

export function sdelatOkno() {
  const box = el("div", { id: "dbox", hidden: true });
  byId("plan").append(box);
  const o = {
    box,
    rezhim: null as Rezhim,
    /** Лист, для которого открыт режим. */
    list: "",
    /** Что уже нарисовано (`лист:запрос:состояние`) — чтобы не перерисовывать то же самое под рукой. */
    kluch: "",
    otkryt(r: Rezhim): void {
      o.rezhim = r;
      o.list = r ? tekushij().name : "";
      o.kluch = "";
      document.body.style.cssText = "";
      zabytStseny();
      document.body.classList.remove("d-klava", "d-foto");
      document.body.classList.toggle("d-rab", !!r);
      for (const k of ["vybor", "zhdem", "srav", "oshibka"]) document.body.classList.toggle(`d-${k}`, r === k);
      document.getElementById("foto")?.remove();
      box.hidden = !r;
      box.replaceChildren();
    },
  };
  return o;
}

export type Okno = ReturnType<typeof sdelatOkno>;
