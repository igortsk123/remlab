// «Доработать»: ожидание, сбой, история листа, всплывашка про другой лист.

import type { Zapis } from "@/lib/etazhi/stranica/api";
import { byId, el, kogda, knopka } from "@/lib/etazhi/stranica/dom";

export function ekranZhdem(box: HTMLElement, o: { chuzhoj: boolean; otmenit: (() => void) | null }): void {
  box.append(el("div", { class: "zhdem", role: "status" },
    el("i"),
    el("span", {}, o.chuzhoj ? "Этот лист уже дорабатывается" : "Нейросеть дорабатывает… ~2–5 мин"),
    o.chuzhoj ? el("small", {}, "запрос уже отправлен, ~2–5 мин") : o.otmenit ? knopka("Отменить запрос", o.otmenit) : null));
}

export function ekranOshibka(box: HTMLElement, o: { tekst: string; ves: boolean; eshche: () => void; zakryt: () => void; prichina?: string | null }): void {
  box.append(
    el("div", { class: "dr" }, knopka("✕", o.zakryt, { class: "vpravo", "aria-label": "Закрыть", title: "Закрыть" })),
    el("div", { class: "zhdem", role: "alert" },
      el("b", {}, "!"),
      el("span", {}, "Не получилось доработать — попробуйте ещё раз"),
      ...(o.prichina ? [el("small", { class: "prichina" }, o.prichina)] : []),
      el("small", {}, `«${o.tekst.trim()}» · ${o.ves ? "весь план" : "часть плана"}`),
      knopka("Ещё раз", o.eshche, { class: "dgl" })));
}

export function zakrytIstoriyu(): void {
  document.getElementById("ist")?.remove();
}

export function istoriya(o: { zapisi: Zapis[]; tekushaya: number; vernut: (v: number) => void }): void {
  zakrytIstoriyu();
  const vozvrat = (v: number) => (v === o.tekushaya ? el("em", {}, "сейчас") : knopka("Вернуть эту", () => o.vernut(v)));
  const stroka = (shapka: string, tekst: string, v: number | null, pometka?: boolean) => el("li", {},
    el("div", {}, el("small", {}, shapka), tekst, pometka ? el("small", {}, "оставлено перед новой доработкой") : null),
    v ? vozvrat(v) : null);
  const stroki = o.zapisi.slice().reverse().flatMap((z) => {
    const v = z.reshenie === "ostavleno" ? z.versiya : null;
    const chto = v ? `Версия ${v}` : z.status === "failed" ? "не получилось" : z.reshenie === "otmeneno" || z.status === "cancelled" ? "отменено" : null;
    return chto ? [stroka([chto, kogda(z.createdAt), z.kto].filter(Boolean).join(" · "), `«${z.tekst}»`, v, z.pered_novoj)] : [];
  });
  byId("plan").append(el("div", { class: "ist", id: "ist" },
    el("header", {}, el("strong", {}, `Сейчас версия ${o.tekushaya}`), knopka("✕", zakrytIstoriyu, { "aria-label": "Закрыть историю" })),
    el("ul", {}, ...stroki, stroka("Версия 1", "как прочла нейросеть", 1))));
}

let vspT = 0;
export function vsplyvashka(t?: string, on?: () => void): void {
  document.getElementById("vsp")?.remove();
  clearTimeout(vspT);
  if (!t) return;
  document.body.append(knopka(t, () => { vsplyvashka(); on?.(); }, { id: "vsp", role: "status" }));
  vspT = window.setTimeout(() => vsplyvashka(), 7000);
}
