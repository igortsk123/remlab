// Чертёж планировки для партнёра (план partner-api-01 § «Ручки v1» п. 3, § «Защита»; П3): из результата /try (`floorplanResult`) —
// только геометрия, как у чертежа архитектора. Стены — ось и толщина; проёмы — вид, центр, ширина, сторона открывания; комнаты —
// контур, тип, площадь м². Единицы — мм, округление до 10 мм; номера элементов непрозрачные (хеш номера задания и места элемента).
// SVG рисуется из ЭТОГО ЖЕ JSON (`vectorSvg`) — та же геометрия, без метаданных. Закрытый список полей — `contracts/partner-api.ts:partnerVector`
// (zod `.strict()`): флаги, уверенность, время шагов, лист, мебель, следы конвейера сюда не попадают.
// Без базы и сети — чистая функция, её берёт ручка `GET /api/partner/v1/plans/{id}/vector`.

import { createHash } from "node:crypto";
import { partnerVector, type PartnerVector } from "@/contracts/partner-api";
import type { FloorplanResult } from "@/contracts/trial";

type Pt = [number, number];
type Panel = FloorplanResult["panels"][number];

/** см → мм с округлением до 10 мм (план: «единицы — мм, округление до 10 мм»). */
export const mm = (cm: number): number => Math.round(cm) * 10;
/** Толщина, если её нет в результате: наружная 250 мм, внутренняя 100 мм. */
const T_DEFAULT_CM = { ext: 25, int: 10 } as const;
/** Проём относится к стене, если его центр не дальше 60 см от оси. */
const OPENING_WALL_MAX_CM = 60;

const opaque = (jobId: string, ...where: (string | number)[]): string =>
  createHash("sha256").update([jobId, ...where].join("|")).digest("base64url").slice(0, 12);

const ROOM_TYPE = { living: "living", bedroom: "bedroom", kitchen: "kitchen", bathroom: "bathroom", hall: "hall", other: "other" } as const;

function segDist(p: Pt, a: Pt, b: Pt): number {
  const dx = b[0] - a[0], dy = b[1] - a[1];
  const L2 = dx * dx + dy * dy;
  const t = L2 ? Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L2)) : 0;
  return Math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy));
}

function floorOf(jobId: string, p: Panel, fi: number): PartnerVector["floors"][number] {
  const axes = p.wallAxes ?? [];
  // начало чертежа — левый верхний угол всей геометрии этажа (лист и его поля наружу не уходят)
  const xs: number[] = [], ys: number[] = [];
  for (const w of axes) { xs.push(w.a[0], w.b[0]); ys.push(w.a[1], w.b[1]); }
  for (const r of p.rooms) for (const q of r.contour) { xs.push(q[0]); ys.push(q[1]); }
  const x0 = xs.length ? Math.min(...xs) : 0, y0 = ys.length ? Math.min(...ys) : 0;
  const P = (q: Pt): Pt => [mm(q[0] - x0), mm(q[1] - y0)];

  const walls = axes.map((w, i) => ({
    id: `w_${opaque(jobId, fi, "w", i)}`,
    a: P(w.a), b: P(w.b),
    thickness: Math.max(10, mm(w.t ?? w.tp ?? (w.ext ? T_DEFAULT_CM.ext : T_DEFAULT_CM.int))),
    exterior: w.ext,
  }));
  const openings = p.openings.map((o, i) => {
    let wall = null as string | null, best = OPENING_WALL_MAX_CM;
    axes.forEach((w, k) => {
      const d = segDist(o.c, w.a, w.b);
      if (d <= best) { best = d; wall = walls[k]!.id; }
    });
    const n = o.swing?.n;
    const len = n ? Math.hypot(n[0], n[1]) : 0;
    return {
      id: `o_${opaque(jobId, fi, "o", i)}`,
      type: o.kind,
      center: P(o.c),
      width: Math.max(10, mm(o.widthCm)),
      exterior: o.exterior,
      leaves: (o.leaves === 2 ? 2 : 1) as 1 | 2,
      wall,
      swing: n && len > 0
        ? { toward: [Math.round((n[0] / len) * 1000) / 1000, Math.round((n[1] / len) * 1000) / 1000] as Pt, hinge: o.swing?.h ? P(o.swing.h) : null }
        : null,
    };
  });
  const rooms = p.rooms.map((r, i) => ({
    id: `r_${opaque(jobId, fi, "r", i)}`,
    name: r.name,
    type: r.flags.includes("outdoor") ? ("outdoor" as const) : ROOM_TYPE[r.kind],
    contour: r.contour.map(P),
    areaM2: Math.round(r.areaM2 * 10) / 10,
    areaApprox: r.area_approx === true,
  }));
  return { id: `f_${opaque(jobId, fi, "f")}`, title: p.title, walls, openings, rooms };
}

