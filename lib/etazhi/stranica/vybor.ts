// «Доработать»: экран выделения — этаж (если планов несколько), рамка, «Весь план», поле «Что доработать», «Отправить».

import CFG from "@/lib/etazhi/dorabotka.json";
import { byId, el, knopka } from "@/lib/etazhi/stranica/dom";
import { stsena, vesPlan, type Vybor } from "@/lib/etazhi/stranica/stsena";
import type { Uroven } from "@/lib/etazhi/stranica/risunok";

export type Chernovik = Vybor & { text: string; uroven: string | null };
export const pustoj = (): Chernovik => ({ ramka: null, ves: false, text: "", uroven: null });

type Opcii = {
  box: HTMLElement; alt: string; foto: string | null; urovni: Uroven[]; c: Chernovik; zametka: string | null;
  otpravit: () => void; zakryt: () => void;
};

export function ekranVybor(o: Opcii): void {
  const { c } = o;
  const u = o.urovni.find((x) => x.id === c.uroven) ?? o.urovni[0]!;
  c.uroven = u.id;
  const otpr = knopka("Отправить", o.otpravit, { id: "bOtpr", class: "dgl" });
  const plashka = el("div", { id: "plashka" });
  const bObl = knopka("Выделить область", () => { if (c.ves) c.ramka = null; c.ves = false; s.risovat(); obnovit(); }, { id: "bObl" });
  const bVes = knopka("Весь план", () => { Object.assign(c, vesPlan()); s.risovat(); obnovit(); }, { id: "bVes" });
  const obnovit = () => {
    bObl.setAttribute("aria-pressed", String(!c.ves));
    bVes.setAttribute("aria-pressed", String(c.ves));
    otpr.disabled = !(c.ramka && c.text.trim()) || !!o.zametka;
    plashka.textContent = !c.ramka ? "рамка: не выделена" : c.ves ? "рамка: весь план" : "рамка: часть плана";
  };
  const s = stsena(u.url, o.alt, c, { pravit: true, izmeneno: obnovit });
  const pole = el("textarea", { id: "chto", placeholder: "Что доработать", "aria-label": "Что доработать", rows: 2, maxlength: CFG.tekst_max });
  pole.value = c.text;
  pole.oninput = () => { c.text = pole.value; obnovit(); };
  pole.onfocus = klaviatura;
  pole.onblur = () => setTimeout(klaviatura, 200);
  pole.onkeydown = (e) => e.stopPropagation();               // стрелки двигают курсор, а не листы
  otpr.onmousedown = (e) => e.preventDefault();              // нажатие не уводит курсор и не дёргает экран под пальцем
  const etazhi = o.urovni.length > 1 ? el("div", { class: "dr etazhi", role: "group", "aria-label": "Какой план" },
    ...o.urovni.map((x) => knopka(x.name, () => {
      Object.assign(c, { uroven: x.id, ramka: null, ves: false });
      o.box.replaceChildren();
      byId("sheet").querySelector("#foto")?.remove();
      ekranVybor(o);
    }, { "aria-pressed": String(x.id === u.id) }))) : null;
  const chasti: (HTMLElement | null)[] = [
    el("div", { class: "dr verh" }, bObl, bVes, knopka("✕", o.zakryt, { class: "vpravo", "aria-label": "Закрыть доработку", title: "Закрыть" })),
    etazhi,
    s,
    plashka,
    o.zametka ? el("div", { class: "limit", role: "status" }, o.zametka) : null,
    el("div", { class: "dniz" }, pole, otpr),
  ];
  o.box.append(...chasti.filter((x): x is HTMLElement => !!x));
  if (o.foto) polosaFoto(o.foto);
  vysota = Math.max(window.innerHeight, window.visualViewport?.height ?? 0);
  obnovit();
}

/** Телефон: фото листа свёрнуто в полоску, чтобы плану досталось больше места. */
function polosaFoto(src: string): void {
  const podpis = el("span", {}, "Фото листа — развернуть");
  const b = el("button", { type: "button", id: "foto", "aria-expanded": "false" }, el("img", { src, alt: "" }), podpis);
  b.onclick = () => {
    const da = document.body.classList.toggle("d-foto");
    podpis.textContent = da ? "Свернуть фото" : "Фото листа — развернуть";
    b.setAttribute("aria-expanded", String(da));
  };
  byId("sheet").append(b);
}

// Клавиатура телефона: держим экран по видимой части окна (iPhone окно не сжимает, только visualViewport).
let vysota = 0;                                              // высота окна без клавиатуры
function klaviatura(): void {
  const v = window.visualViewport, b = document.body.style, pole = document.getElementById("chto");
  const da = !!v && matchMedia("(pointer:coarse)").matches && !!pole && document.activeElement === pole && vysota - v.height > 150;
  document.body.classList.toggle("d-klava", da);
  if (!da || !v) { b.height = b.top = b.position = b.width = ""; return; }
  b.position = "fixed";
  b.width = "100%";
  b.height = `${v.height}px`;
  b.top = `${v.offsetTop}px`;
}
export function slushatKlaviaturu(): void {
  for (const t of ["resize", "scroll"]) window.visualViewport?.addEventListener(t, klaviatura);
}
