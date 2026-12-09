// «Доработать»: рамку тянут мышью или пальцем — новая, перенос, за ручки.

import type { Dolya } from "@/lib/etazhi/stranica/geom";
import type { Stsena, Vybor } from "@/lib/etazhi/stranica/stsena";

/** `posle` — после каждого изменения рамки. */
export function tyanut(s: Stsena, sloj: HTMLElement, v: Vybor, posle: () => void): void {
  type Tochka = { x: number; y: number; W: number; H: number };
  let d: { t: Tochka; bylo: Dolya | null; k: string } | null = null;
  const tochka = (e: PointerEvent): Tochka => {
    const b = sloj.getBoundingClientRect(), v01 = (a: number) => Math.min(1, Math.max(0, a));
    return { x: v01((e.clientX - b.left) / b.width), y: v01((e.clientY - b.top) / b.height), W: b.width, H: b.height };
  };
  s.addEventListener("pointerdown", (e) => {
    if (e.button) return;
    const t = tochka(e), k = (e.target as HTMLElement).dataset?.r, r = v.ramka;
    const vn = r && !v.ves && t.x > r.x && t.x < r.x + r.w && t.y > r.y && t.y < r.y + r.h;
    d = { t, bylo: r && { ...r }, k: k ?? (vn ? "move" : "new") };
    s.setPointerCapture(e.pointerId);
    e.preventDefault();
  });
  s.addEventListener("pointermove", (e) => {
    if (!d) return;
    const t = tochka(e), minX = Math.min(0.9, 30 / t.W), minY = Math.min(0.9, 30 / t.H), b = d.bylo;
    if (d.k === "new") {
      if (Math.abs(t.x - d.t.x) * t.W < 10 && Math.abs(t.y - d.t.y) * t.H < 10) return;
      v.ramka = { x: Math.min(t.x, d.t.x), y: Math.min(t.y, d.t.y), w: Math.abs(t.x - d.t.x), h: Math.abs(t.y - d.t.y) };
    } else if (d.k === "move" && b) {
      v.ramka = { x: Math.min(1 - b.w, Math.max(0, b.x + t.x - d.t.x)), y: Math.min(1 - b.h, Math.max(0, b.y + t.y - d.t.y)), w: b.w, h: b.h };
    } else if (b) {
      let x1 = b.x, y1 = b.y, x2 = b.x + b.w, y2 = b.y + b.h;
      if (d.k.includes("w")) x1 = Math.min(t.x, x2 - minX);
      if (d.k.includes("e")) x2 = Math.max(t.x, x1 + minX);
      if (d.k.includes("n")) y1 = Math.min(t.y, y2 - minY);
      if (d.k.includes("s")) y2 = Math.max(t.y, y1 + minY);
      v.ramka = { x: x1, y: y1, w: x2 - x1, h: y2 - y1 };
    }
    v.ves = false;
    posle();
  });
  const konec = () => {
    if (d?.k === "new" && v.ramka) {
      v.ramka.w = Math.max(v.ramka.w, 0.04);
      v.ramka.h = Math.max(v.ramka.h, 0.04);
      posle();
    }
    d = null;
  };
  s.addEventListener("pointerup", konec);
  s.addEventListener("pointercancel", konec);
}
