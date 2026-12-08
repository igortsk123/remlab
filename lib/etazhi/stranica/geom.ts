// «Доработать»: расчёты без экрана. Рисунок плана (`PlanSvg`) — в сантиметрах плана, ручки — в метрах: см = м × 100.
// Рамка на экране — в долях картинки (`Dolya`), на сервер уходит в метрах (`Oblast`).

import type { Izmenenie, Oblast, Tochka } from "@/lib/etazhi/stranica/api";

export type Box = { x: number; y: number; w: number; h: number };
export type Dolya = Box;
export const VES: Dolya = { x: 0, y: 0, w: 1, h: 1 };
const SM_V_M = 100;
const okr = (v: number): number => Math.round(v * 1000) / 1000;

export function viewBoxOf(svg: string): Box | null {
  const m = /viewBox="([-\d.eE]+) ([-\d.eE]+) ([-\d.eE]+) ([-\d.eE]+)"/.exec(svg);
  return m ? { x: Number(m[1]), y: Number(m[2]), w: Number(m[3]), h: Number(m[4]) } : null;
}

export function union(a: Box, b: Box): Box {
  const x = Math.min(a.x, b.x), y = Math.min(a.y, b.y);
  return { x, y, w: Math.max(a.x + a.w, b.x + b.w) - x, h: Math.max(a.y + a.h, b.y + b.h) - y };
}

/** Тот же рисунок в другой рамке: «было» и «стало» должны стоять в одном масштабе, хотя габарит плана мог измениться. */
export function vRamke(svg: string, vb: Box): string {
  return svg.replace(/^<svg([^>]*)>/, (_, attrs: string) => {
    const bez = attrs.replace(/\s(width|height|viewBox)="[^"]*"/g, "");
    return `<svg width="${Math.round(vb.w)}" height="${Math.round(vb.h)}" viewBox="${vb.x} ${vb.y} ${vb.w} ${vb.h}"${bez}>`;
  });
}

export function oblastIz(r: Dolya, vb: Box, ves: boolean): Oblast {
  if (ves) return "ves_plan";
  const x = (d: number) => okr((vb.x + d * vb.w) / SM_V_M), y = (d: number) => okr((vb.y + d * vb.h) / SM_V_M);
  return { x1: x(r.x), y1: y(r.y), x2: x(r.x + r.w), y2: y(r.y + r.h) };
}

export function dolyaIz(o: Oblast, vb: Box): Dolya {
  if (o === "ves_plan") return VES;
  const x = (m: number) => Math.min(1, Math.max(0, (m * SM_V_M - vb.x) / vb.w)), y = (m: number) => Math.min(1, Math.max(0, (m * SM_V_M - vb.y) / vb.h));
  return { x: x(o.x1), y: y(o.y1), w: x(o.x2) - x(o.x1), h: y(o.y2) - y(o.y1) };
}

/** Рамки вокруг изменённого ВНЕ выделения (доли картинки) — для кнопки «показать». Только из списка сервера. */
export function kolca(list: Izmenenie[], uroven: string, vb: Box, pole = 25): Dolya[] {
  return list.filter((i) => !i.v_ramke && i.uroven === uroven).flatMap((i) => {
    const t: Tochka[] = [...(i.bylo ?? []), ...(i.stalo ?? [])];
    if (!t.length) return [];
    const xs = t.map((p) => p[0] * SM_V_M), ys = t.map((p) => p[1] * SM_V_M);
    const x = Math.min(...xs) - pole, y = Math.min(...ys) - pole;
    return [{ x: (x - vb.x) / vb.w, y: (y - vb.y) / vb.h, w: (Math.max(...xs) + pole - x) / vb.w, h: (Math.max(...ys) + pole - y) / vb.h }];
  });
}

export function vnutri(p: Tochka, poly: Tochka[]): boolean {
  let da = false;
  poly.forEach((a, i) => {
    const b = poly[(i + 1) % poly.length]!;
    if (a[1] > p[1] !== b[1] > p[1] && p[0] < a[0] + ((p[1] - a[1]) * (b[0] - a[0])) / (b[1] - a[1])) da = !da;
  });
  return da;
}

const AKCENT = "#b06a4a";
const TOCHKI = (t: Tochka[]): string => t.map((p) => `${okr(p[0] * SM_V_M)},${okr(p[1] * SM_V_M)}`).join(" ");

function figura(i: Izmenenie): string {
  const udaleno = i.chto === "udaleno";
  const t = udaleno ? i.bylo : i.stalo;
  if (!t || t.length < 2 || i.vid === "podpis" || i.vid === "ploshchad") return "";
  const stil = udaleno
    ? "fill:#d6d3d1;fill-opacity:.3;stroke:#a8a29e;stroke-width:6;stroke-dasharray:14 10"
    : `fill:${AKCENT};fill-opacity:.14;stroke:${AKCENT};stroke-width:${i.vid === "stena" ? 14 : i.vid === "proem" ? 20 : 7};stroke-opacity:.85`;
  return `<${t.length > 2 ? "polygon" : "polyline"} data-izm="${i.vid}-${i.chto}" points="${TOCHKI(t)}" style="${stil}"/>`;
}

/** «Стало» с подсветкой: изменённое и новое — терракотой, удалённое — бледным пунктиром; подписи красятся текстом. */
export function podsvetit(svg: string, list: Izmenenie[], uroven: string): string {
  const zdes = list.filter((i) => i.uroven === uroven);
  const podpisi = zdes.filter((i) => (i.vid === "podpis" || i.vid === "ploshchad") && i.chto !== "udaleno" && i.stalo);
  const krashenyj = svg.replace(/<text ([^>]*)>/g, (vsyo, attrs: string) => {
    const m = /(?:^|\s)x="([-\d.]+)" y="([-\d.]+)"/.exec(attrs);
    if (!m) return vsyo;
    const p: Tochka = [Number(m[1]) / SM_V_M, Number(m[2]) / SM_V_M];
    const ploshchad = attrs.includes("data-area");
    const da = podpisi.some((i) => (i.vid === "ploshchad") === ploshchad && vnutri(p, i.stalo!));
    return da ? `<text ${attrs} data-izm="tekst" style="fill:${AKCENT}">` : vsyo;
  });
  return krashenyj.replace(/<\/svg>\s*$/, `${zdes.map(figura).join("")}</svg>`);
}