/** Чертёж задания: этажи по порядку листа. Выход проверен закрытым списком полей — лишнее поле здесь бросит ошибку, а не уйдёт наружу. */
export function partnerVectorOf(jobId: string, externalRef: string, version: number, result: FloorplanResult): PartnerVector {
  return partnerVector.parse({
    planId: jobId, externalRef, vectorVersion: version, units: "mm",
    floors: result.panels.map((p, i) => floorOf(jobId, p, i)),
  });
}

// ── SVG ──
const esc = (s: string): string => s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]!);
const GAP = 1000;   // мм между этажами на одном листе

const extent = (f: PartnerVector["floors"][number]): { w: number; h: number } => {
  let w = 0, h = 0;
  for (const x of f.walls) { w = Math.max(w, x.a[0], x.b[0]); h = Math.max(h, x.a[1], x.b[1]); }
  for (const r of f.rooms) for (const q of r.contour) { w = Math.max(w, q[0]); h = Math.max(h, q[1]); }
  return { w, h };
};

function inside(q: Pt, ring: Pt[]): boolean {
  let c = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [xi, yi] = ring[i]!, [xj, yj] = ring[j]!;
    if ((yi > q[1]) !== (yj > q[1]) && q[0] < ((xj - xi) * (q[1] - yi)) / (yj - yi) + xi) c = !c;
  }
  return c;
}
const edgeDist = (q: Pt, ring: Pt[]): number => Math.min(...ring.map((a, i) => segDist(q, a, ring[(i + 1) % ring.length]!)));

/** Точка подписи комнаты — внутри контура, как можно дальше от стен (у Г-образной комнаты центр рамки бывает снаружи). */
export function labelPoint(ring: Pt[]): { at: Pt; room: number } {
  const xs = ring.map((q) => q[0]), ys = ring.map((q) => q[1]);
  const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
  let at: Pt = [(x0 + x1) / 2, (y0 + y1) / 2], room = inside(at, ring) ? edgeDist(at, ring) : -1;
  const N = 24;
  for (let i = 1; i < N; i++) for (let j = 1; j < N; j++) {
    const q: Pt = [x0 + ((x1 - x0) * i) / N, y0 + ((y1 - y0) * j) / N];
    if (!inside(q, ring)) continue;
    const d = edgeDist(q, ring);
    if (d > room * 1.15) { room = d; at = q; }                                              // центр — если он не хуже на 15 %
  }
  return { at: [Math.round(at[0]), Math.round(at[1])], room: Math.max(0, room) };
}

