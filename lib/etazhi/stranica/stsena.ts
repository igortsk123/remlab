// «Доработать»: картинка плана с рамкой. Рамка — в долях картинки; на «было | стало» она же, без ручек.

import { el } from "@/lib/etazhi/stranica/dom";
import { VES, type Dolya } from "@/lib/etazhi/stranica/geom";
import { tyanut } from "@/lib/etazhi/stranica/tyanut";

export type Vybor = { ramka: Dolya | null; ves: boolean };
export type Stsena = HTMLDivElement & { risovat: () => void };

const RUCHKI = ["nw", "n", "ne", "e", "se", "s", "sw", "w"] as const;
const palec = (): boolean => matchMedia("(pointer:coarse)").matches;
const procenty = (r: Dolya) => `left:${r.x * 100}%;top:${r.y * 100}%;width:${r.w * 100}%;height:${r.h * 100}%`;

let sledit: ResizeObserver | null = null;
export function zabytStseny(): void {
  sledit?.disconnect();
  sledit = null;
}

/** `pravit` — рамку можно тянуть (`izmeneno` вызывается после каждого движения); `kolca` — скрытые обводки «вне рамки». */
export function stsena(src: string, alt: string, v: Vybor, o: { pravit?: boolean; kolca?: Dolya[]; izmeneno?: () => void } = {}): Stsena {
  const img = el("img", { alt, draggable: "false" });
  const ten = el("i"), r = el("div", { class: "ramka" });
  const sloj = el("div", { class: "sloj" }, el("div", { class: "ten" }, ten), r);
  if (o.pravit) for (const k of RUCHKI) r.append(el("b", { "data-r": k }));
  for (const k of o.kolca ?? []) sloj.append(el("u", { class: "kolco", hidden: true, style: procenty(k) }));
  const podsk = o.pravit ? el("div", { class: "podsk" }, el("span", { class: "mysh" }, "Растяните рамку на плане"), el("span", { class: "palec" }, "Проведите по плану пальцем")) : null;
  const s = el("div", { class: "stage" }, img, sloj, podsk) as Stsena;
  let trogali = false;
  s.risovat = () => {
    const W = s.clientWidth, H = s.clientHeight, w = img.naturalWidth, h = img.naturalHeight;
    if (!W || !H || !w || !h) return;
    const pole = o.pravit ? (palec() ? 8 : 14) : 0;              // поле под ручки, чтобы не обрезались
    const m = Math.min((W - 2 * pole) / w, (H - 2 * pole) / h), iw = w * m, ih = h * m;
    const mesto = { left: `${(W - iw) / 2}px`, top: `${(H - ih) / 2}px`, width: `${iw}px`, height: `${ih}px` };
    Object.assign(img.style, mesto);
    Object.assign(sloj.style, mesto);
    r.hidden = !v.ramka;
    ten.hidden = !v.ramka || !o.pravit;                          // на «было | стало» без затемнения — сравнивать весь план
    if (v.ramka) {
      r.style.cssText = ten.style.cssText = procenty(v.ramka);
      r.querySelectorAll("b").forEach((b) => {
        const k = b.dataset.r!;
        b.style.left = k.includes("w") ? "0" : k.includes("e") ? "100%" : "50%";
        b.style.top = k.includes("n") ? "0" : k.includes("s") ? "100%" : "50%";
      });
    }
    if (podsk) podsk.hidden = !!v.ramka || (trogali && palec());
  };
  img.onload = () => s.risovat();
  img.src = src;
  sledit ??= new ResizeObserver((zz) => zz.forEach((z) => (z.target as Stsena).risovat?.()));
  sledit.observe(s);
  if (o.pravit) {
    s.addEventListener("pointerdown", () => { trogali = true; if (palec()) podsk!.hidden = true; });
    tyanut(s, sloj, v, () => { s.risovat(); o.izmeneno?.(); });
  }
  return s;
}

export const vesPlan = (): Vybor => ({ ramka: { ...VES }, ves: true });
