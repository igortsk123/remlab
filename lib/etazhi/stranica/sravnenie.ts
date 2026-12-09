// «Доработать»: «Было | Стало» и решение. Подсветка и число «вне рамки» — только из списка изменённого с сервера.

import type { Izmenenie, Itog, Oblast } from "@/lib/etazhi/stranica/api";
import { el, knopka } from "@/lib/etazhi/stranica/dom";
import { dolyaIz, kolca, podsvetit, union, viewBoxOf, vRamke } from "@/lib/etazhi/stranica/geom";
import { svgUrl, type Uroven } from "@/lib/etazhi/stranica/risunok";
import { stsena, type Stsena } from "@/lib/etazhi/stranica/stsena";

type Opcii = {
  box: HTMLElement; alt: string; bylo: Uroven[]; stalo: Uroven[]; oblast: Oblast; uroven: string | null; izmeneniya: Itog["izmeneniya"];
  zametka: string | null; ostavit: () => void; otmenit: () => void; eshche: () => void;
};

export function ekranSravnenie(o: Opcii, vybran: string | null = o.uroven, mignut = false): void {
  const novyj = o.stalo.find((u) => u.id === vybran) ?? o.stalo[0]!;
  const staryj = o.bylo.find((u) => u.id === novyj.id) ?? o.bylo[0]!;
  const spisok: Izmenenie[] = o.izmeneniya ?? [];
  const a = viewBoxOf(staryj.svg)!, b = viewBoxOf(novyj.svg)!, vb = union(a, b);
  const zdes = !o.uroven || novyj.id === o.uroven;
  const v = { ramka: zdes || o.oblast === "ves_plan" ? dolyaIz(o.oblast, vb) : null, ves: o.oblast === "ves_plan" };
  const sStalo: Stsena = stsena(svgUrl(podsvetit(vRamke(novyj.svg, vb), spisok, novyj.id)), `${o.alt}: стало`, v, { kolca: kolca(spisok, novyj.id, vb) });
  const para = el("div", { class: "para", "data-vid": "stalo" },
    el("div", { class: "pol bylo" }, el("span", {}, "Было"), stsena(svgUrl(vRamke(staryj.svg, vb)), `${o.alt}: было`, v)),
    el("div", { class: "pol stalo" }, el("span", {}, "Стало"), sStalo));
  const bB = knopka("Было", () => pokaz("bylo"), { "aria-pressed": "false" });
  const bS = knopka("Стало", () => pokaz("stalo"), { "aria-pressed": "true" });
  const pokaz = (k: string) => { para.dataset.vid = k; bB.setAttribute("aria-pressed", String(k === "bylo")); bS.setAttribute("aria-pressed", String(k === "stalo")); };
  kasaniya(para, pokaz);
  const vne = spisok.filter((i) => !i.v_ramke);
  const mig = () => {
    pokaz("stalo");
    sStalo.querySelectorAll<HTMLElement>(".kolco").forEach((k) => { k.hidden = true; void k.offsetWidth; k.hidden = false; });   // заново мигнуть
  };
  const pokazatVne = () => {
    if (vne.some((i) => i.uroven === novyj.id)) return mig();
    o.box.replaceChildren();                                  // изменённое — на другом этаже: открыть его и обвести
    ekranSravnenie(o, vne[0]!.uroven, true);
  };
  const perekluchit = (id: string) => { o.box.replaceChildren(); ekranSravnenie(o, id); };
  o.box.append(...[
    o.stalo.length > 1 ? el("div", { class: "dr etazhi", role: "group", "aria-label": "Какой план" },
      ...o.stalo.map((x) => knopka(x.name, () => perekluchit(x.id), { "aria-pressed": String(x.id === novyj.id) }))) : null,
    el("div", { class: "perekl", role: "group", "aria-label": "Было или стало" }, bB, bS),
    para,
    vne.length ? knopka(`Изменено вне рамки: ${vne.length} · показать`, pokazatVne, { class: "vne" }) : null,
    el("div", { class: "dr srav-kn" },
      knopka("Оставить", o.ostavit, { class: "dgl" }),
      knopka("Отменить", o.otmenit),
      knopka("Доработать ещё", o.eshche, { disabled: !!o.zametka, title: o.zametka })),
    o.zametka ? el("div", { class: "limit" }, o.zametka) : null,
  ].filter((x): x is HTMLDivElement | HTMLButtonElement => !!x));
  if (mignut) requestAnimationFrame(mig);
}

/** Телефон (один план): коснуться — переключить; держать — показать другой, отпустить — вернуть. */
function kasaniya(para: HTMLElement, pokaz: (k: string) => void): void {
  let d: { x: number; y: number; bylo: string; derzhim: boolean; t: number } | null = null;
  const drugoj = (k: string) => (k === "stalo" ? "bylo" : "stalo");
  const odin = matchMedia("(orientation:portrait)");
  para.addEventListener("pointerdown", (e) => {
    if (!odin.matches) return;
    const novoe = { x: e.clientX, y: e.clientY, bylo: para.dataset.vid ?? "stalo", derzhim: false, t: 0 };
    novoe.t = window.setTimeout(() => { novoe.derzhim = true; pokaz(drugoj(novoe.bylo)); }, 300);
    d = novoe;
  });
  const otpustit = (tap: boolean) => (e: PointerEvent) => {
    if (!d) return;
    clearTimeout(d.t);
    if (d.derzhim) pokaz(d.bylo);
    else if (tap && Math.hypot(e.clientX - d.x, e.clientY - d.y) < 10) pokaz(drugoj(d.bylo));
    d = null;
  };
  para.addEventListener("pointerup", otpustit(true));
  para.addEventListener("pointercancel", otpustit(false));
  para.addEventListener("pointerleave", otpustit(false));
  para.addEventListener("contextmenu", (e) => e.preventDefault());
}