function floorSvg(f: PartnerVector["floors"][number]): string {
  const out: string[] = [];
  for (const r of f.rooms) {
    out.push(`<path d="M${r.contour.map((q) => `${q[0]} ${q[1]}`).join(" L")} Z" fill="${r.type === "outdoor" ? "#eef3f6" : "#f6f5f1"}" stroke="none"/>`);
  }
  for (const w of f.walls) out.push(`<line x1="${w.a[0]}" y1="${w.a[1]}" x2="${w.b[0]}" y2="${w.b[1]}" stroke="#2b2b2b" stroke-width="${w.thickness}" stroke-linecap="square"/>`);
  const byId = new Map(f.walls.map((w) => [w.id, w]));
  for (const o of f.openings) {
    const w = o.wall ? byId.get(o.wall) : undefined;
    if (!w) continue;                                                                       // проём без стены не рисуем (в JSON он есть)
    const L = Math.hypot(w.b[0] - w.a[0], w.b[1] - w.a[1]) || 1;
    const u: Pt = [(w.b[0] - w.a[0]) / L, (w.b[1] - w.a[1]) / L];
    const h = o.width / 2;
    const p1: Pt = [Math.round(o.center[0] - u[0] * h), Math.round(o.center[1] - u[1] * h)];
    const p2: Pt = [Math.round(o.center[0] + u[0] * h), Math.round(o.center[1] + u[1] * h)];
    out.push(`<line x1="${p1[0]}" y1="${p1[1]}" x2="${p2[0]}" y2="${p2[1]}" stroke="#ffffff" stroke-width="${w.thickness + 10}"/>`);
    if (o.type === "window") {
      // окно — как на чертеже: линии по обеим граням стены и посередине
      const nx = -u[1], ny = u[0];
      for (const k of [-1, 0, 1]) {
        const off = k * Math.max(0, w.thickness / 2 - 10);
        out.push(`<line x1="${Math.round(p1[0] + nx * off)}" y1="${Math.round(p1[1] + ny * off)}" x2="${Math.round(p2[0] + nx * off)}" y2="${Math.round(p2[1] + ny * off)}" stroke="#2b2b2b" stroke-width="20"/>`);
      }
    } else if (o.type === "door" && o.swing) {
      const hinge = o.swing.hinge && Math.hypot(o.swing.hinge[0] - p2[0], o.swing.hinge[1] - p2[1]) < Math.hypot(o.swing.hinge[0] - p1[0], o.swing.hinge[1] - p1[1]) ? p2 : p1;
      const free = hinge === p1 ? p2 : p1;
      const leaf: Pt = [Math.round(hinge[0] + o.swing.toward[0] * o.width), Math.round(hinge[1] + o.swing.toward[1] * o.width)];
      const cross = (free[0] - hinge[0]) * (leaf[1] - hinge[1]) - (free[1] - hinge[1]) * (leaf[0] - hinge[0]);
      out.push(`<path d="M${hinge[0]} ${hinge[1]} L${leaf[0]} ${leaf[1]} A${o.width} ${o.width} 0 0 ${cross > 0 ? 0 : 1} ${free[0]} ${free[1]}" fill="none" stroke="#2b2b2b" stroke-width="15"/>`);
    }
  }
  for (const r of f.rooms) {
    const { at, room } = labelPoint(r.contour);
    const area = `${r.areaApprox ? "~" : ""}${r.areaM2.toFixed(1)} м²`;
    // шрифт — чтобы подпись легла в комнату: не шире двух расстояний до стены, от 90 до 220 мм
    const fs = Math.round(Math.max(90, Math.min(220, (1.9 * room) / (0.56 * Math.max(r.name.length, area.length, 1)))));
    out.push(`<text x="${at[0]}" y="${at[1] - Math.round(fs * 0.15)}" text-anchor="middle" font-family="sans-serif" font-size="${fs}" fill="#2b2b2b">${esc(r.name)}</text>`);
    out.push(`<text x="${at[0]}" y="${at[1] + Math.round(fs * 1.05)}" text-anchor="middle" font-family="sans-serif" font-size="${Math.round(fs * 0.9)}" fill="#6b6b6b">${area}</text>`);
  }
  return out.join("");
}

/** SVG того же чертежа: этажи слева направо, 1 единица = 1 мм. Только фигуры и подписи комнат — без метаданных, номеров и комментариев. */
export function vectorSvg(v: PartnerVector): string {
  let x = 0, H = 0;
  const parts: string[] = [];
  for (const f of v.floors) {
    const e = extent(f);
    parts.push(`<g transform="translate(${x + 500} 500)">${floorSvg(f)}</g>`);
    x += e.w + GAP;
    H = Math.max(H, e.h);
  }
  const W = Math.max(1, x - GAP + 1000), HH = Math.max(1, H + 1000);
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${W} ${HH}" width="${Math.round(W / 10)}" height="${Math.round(HH / 10)}">`
    + `<rect width="${W}" height="${HH}" fill="#ffffff"/>${parts.join("")}</svg>`;
}
